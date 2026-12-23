"""Read the latest feedback notes (T-047, table feedback, migration 20261223000002). Read-only.

DEV by default: refuses the production project unless `--prod` is given (D-107). Uses the project's secret key
(reads every user's notes, as the engine does); never prints a key or the project URL.

Environment (names only; the values are set by the owner / CTO, never printed):
  SUPABASE_URL, SUPABASE_SECRET_KEY
Run from server/:
  .venv/Scripts/python scripts/feedback_read.py                 latest 20 notes on the project the env points to
  .venv/Scripts/python scripts/feedback_read.py --limit 50      more
  .venv/Scripts/python scripts/feedback_read.py --user <uuid>   one account's notes
  .venv/Scripts/python scripts/feedback_read.py --json          as JSON lines
  .venv/Scripts/python scripts/feedback_read.py --prod          production (only with this flag)
Exit: 0 = listed (also "no notes") · 2 = refused / not configured / the database did not answer.
"""
import argparse
import json
import os
import sys
import uuid
from urllib.parse import urlsplit

import httpx

PRODUCTION_REF = "tndwcjvgmrhxysfatpii"          # Ruler-Kitchens = production (D-107)
COLUMNS = "id,received_at,created_at,user_id,screen,text,project_id,photo_id,job_id,app_version,client_id"


class Refused(Exception):
    """Messages name variables, never values."""


def config(env, prod: bool) -> tuple[str, str, bool]:
    missing = [n for n in ("SUPABASE_URL", "SUPABASE_SECRET_KEY") if not env.get(n)]
    if missing:
        raise Refused(f"missing environment variable(s): {', '.join(missing)}")
    url = env["SUPABASE_URL"].strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise Refused("SUPABASE_URL is not a URL")
    is_prod = PRODUCTION_REF in url.lower()
    if is_prod and not prod:
        raise Refused("SUPABASE_URL is the production project – refused without --prod (DEV by default, D-107)")
    return url, env["SUPABASE_SECRET_KEY"], is_prod


def fetch(url: str, key: str, limit: int, user: str | None, transport=None) -> list[dict]:
    headers = {"apikey": key}
    if key.startswith("eyJ"):                    # a legacy JWT-shaped key also goes in Authorization
        headers["Authorization"] = f"Bearer {key}"
    params = {"select": COLUMNS, "order": "received_at.desc", "limit": str(limit)}
    if user:
        params["user_id"] = f"eq.{user}"
    try:
        with httpx.Client(base_url=url, headers=headers, timeout=20, transport=transport) as c:
            r = c.get("/rest/v1/feedback", params=params)
    except httpx.HTTPError as e:
        raise Refused(f"the database did not answer ({type(e).__name__})")
    if r.status_code != 200:
        raise Refused(f"reading feedback failed (HTTP {r.status_code}) – migration 20261223000002 applied? "
                      f"SUPABASE_SECRET_KEY the secret key of this project?")
    rows = r.json()
    return rows if isinstance(rows, list) else []


def show(rows: list[dict], as_json: bool, out=print) -> None:
    if as_json:
        for row in rows:
            out(json.dumps(row, ensure_ascii=False))
        return
    if not rows:
        out("no feedback notes")
        return
    for row in rows:
        where = " ".join(f"{k}={row[k]}" for k in ("project_id", "photo_id", "job_id") if row.get(k))
        out(f"-- {row.get('received_at')} (written {row.get('created_at')})  user={row.get('user_id')}  "
            f"screen={row.get('screen')}{('  ' + where) if where else ''}")
        out(str(row.get("text", "")))
    out(f"{len(rows)} note(s), newest first")


def main(argv=None, env=None, transport=None, out=print) -> int:
    ap = argparse.ArgumentParser(description="List the latest feedback notes (DEV unless --prod).")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--user", help="only this account's notes (user id)")
    ap.add_argument("--json", action="store_true", help="JSON lines")
    ap.add_argument("--prod", action="store_true", help="allow the production project")
    a = ap.parse_args(argv)
    try:
        if not 1 <= a.limit <= 1000:
            raise Refused("--limit must be 1..1000")
        user = None
        if a.user:
            try:
                user = str(uuid.UUID(a.user))
            except ValueError:
                raise Refused("--user is not a user id (UUID)")
        url, key, is_prod = config(os.environ if env is None else env, a.prod)
        rows = fetch(url, key, a.limit, user, transport=transport)
    except Refused as e:
        out(f"feedback_read: {e}")
        return 2
    if not a.json:
        out(f"project: {'PRODUCTION' if is_prod else 'development'}")
    show(rows, a.json, out)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")       # Hebrew notes on a Windows console
    sys.exit(main())
