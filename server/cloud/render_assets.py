"""Renderer assets in staging / production (T-036, route A): colour library + textures from a private bucket.

Yuval's renderer reads `colors/library.json` and `materials/...` from RENDER_ASSETS_DIR (vendor/yuval/agent/_assets.py).
Those files are never in git (app-CLAUDE §1). In staging / production the engine fetches them at start-up from the
PRIVATE Supabase Storage bucket `render-assets` (migration 20261222000001_render_assets_bucket.sql: no public flag,
no storage policy, so only the engine's secret key reads it) into Settings.render_assets_dir
(default /data/render-assets, inside the container).

Bucket layout (written by scripts/upload_render_assets.py):
  manifest.json                    {"format": 1, "files": [{"path": "colors/library.json", "size": 80378,
                                                            "sha256": "<64 hex>"}, ...]}
  colors/library.json, materials/<code>/slab.png, ...   (the object name = the manifest path)

Fail closed (architecture §4, app-CLAUDE §0): the folder is used only when EVERY manifest file is there with its size
and SHA-256. A missing manifest, a bad manifest, a missing object, a size / hash mismatch, a download or disk error →
the renderer stays unavailable (`RenderAssets.ready` False → health `render: RENDER_OFF`, render routes 503 RENDER_OFF,
whose text names what still works). The engine itself still starts: health stays green, maps / elevation / quote run.
Atomic: files go to a temporary folder beside the target, are checked, then the folder is renamed into place; a
failed run leaves no partial folder. On restart a folder whose saved manifest equals the bucket's and whose files all
still match is re-used without downloading.

Logs: reason code + the file's manifest path only (e.g. `materials/AC01/slab.png`). Never the key, a URL, the local
folder or file bytes.
"""
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("ruler.engine.render_assets")

BUCKET = "render-assets"
MANIFEST_KEY = "manifest.json"
LOCAL_MANIFEST = ".manifest.json"                 # the bucket manifest a ready folder was built from
FORMAT = 1
TOP_FOLDERS = ("colors", "materials")
REQUIRED = ("colors/library.json",)               # a library shade needs it; textures need materials/ (checked below)
FORMEX_RAW = "colors/formex_web_raw.json"         # Formex web scrape: shipped by default (owner D-204, private bucket);
                                                  # the upload script can leave it out (--exclude-formex)
MAX_FILES = 500
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_TOTAL_BYTES = 300 * 1024 * 1024
_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


# T-059: codes a later try can fix (network / Storage outage, a full or busy disk, an upload still running: the
# upload script writes the manifest last). YuvalRenderEngine tries these again with its backoff; the rest (no storage
# settings, a bad manifest, a missing or mismatching file) need a new upload and a restart, so a broken bucket is
# never downloaded again and again.
RETRY_CODES = frozenset({"ASSETS_DOWNLOAD_FAILED", "ASSETS_DISK_ERROR", "ASSETS_MANIFEST_MISSING", "ASSETS_ERROR"})


def log_retry(tries: int, code: str | None, delay_s: float) -> None:
    """T-059: one line per failed asset try that will be tried again: the code only (the ERROR line before it has the
    manifest path); never a key, URL or local folder."""
    log.warning("render assets try %d failed (%s) – renderer off (RENDER_OFF), next try in %.0f s",
                tries, code or "ASSETS_ERROR", delay_s)


class AssetsUnavailable(RuntimeError):
    """The assets can't be used. `code` = reason code for logs; `path` = the manifest path concerned (or None)."""

    def __init__(self, code: str, path: str | None = None):
        super().__init__(code if path is None else f"{code} {path}")
        self.code, self.path = code, path


@dataclass(frozen=True)
class Entry:
    path: str
    size: int
    sha256: str


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_path(path) -> str:
    """A manifest path: relative, '/'-separated, under colors/ or materials/, plain names (no '..', no hidden files)."""
    if not isinstance(path, str) or not path or "\\" in path or path.startswith("/"):
        raise AssetsUnavailable("ASSETS_MANIFEST_INVALID")
    parts = path.split("/")
    if len(parts) < 2 or parts[0] not in TOP_FOLDERS or not all(_SEGMENT.match(x) and x not in (".", "..")
                                                                 for x in parts):
        raise AssetsUnavailable("ASSETS_MANIFEST_INVALID")
    return path


def parse_manifest(data: bytes) -> list[Entry]:
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise AssetsUnavailable("ASSETS_MANIFEST_INVALID") from None
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or not isinstance(doc.get("files"), list):
        raise AssetsUnavailable("ASSETS_MANIFEST_INVALID")
    files = doc["files"]
    if not files or len(files) > MAX_FILES:
        raise AssetsUnavailable("ASSETS_MANIFEST_INVALID")
    out, seen, total = [], set(), 0
    for f in files:
        if not isinstance(f, dict):
            raise AssetsUnavailable("ASSETS_MANIFEST_INVALID")
        path = check_path(f.get("path"))
        size, digest = f.get("size"), f.get("sha256")
        if type(size) is not int or not 0 <= size <= MAX_FILE_BYTES or not isinstance(digest, str) \
                or not _HEX64.match(digest) or path.lower() in seen:
            raise AssetsUnavailable("ASSETS_MANIFEST_INVALID", path)
        seen.add(path.lower())
        total += size
        out.append(Entry(path, size, digest))
    if total > MAX_TOTAL_BYTES:
        raise AssetsUnavailable("ASSETS_MANIFEST_INVALID")
    for req in REQUIRED:
        if req not in seen:
            raise AssetsUnavailable("ASSETS_MANIFEST_INCOMPLETE", req)
    if not any(e.path.startswith("materials/") for e in out):
        raise AssetsUnavailable("ASSETS_MANIFEST_INCOMPLETE", "materials/")
    return out


def build_manifest(root, *, include_formex: bool = True) -> dict:
    """The manifest of a local assets folder (colors/ + materials/; hidden files skipped). colors/ goes in full by
    default, the Formex web scrape too (owner D-204: private bucket, served only through the app); include_formex=False
    leaves the scrape out (colorlib works without it)."""
    root = Path(root)
    files = []
    for top in TOP_FOLDERS:
        d = root / top
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if any(x.startswith(".") for x in rel.split("/")):
                continue
            if rel == FORMEX_RAW and not include_formex:
                continue
            files.append({"path": check_path(rel), "size": p.stat().st_size, "sha256": sha256_file(p)})
    return {"format": FORMAT, "files": files}


def manifest_bytes(doc: dict) -> bytes:
    return json.dumps(doc, indent=1, sort_keys=True).encode("utf-8")


def verify_dir(root: Path, entries: list[Entry]) -> None:
    """Every manifest file is in `root` with its size and SHA-256, else AssetsUnavailable."""
    for e in entries:
        p = root.joinpath(*e.path.split("/"))
        if not p.is_file():
            raise AssetsUnavailable("ASSETS_FILE_MISSING", e.path)
        if p.stat().st_size != e.size or sha256_file(p) != e.sha256:
            raise AssetsUnavailable("ASSETS_HASH_MISMATCH", e.path)


def _rmtree(p: Path) -> None:
    shutil.rmtree(p, ignore_errors=True)


def ensure(dest, fetch) -> tuple[int, bool]:
    """Makes `dest` an exact copy of the bucket's assets. `fetch(key)` returns the object's bytes, None when it is not
    there, and raises (any exception) on a download error. Returns (files, reused). Raises AssetsUnavailable."""
    dest = Path(dest)
    try:
        raw = fetch(MANIFEST_KEY)
    except AssetsUnavailable:
        raise
    except Exception:                                                      # noqa: BLE001
        raise AssetsUnavailable("ASSETS_DOWNLOAD_FAILED", MANIFEST_KEY) from None
    if raw is None:
        raise AssetsUnavailable("ASSETS_MANIFEST_MISSING", MANIFEST_KEY)
    entries = parse_manifest(raw)

    saved = dest / LOCAL_MANIFEST
    if saved.is_file():                                                     # restart: re-use when nothing changed
        try:
            if saved.read_bytes() == raw:
                verify_dir(dest, entries)
                return len(entries), True
        except (AssetsUnavailable, OSError):
            pass                                                            # changed or damaged: download again

    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.parent / f".{dest.name}.tmp-{uuid.uuid4().hex[:12]}"
        tmp.mkdir()
    except OSError:
        raise AssetsUnavailable("ASSETS_DISK_ERROR") from None
    try:
        for e in entries:
            try:
                data = fetch(e.path)
            except AssetsUnavailable:
                raise
            except Exception:                                              # noqa: BLE001
                raise AssetsUnavailable("ASSETS_DOWNLOAD_FAILED", e.path) from None
            if data is None:
                raise AssetsUnavailable("ASSETS_FILE_MISSING", e.path)
            if len(data) != e.size or sha256_bytes(data) != e.sha256:
                raise AssetsUnavailable("ASSETS_HASH_MISMATCH", e.path)
            p = tmp.joinpath(*e.path.split("/"))
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
            except OSError:
                raise AssetsUnavailable("ASSETS_DISK_ERROR", e.path) from None
        verify_dir(tmp, entries)                                            # what is on disk, not only what came in
        try:
            (tmp / LOCAL_MANIFEST).write_bytes(raw)
            old = None
            if dest.exists():
                old = dest.parent / f".{dest.name}.old-{uuid.uuid4().hex[:12]}"
                os.replace(dest, old)
            os.replace(tmp, dest)
        except OSError:
            raise AssetsUnavailable("ASSETS_DISK_ERROR") from None
        if old is not None:
            _rmtree(old)
        return len(entries), False
    finally:
        if tmp.exists():
            _rmtree(tmp)


class StorageFetcher:
    """GET one object of the private bucket with the engine's secret key (cloud/supabase.py SupabaseClient)."""

    def __init__(self, url: str, secret_key: str, *, transport=None, timeout: float = 60.0):
        from .supabase import SupabaseClient
        self.c = SupabaseClient(url, secret_key, timeout=timeout, transport=transport)

    def __call__(self, key: str) -> bytes | None:
        r = self.c._send("GET", self.c.obj_path(BUCKET, key))   # network / 5xx / 429 → SupabaseUnavailable (raised)
        if r.status_code == 200:
            return r.content
        if r.status_code in (400, 404):                          # Storage answers 400 {"statusCode": "404"} for "not found"
            return None
        raise AssetsUnavailable("ASSETS_DOWNLOAD_FAILED", key)   # 401 / 403 (wrong key, bucket missing) and the rest

    def close(self):
        self.c.close()


class RenderAssets:
    """The renderer's asset gate: `ready` only after `load()` made `dir` an exact copy of the bucket. `start()` loads in
    a background thread (the engine answers health at once; the renderer is RENDER_OFF until the folder is ready)."""

    def __init__(self, dir: str, fetch=None):
        self.dir = str(dir)
        self.fetch = fetch                  # None = no Supabase settings: stays unavailable (ASSETS_NO_STORAGE)
        self.state, self.code, self.path = "waiting", None, None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    @classmethod
    def from_settings(cls, s, transport=None) -> "RenderAssets":
        fetch = StorageFetcher(s.supabase_url, s.supabase_secret_key, transport=transport) \
            if s.supabase_url and s.supabase_secret_key else None
        return cls(s.render_assets_dir, fetch)

    @property
    def ready(self) -> bool:
        return self.state == "ready"

    def load(self) -> bool:
        with self._lock:
            if self.state == "ready":
                return True
            self.state = "loading"
            try:
                if self.fetch is None:
                    raise AssetsUnavailable("ASSETS_NO_STORAGE")
                n, reused = ensure(self.dir, self.fetch)
            except AssetsUnavailable as e:
                self.state, self.code, self.path = "unavailable", e.code, e.path
                log.error("render assets unavailable: %s%s – renderer off (RENDER_OFF), the rest of the engine runs",
                          e.code, f" ({e.path})" if e.path else "")
                return False
            except Exception as e:                                         # noqa: BLE001 – fail closed on anything
                self.state, self.code, self.path = "unavailable", "ASSETS_ERROR", None
                log.error("render assets unavailable: ASSETS_ERROR %s – renderer off (RENDER_OFF)", type(e).__name__)
                return False
            self.state, self.code, self.path = "ready", None, None
            log.info("render assets ready: %d files (%s)", n, "re-used" if reused else "downloaded")
            return True

    def start(self) -> None:
        """Load once in the background (idempotent)."""
        with self._lock:
            if self._thread is not None or self.state == "ready":
                return
            self._thread = threading.Thread(target=self.load, name="render-assets", daemon=True)
            self._thread.start()

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def child_env(self) -> dict:
        return {"RENDER_ASSETS_DIR": self.dir}
