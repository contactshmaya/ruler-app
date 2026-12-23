"""The render process (qa-auditor T-010): started by providers._run_child with an allow-listed environment (no keys).

    python -I render_child.py <job.pkl> <answer.pkl>

job.pkl = (sys.path, module, function, args, keys). The answer is ("ok", {key: value for key in keys}) or
("err", {"type", "where", "ours", "module"}) (T-046): the exception type name, the last traceback frame and the
innermost frame in our own code (file basename:line function), and for an import error the module name. Never the
exception's message (it may hold a path or data). Only the standard library is imported before sys.path is set from
the job (providers.child_sys_path: absolute entries, the server folder first).
"""
import importlib
import os
import pickle
import sys
import traceback

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _frame(fs) -> str:
    return f"{os.path.basename(fs.filename)}:{fs.lineno} {fs.name}"


def _ours(filename: str) -> bool:
    f = os.path.normcase(os.path.abspath(filename))
    return f.startswith(os.path.normcase(SERVER_DIR) + os.sep) and os.sep + "site-packages" + os.sep not in f


def failure(e: BaseException) -> dict:
    """What the parent may log about e: type, last frame, our innermost frame, failed module (no message, no path)."""
    frames = traceback.extract_tb(e.__traceback__) if e.__traceback__ is not None else []
    ours = next((f for f in reversed(frames) if _ours(f.filename)), None)
    module = getattr(e, "name", None) if isinstance(e, ImportError) else None
    return {"type": type(e).__name__, "where": _frame(frames[-1]) if frames else None,
            "ours": _frame(ours) if ours is not None else None,
            "module": module if isinstance(module, str) else None}


def main(job_path: str, answer_path: str) -> int:
    with open(job_path, "rb") as fh:
        path, module, name, args, keys = pickle.load(fh)
    sys.path[:0] = [p for p in path if p not in sys.path]
    try:
        target = getattr(importlib.import_module(module), name)
        r = target(args)
        answer = ("ok", {k: r.get(k) for k in keys})
    except BaseException as e:                            # noqa: BLE001 – the parent gets type + code location only
        answer = ("err", failure(e))
    tmp = answer_path + ".part"
    with open(tmp, "wb") as fh:
        pickle.dump(answer, fh, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, answer_path)                          # the parent sees a whole answer or none
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
