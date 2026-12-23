"""Failure text that is safe to log (T-046): exception type, our own message with paths scrubbed, code file:line.

app-CLAUDE §3: logs carry ids, timings, reason codes, exception types and code locations only – never image bytes,
URLs, names, addresses or a folder of the machine. A message from our own code may name a file (e.g. a temp folder),
so every path-like token is cut to its last part, and the text is capped.
"""
import os
import re

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_TEXT = 200

# a path: drive letter / leading slash / ~ / . followed by at least one separator, or any token with a separator
_PATH = re.compile(r"(?:[A-Za-z]:)?(?:[\\/~.]*[^\s\\/'\"(),;:=<>]*[\\/])+([^\s\\/'\"(),;:=<>]*)")
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://\S+")


def scrub(text, limit: int = MAX_TEXT) -> str:
    """`text` without URLs and with every path cut to its last part (`.../x/y/file.py` → `file.py`), at most `limit`
    characters, on one line."""
    t = str(text).replace("\r", " ").replace("\n", " ")
    t = _URL.sub("<url>", t)
    t = _PATH.sub(lambda m: m.group(1) or "<path>", t)
    return t if len(t) <= limit else t[:limit - 1] + "…"


def _ours(filename: str) -> bool:
    try:
        f = os.path.normcase(os.path.abspath(filename))
    except (TypeError, ValueError):
        return False
    root = os.path.normcase(SERVER_DIR) + os.sep
    return f.startswith(root) and (os.sep + "site-packages" + os.sep) not in f and \
        (os.sep + ".venv" + os.sep) not in f


def frame_text(fs) -> str:
    """'file.py:123 function' for one traceback.FrameSummary (basename only)."""
    return f"{os.path.basename(fs.filename)}:{fs.lineno} {fs.name}"


def where(tb) -> tuple[str | None, str | None]:
    """(last frame, innermost frame in our own code) of a traceback, as frame_text, or None."""
    import traceback
    frames = traceback.extract_tb(tb) if tb is not None else []
    if not frames:
        return None, None
    ours = next((f for f in reversed(frames) if _ours(f.filename)), None)
    return frame_text(frames[-1]), frame_text(ours) if ours is not None else None


def raised_by_us(e: BaseException) -> bool:
    """True when the innermost frame of e's traceback is in our own code (cloud/, engine/, vendor/ of server/)."""
    import traceback
    frames = traceback.extract_tb(e.__traceback__) if e.__traceback__ is not None else []
    return bool(frames) and _ours(frames[-1].filename)


def describe(e: BaseException) -> str:
    """Log text for an unexpected exception: the type, and for a RuntimeError raised by our own code its scrubbed
    message; always the code location (last frame, and our innermost frame when that differs)."""
    last, ours = where(e.__traceback__)
    parts = [type(e).__name__]
    if isinstance(e, RuntimeError) and raised_by_us(e):
        msg = scrub(e)
        if msg:
            parts.append(f"'{msg}'")
    if last:
        parts.append(f"at {last}")
    if ours and ours != last:
        parts.append(f"(ours {ours})")
    return " ".join(parts)
