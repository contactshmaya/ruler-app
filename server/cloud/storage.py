"""File storage behind an adapter (architecture §2): local disk now, Supabase Storage (private buckets) later.

Every object lives under `<bucket>/<user_id>/...`: the owner id is a separate argument and always the first folder,
so one user's call can never name another user's file. Paths are checked (no `..`, no absolute paths).
TODO(storage-supabase): `SupabaseStorage` (private buckets `photos/`, `training/`, signed URLs ≤ 10 min) needs an
HTTP client package (httpx or supabase-py) – in the package list awaiting the owner.
"""
import re
import uuid
from pathlib import Path
from typing import Protocol

BUCKETS = ("photos", "renders", "training")
_SEG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class Storage(Protocol):
    def put(self, bucket: str, owner: str, path: str, data: bytes) -> None: ...
    def get(self, bucket: str, owner: str, path: str) -> bytes | None: ...
    def delete_owner(self, owner: str) -> int: ...
    def delete_prefix(self, bucket: str, owner: str, prefix: str) -> int: ...
    def delete(self, bucket: str, owner: str, path: str) -> int: ...


def _check(bucket: str, owner: str, path: str) -> list[str]:
    if bucket not in BUCKETS:
        raise ValueError("unknown bucket")
    uuid.UUID(owner)                                    # owner must be a user id
    segs = path.split("/")
    if not segs or not all(_SEG.match(s) and s not in (".", "..") for s in segs):
        raise ValueError("bad storage path")
    return segs


class LocalDiskStorage:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def _p(self, bucket, owner, path) -> Path:
        # No .resolve() here (T-023): `_check` allows plain name segments only (no "..", no separators, no drive), so
        # the path is built without asking the disk. resolve() looked at the folders while another job was creating
        # them and could return another spelling of the same path; that failed this check ("bad storage path",
        # a ValueError, not retried) when two jobs wrote the first files of one photo at the same time.
        p = self.root.joinpath(bucket, owner, *_check(bucket, owner, path))
        if self.root not in p.parents:
            raise ValueError("bad storage path")
        return p

    def put(self, bucket, owner, path, data: bytes) -> None:
        p = self._p(bucket, owner, path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(p)                                  # whole file or nothing

    def get(self, bucket, owner, path) -> bytes | None:
        p = self._p(bucket, owner, path)
        return p.read_bytes() if p.is_file() else None

    def delete(self, bucket, owner, path) -> int:
        """Delete one object (e.g. one photo's training copy). Returns 1 if it was there, else 0."""
        p = self._p(bucket, owner, path)
        if not p.is_file():
            return 0
        p.unlink()
        return 1

    def delete_prefix(self, bucket, owner, prefix) -> int:
        """Delete every object under `<bucket>/<owner>/<prefix>/` (e.g. one job's training copies). Returns the count."""
        d = self._p(bucket, owner, prefix)
        if not d.is_dir():
            return 0
        n = 0
        for f in sorted(d.rglob("*"), reverse=True):
            if f.is_file():
                f.unlink(); n += 1
            else:
                f.rmdir()
        d.rmdir()
        return n

    def delete_owner(self, owner: str) -> int:
        uuid.UUID(owner)
        n = 0
        for bucket in BUCKETS:
            d = self.root / bucket / owner
            if d.is_dir():
                for f in sorted(d.rglob("*"), reverse=True):
                    if f.is_file():
                        f.unlink(); n += 1
                    else:
                        f.rmdir()
                d.rmdir()
        return n
