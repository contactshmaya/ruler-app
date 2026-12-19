"""Upload the BLURRED bench photos to the private DEV bucket (T-026; D-182, D-184, D-181, D-180). One-off, idempotent.

Uploads only the blurred copies written by scripts/bench_blur.py (folder `blurred/` of its output), never an original.
Refuses to run unless:
  * the box file's review is passed (`review.status == "passed"` with a reviewer name and date),
  * the boxes in boxes.json are still the ones the copies were made from (`boxes_sha256` in blur_report.json = digest
    of the current boxes.json without its review block),
  * every blurred copy is exactly the one that was reviewed (sha256 equals blur_report.json) and carries no EXIF / GPS,
  * RULER_ENV=development and SUPABASE_URL is the DEV project (`dqhsshhhtbmypxzusvuy`); the production project or
    any other URL is refused,
  * SUPABASE_SECRET_KEY is set (read from the environment only; never printed, logged or put in an error).

Target: private bucket `bench` (supabase/dev-only/20261219000002_bench_bucket.sql – DEV only, applied there 2026-12-19
as `bench_bucket`, never on production; see supabase/dev-only/README.md),
object names `yuval-bench/<photo>.jpg`. No signed or public URL is ever made. Existing objects are never overwritten:
an object already there with the same sha256 is recorded as done, a different one stops the run.

Manifest (no photos, no URLs): C:\\DIR\\AIDIR\\product-governance\\data\\bench_upload_manifest.json – file name, sha256
of the blurred copy, bucket path, date, and the photo's scoring note when the box file has one (e.g. hp15: "fronts
behind people: don't score"). A re-run uploads nothing twice. Prints counts and file names only.

    .venv/Scripts/python scripts/bench_upload.py --review-dir <bench_blur output> [--dry-run] [--manifest <path>]
Exit: 0 = done · 1 = some uploads failed (named; re-run tries again) · 2 = refused.
"""
import argparse
import hashlib
import io
import json
import os
import sys
from datetime import date
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

DEV_REF = "dqhsshhhtbmypxzusvuy"                 # Ruler DEV project (card T-026 scope 5)
PRODUCTION_REF = "tndwcjvgmrhxysfatpii"          # production (D-107): never touched by this script
DEV_URL = f"https://{DEV_REF}.supabase.co"
BUCKET = "bench"
PREFIX = "yuval-bench"
DEFAULT_MANIFEST = Path(r"C:\DIR\AIDIR\product-governance\data\bench_upload_manifest.json")


class Refused(Exception):
    pass


class Conflict(Exception):
    """The bucket already holds a different object under that name."""


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def boxes_digest(doc: dict) -> str:
    """Same as bench_blur.boxes_digest: box file without its review block, canonical JSON (a test keeps them equal)."""
    body = {k: v for k, v in doc.items() if k != "review"}
    return sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


# ---------------------------------------------------------------- storage
class SupabaseBenchStorage:
    """Storage API calls for one private bucket, with the engine's secret key. Never overwrites (x-upsert false)."""

    def __init__(self, url: str, secret_key: str, *, transport=None):
        from cloud.supabase import SupabaseClient
        self.c = SupabaseClient(url, secret_key, transport=transport)

    def get(self, bucket: str, key: str) -> bytes | None:
        r = self.c._send("GET", self.c.obj_path(bucket, key))
        if r.status_code == 200:
            return r.content
        if r.status_code in (400, 404):
            return None
        self.c._fail(r)

    def put_new(self, bucket: str, key: str, data: bytes) -> None:
        r = self.c._send("POST", self.c.obj_path(bucket, key), content=data,
                         headers={"Content-Type": "image/jpeg", "x-upsert": "false", "Cache-Control": "no-store"})
        if r.status_code in (200, 201):
            return
        if r.status_code in (409,) or (r.status_code == 400 and b"Duplicate" in r.content):
            raise Conflict(key)
        self.c._fail(r)

    def close(self):
        self.c.close()


# ---------------------------------------------------------------- checks
def check_env(env) -> tuple[str, str]:
    if env.get("RULER_ENV") != "development":
        raise Refused("RULER_ENV must be 'development' (DEV project only)")
    url = (env.get("SUPABASE_URL") or "").strip().rstrip("/")
    if not url:
        raise Refused("SUPABASE_URL is not set")
    if PRODUCTION_REF in url.lower():
        raise Refused("SUPABASE_URL is the production project – refused (DEV only)")
    if url.lower() != DEV_URL:
        raise Refused("SUPABASE_URL is not the DEV project – refused (DEV only)")
    key = env.get("SUPABASE_SECRET_KEY") or ""
    if not key:
        raise Refused("SUPABASE_SECRET_KEY is not set")
    return url, key


def no_metadata(jpeg: bytes) -> bool:
    from PIL import Image
    im = Image.open(io.BytesIO(jpeg))
    if im.format != "JPEG":
        return False
    return not (im.getexif() or im.info.get("exif") or im.info.get("icc_profile") or im.info.get("comment")
                or im.info.get("xmp"))


def load_reviewed(review_dir: Path) -> list[tuple[str, bytes, str, str | None]]:
    """[(photo name, blurred bytes, sha256, scoring note)] – only after a passed review, only the reviewed bytes."""
    boxes_p, report_p = review_dir / "boxes.json", review_dir / "blur_report.json"
    if not boxes_p.is_file() or not report_p.is_file():
        raise Refused("boxes.json / blur_report.json missing in the review folder")
    doc = json.loads(boxes_p.read_text(encoding="utf-8"))
    rv = doc.get("review") or {}
    if rv.get("status") != "passed" or not rv.get("by") or not rv.get("date"):
        raise Refused("the blur review is not passed (boxes.json review.status / by / date) – nothing uploaded")
    report = json.loads(report_p.read_text(encoding="utf-8"))
    if not report.get("boxes_sha256") or report["boxes_sha256"] != boxes_digest(doc):
        raise Refused("boxes.json differs from the boxes the blurred copies were made from (boxes_sha256) – run the "
                      "blur + review again")
    names = sorted(doc.get("photos", {}))
    if not names or sorted(report.get("photos", {})) != names:
        raise Refused("blur_report.json does not list the same photos as the reviewed box file")
    out = []
    for n in names:
        rel = report["photos"][n].get("blurred_file", "")
        p = (review_dir / rel).resolve()
        if p.parent != (review_dir / "blurred").resolve() or p.suffix.lower() != ".jpg":
            raise Refused(f"{n}: blurred copy must be blurred/<name>.jpg")
        if not p.is_file():
            raise Refused(f"{n}: blurred copy missing")
        data = p.read_bytes()
        digest = sha256(data)
        if digest != report["photos"][n].get("blurred_sha256"):
            raise Refused(f"{n}: blurred copy changed after the review (sha256 differs) – run the blur + review again")
        if not no_metadata(data):
            raise Refused(f"{n}: blurred copy carries metadata (EXIF / GPS / ICC / comment)")
        out.append((n, data, digest, doc["photos"][n].get("score_note")))
    return out


# ---------------------------------------------------------------- manifest
def load_manifest(path: Path) -> dict:
    if path.is_file():
        m = json.loads(path.read_text(encoding="utf-8"))
        if m.get("bucket") != BUCKET or not isinstance(m.get("entries"), list):
            raise Refused("manifest belongs to another bucket or is damaged – not touched")
        return m
    return {"task": "T-026", "project": "dev", "bucket": BUCKET, "entries": []}


def save_manifest(path: Path, m: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- run
def run(review_dir: Path, storage, manifest_path: Path, *, dry_run=False, today=None, out=print) -> int:
    items = load_reviewed(review_dir)
    m = load_manifest(manifest_path)
    done = {(e["file"], e["sha256"]) for e in m["entries"]}
    by_file = {e["file"]: e for e in m["entries"]}
    today = today or date.today().isoformat()
    uploaded, skipped, already, failed = 0, 0, 0, []
    for name, data, digest, note in items:
        key = f"{PREFIX}/{Path(name).stem}.jpg"
        if (name, digest) in done:
            skipped += 1
            continue
        if name in by_file:                         # a different copy of this photo is already up there
            failed.append(name)
            out(f"  {name}: a different blurred copy is in the manifest – not replaced (needs a decision)")
            continue
        if dry_run:
            uploaded += 1
            continue
        try:
            storage.put_new(BUCKET, key, data)
            uploaded += 1
        except Conflict:
            remote = storage.get(BUCKET, key)
            if remote is not None and sha256(remote) == digest:
                already += 1
            else:
                failed.append(name)
                out(f"  {name}: the bucket holds a different object under that name – not overwritten")
                continue
        except Exception as e:                      # noqa: BLE001 – name the type only, never the key or bytes
            failed.append(name)
            out(f"  {name}: upload failed ({type(e).__name__})")
            continue
        entry = {"file": name, "sha256": digest, "bucket_path": f"{BUCKET}/{key}", "date": today}
        if note:
            entry["note"] = note
        m["entries"].append(entry)
        by_file[name] = entry
        save_manifest(manifest_path, m)             # after each file: a crash never loses a finished upload
    dry = " (dry run: nothing uploaded, manifest unchanged)" if dry_run else ""
    out(f"bench upload: {len(items)} reviewed, {uploaded} {'would upload' if dry_run else 'uploaded'}, "
        f"{already} already in the bucket, {skipped} skipped (in manifest), {len(failed)} failed{dry}")
    if failed:
        out("  failed: " + ", ".join(failed))
        return 1
    return 0


def main(argv=None, env=None, *, storage=None, out=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--review-dir", required=True)
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    env = os.environ if env is None else env
    try:
        url, key = check_env(env)
        load_reviewed(Path(a.review_dir))           # refuse before any network contact
    except Refused as e:
        out(f"bench upload not run: {e}")
        return 2
    own = storage is None
    if own:
        storage = SupabaseBenchStorage(url, key)
    try:
        return run(Path(a.review_dir), storage, Path(a.manifest), dry_run=a.dry_run, out=out)
    except Refused as e:
        out(f"bench upload not run: {e}")
        return 2
    finally:
        if own:
            storage.close()


if __name__ == "__main__":
    sys.exit(main())
