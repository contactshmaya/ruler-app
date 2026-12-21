"""Write the API's OpenAPI file (server/openapi/v1.json). Run from server/ after any API change:

    .venv/Scripts/python scripts/export_openapi.py          -> writes the file
    .venv/Scripts/python scripts/export_openapi.py --check  -> exit 1 if the committed file differs (tests run this too)
"""
import json
import sys
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

from cloud.api import create_app  # noqa: E402
from cloud.config import Settings  # noqa: E402

OUT = SERVER / "openapi" / "v1.json"


def current() -> str:
    app = create_app(Settings(app_tz="UTC", default_user_tz="UTC", local_storage_dir=str(SERVER / ".openapi-tmp")))
    try:
        return json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    finally:
        app.state.runner.shutdown()


if __name__ == "__main__":
    text = current()
    if "--check" in sys.argv:
        same = OUT.is_file() and OUT.read_text(encoding="utf-8") == text
        print("openapi: up to date" if same else "openapi: OUT OF DATE – run scripts/export_openapi.py")
        sys.exit(0 if same else 1)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(SERVER)}")
