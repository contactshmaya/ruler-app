"""The render process (qa-auditor T-010): started by providers._run_child with an allow-listed environment (no keys).

    python -I render_child.py <job.pkl> <answer.pkl>

job.pkl = (sys.path, module, function, args, keys). The answer is ("ok", {key: value for key in keys}) or
("err", exception type name). Only the standard library is imported before sys.path is set from the job.
"""
import importlib
import pickle
import sys


def main(job_path: str, answer_path: str) -> int:
    with open(job_path, "rb") as fh:
        path, module, name, args, keys = pickle.load(fh)
    sys.path[:0] = [p for p in path if p not in sys.path]
    try:
        target = getattr(importlib.import_module(module), name)
        r = target(args)
        answer = ("ok", {k: r.get(k) for k in keys})
    except BaseException as e:                            # noqa: BLE001 – the parent gets the type name only
        answer = ("err", type(e).__name__)
    tmp = answer_path + ".part"
    with open(tmp, "wb") as fh:
        pickle.dump(answer, fh, protocol=pickle.HIGHEST_PROTOCOL)
    import os
    os.replace(tmp, answer_path)                          # the parent sees a whole answer or none
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
