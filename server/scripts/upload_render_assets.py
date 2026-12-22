"""Upload the renderer's assets to the private bucket `render-assets` (T-036, route A). One-off per asset change.

Reads a local assets folder (Yuval's delivery: `colors/` + `materials/`, e.g. the dev copy
`Ruler/output/yuval_08/A1-A2-מנוע/agent`), builds the manifest (path, size, SHA-256 of each file), uploads every file,
reads every file back and checks its size + SHA-256 ("hash OK"), and then uploads `manifest.json` LAST (an engine
starting mid-upload sees the old manifest and either matching files or a hash mismatch → renderer off, fail closed;
never a half-new folder). The engine side: server/cloud/render_assets.py.

colors/ goes up in full by default, including the Formex web scrape `colors/formex_web_raw.json` (owner D-204: private
bucket, served only through the app, never published). `--exclude-formex` leaves that one file out (colorlib works
without it). Only .json / .png / .jpg files under colors/ and materials/; anything else stops the run.

Settings come from environment variables, by NAME only (`--url-env`, `--key-env`; defaults SUPABASE_URL and
SUPABASE_SECRET_KEY). Their values are never printed, logged or put in an error. The production project
(`tndwcjvgmrhxysfatpii`, D-107) is refused unless `--production` is given (owner-gated upload).
`--dry-run` only prints the manifest and the counts: it reads no variable and sends nothing.

    .venv/Scripts/python scripts/upload_render_assets.py --assets-dir <folder> [--dry-run] [--exclude-formex]
                                                          [--url-env NAME] [--key-env NAME] [--production]
Output: file counts, sizes, "hash OK" and reason codes only – never the key, the project URL or an object URL / path
(a failed file is named by its number in the manifest order that --dry-run prints).
Each put and read-back is tried up to 3 times (waits 1 s, 3 s) when the error is SupabaseUnavailable only (T-036c).
Exit: 0 = done · 1 = some uploads / checks failed (re-run uploads again, manifest not sent) · 2 = refused.
"""
import argparse
import os
import sys
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from cloud.render_assets import (BUCKET, FORMEX_RAW, MANIFEST_KEY, AssetsUnavailable, build_manifest,  # noqa: E402
                                 manifest_bytes, parse_manifest, sha256_bytes)
from cloud.supabase import SupabaseUnavailable, quiet_http_logs  # noqa: E402

quiet_http_logs()                                # no request URLs from httpx, whatever logging the caller set up

PRODUCTION_REF = "tndwcjvgmrhxysfatpii"          # production (D-107): only with --production (owner-gated)
RETRY_DELAYS = (1.0, 3.0)                        # T-036c: waits before attempt 2 and 3, SupabaseUnavailable only
CONTENT_TYPES = {".json": "application/json", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


class Refused(Exception):
    pass


class SupabaseAssetStorage:
    """Storage API uploads to the private bucket with the engine's secret key (overwrites: the manifest decides)."""

    def __init__(self, url: str, secret_key: str, *, transport=None):
        from cloud.supabase import SupabaseClient
        self.c = SupabaseClient(url, secret_key, timeout=120.0, transport=transport)

    def put(self, key: str, data: bytes, content_type: str) -> None:
        r = self.c._send("POST", self.c.obj_path(BUCKET, key), content=data,
                         headers={"Content-Type": content_type, "x-upsert": "true", "Cache-Control": "no-store"})
        if r.status_code not in (200, 201):
            self.c._fail(r)

    def get(self, key: str) -> bytes | None:
        r = self.c._send("GET", self.c.obj_path(BUCKET, key))
        if r.status_code == 200:
            return r.content
        if r.status_code in (400, 404):
            return None
        self.c._fail(r)

    def close(self):
        self.c.close()


def with_retry(fn, label: str, *, out, sleep):
    """Run fn(); on SupabaseUnavailable (outage / network) try again after each RETRY_DELAYS wait (3 attempts in all).

    Anything else (another exception, a missing file, a hash mismatch) is not retried: the caller fails as before.
    The retry line names the step + number and the exception type only – never a URL, object path or key."""
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            return fn()
        except SupabaseUnavailable as e:
            if attempt == len(RETRY_DELAYS):
                raise
            out(f"retry {attempt + 1} of {len(RETRY_DELAYS)}: {label} ({type(e).__name__})")
            sleep(RETRY_DELAYS[attempt])


def check_env(env, url_name: str, key_name: str, production: bool) -> tuple[str, str]:
    url = (env.get(url_name) or "").strip().rstrip("/")
    if not url:
        raise Refused(f"{url_name} is not set")
    if PRODUCTION_REF in url.lower() and not production:
        raise Refused(f"{url_name} is the production project – refused without --production (owner-gated)")
    key = env.get(key_name) or ""
    if not key:
        raise Refused(f"{key_name} is not set")
    return url, key


def make_manifest(assets_dir: Path, include_formex: bool) -> dict:
    if not assets_dir.is_dir():
        raise Refused("--assets-dir is not a folder")
    try:
        doc = build_manifest(assets_dir, include_formex=include_formex)
    except AssetsUnavailable as e:
        raise Refused(f"a file name the engine would refuse ({e.code})") from None
    for f in doc["files"]:
        if Path(f["path"]).suffix.lower() not in CONTENT_TYPES:
            raise Refused(f"not a .json / .png / .jpg asset: {f['path']}")
    try:
        parse_manifest(manifest_bytes(doc))         # the engine's own check: same rules on both sides
    except AssetsUnavailable as e:
        raise Refused(f"the manifest would be refused by the engine: {e.code}{' ' + e.path if e.path else ''}") from None
    return doc


def main(argv=None, env=None, *, storage=None, out=print, sleep=time.sleep) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--assets-dir", required=True)
    ap.add_argument("--dry-run", action="store_true", help="print the manifest only; read no variable, send nothing")
    ap.add_argument("--exclude-formex", action="store_true", help=f"leave {FORMEX_RAW} out")
    ap.add_argument("--url-env", default="SUPABASE_URL", help="NAME of the variable holding the project URL")
    ap.add_argument("--key-env", default="SUPABASE_SECRET_KEY", help="NAME of the variable holding the secret key")
    ap.add_argument("--production", action="store_true", help="allow the production project (owner-gated)")
    a = ap.parse_args(argv)
    env = os.environ if env is None else env
    root = Path(a.assets_dir)
    try:
        doc = make_manifest(root, include_formex=not a.exclude_formex)
        paths = [f["path"] for f in doc["files"]]
        total = sum(f["size"] for f in doc["files"])
        if FORMEX_RAW in paths:
            out("note: the Formex web scrape is included (owner D-204: private bucket, app only); "
                "--exclude-formex leaves it out")
        elif a.exclude_formex:
            out("note: the Formex web scrape is left out (--exclude-formex)")
        if a.dry_run:
            out(manifest_bytes(doc).decode("utf-8"))
            out(f"dry run: {len(paths)} files, {total / 1e6:.1f} MB – nothing sent")
            return 0
        own = storage is None
        if own:
            url, key = check_env(env, a.url_env, a.key_env, a.production)
            storage = SupabaseAssetStorage(url, key)
    except Refused as e:
        out(f"REFUSED: {e}")
        return 2
    # Output: counts, sizes and reason codes only (T-036 QA): never the key, the project URL or an object URL / path.
    # A failed file is named by its number in the manifest order (`--dry-run` prints that order).
    n = len(paths)
    failed = []
    try:
        for i, f in enumerate(doc["files"], 1):
            p = root.joinpath(*f["path"].split("/"))
            try:
                data = p.read_bytes()
                with_retry(lambda: storage.put(f["path"], data, CONTENT_TYPES[p.suffix.lower()]),
                           f"upload {i}", out=out, sleep=sleep)
            except Exception as e:                                         # noqa: BLE001 – type name only, never values
                failed.append(i)
                out(f"FAILED upload #{i} of {n} ({type(e).__name__})")
        if failed:
            out(f"{len(failed)} of {n} uploads failed – manifest NOT sent (the engine keeps the old one); re-run")
            return 1
        out(f"uploaded {n} of {n} files ({total / 1e6:.1f} MB)")
        bad = 0
        for i, f in enumerate(doc["files"], 1):                           # read back: what the engine will download
            try:
                data = with_retry(lambda: storage.get(f["path"]), f"read-back {i}", out=out, sleep=sleep)
                code = None if data is None or (len(data) == f["size"] and sha256_bytes(data) == f["sha256"]) \
                    else "ASSETS_HASH_MISMATCH"
                code = "ASSETS_FILE_MISSING" if data is None else code
            except Exception as e:                                         # noqa: BLE001
                code = f"ASSETS_DOWNLOAD_FAILED {type(e).__name__}"
            if code:
                bad += 1
                out(f"FAILED check #{i} of {n} ({code})")
        if bad:
            out(f"hash check: {bad} of {n} failed – manifest NOT sent; re-run")
            return 1
        out(f"hash OK: {n} of {n}")
        try:
            body = manifest_bytes(doc)
            with_retry(lambda: storage.put(MANIFEST_KEY, body, "application/json"), "manifest", out=out, sleep=sleep)
        except Exception as e:                                             # noqa: BLE001
            out(f"FAILED manifest upload ({type(e).__name__}) – re-run")
            return 1
        out(f"done: {n} files ({total / 1e6:.1f} MB) + manifest")
        return 0
    finally:
        if own and hasattr(storage, "close"):
            storage.close()


if __name__ == "__main__":
    sys.exit(main())
