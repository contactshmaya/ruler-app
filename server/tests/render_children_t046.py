"""Render-process targets for tests/test_render_selftest_t046.py (T-046), in their own module (T-064).

`_run_child` hands the child the target's module name. Imported as `tests.render_children_t046`, that name is the same
under `discover -s tests` (where the test file itself is the top-level module `test_render_selftest_t046`) and under
`discover -s tests -t .`, so the child can import it only through the server folder, as a production render target
(`cloud.*`) can. Synthetic only: no photo is read.
"""


def child_ok(args):
    return {"engine": "ok", "error": None}


def child_raises(args):
    raise ValueError("C:\\Users\\someone\\photos\\kitchen.jpg /data/render-assets/materials/X/board.jpg")


def child_bad_import(args):
    import ruler_t046_no_such_module  # noqa: F401
    return {}
