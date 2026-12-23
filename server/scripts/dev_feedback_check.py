"""Live DEVELOPMENT check of the feedback route end to end (T-047): real Supabase Auth + Postgres, $0.

  1. makes a throwaway test user (example.com) with the admin API (secret key) and signs it in (publishable key);
  2. the engine in-process (TestClient-style ASGI client, AUTH_MODE=supabase, DATA_MODE=supabase, INVITES=off) takes
     a note from that login → one row in public.feedback (read back with the secret key);
  3. the same client_id again → duplicate, still one row;
  4. the user's own token reads its own note through RLS (SELECT policy), and can't post one in another user's name;
  5. deletes the user (auth.users on delete cascade) and checks the note is gone. Cleanup also after a failure.
Refuses the production project (D-107). Never prints a key, a token, the URL or the note's text.

Environment (names only): SUPABASE_URL, SUPABASE_ANON_KEY, SUPABASE_SECRET_KEY (+ optional RLS_TEST_EMAIL_DOMAIN).
Run from server/:  .venv/Scripts/python scripts/dev_feedback_check.py
Exit: 0 = all steps OK · 1 = a step failed · 2 = refused / setup failed · 3 = OK but cleanup left something.
"""
import os
import secrets
import shutil
import sys
import tempfile
import uuid

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PRODUCTION_REF = "tndwcjvgmrhxysfatpii"


def _key_headers(key: str) -> dict:
    h = {"apikey": key}
    if key.startswith("eyJ"):
        h["Authorization"] = f"Bearer {key}"
    return h


def main() -> int:
    env = os.environ
    missing = [n for n in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SECRET_KEY") if not env.get(n)]
    if missing:
        print(f"not run: missing {', '.join(missing)}")
        return 2
    url = env["SUPABASE_URL"].strip().rstrip("/")
    if PRODUCTION_REF in url.lower():
        print("not run: SUPABASE_URL is the production project (DEV only, D-107)")
        return 2
    anon, secret = env["SUPABASE_ANON_KEY"], env["SUPABASE_SECRET_KEY"]
    domain = env.get("RLS_TEST_EMAIL_DOMAIN") or "example.com"

    from cloud.api import create_app
    from cloud.config import Settings
    from tests.asgi_client import Client

    admin = httpx.Client(base_url=url, headers=_key_headers(secret), timeout=20)
    nobody = httpx.Client(base_url=url, headers={"apikey": anon}, timeout=20)
    email, password = f"feedback-check-{secrets.token_hex(6)}@{domain}", secrets.token_urlsafe(24)
    uid, fails, left, code = None, [], [], 2
    tmp = tempfile.mkdtemp(prefix="ruler-feedback-check-")
    app = None

    def rows(cid):
        r = admin.get("/rest/v1/feedback", params={"select": "id,user_id,client_id,screen,project_id",
                                                   "user_id": f"eq.{uid}", "client_id": f"eq.{cid}"})
        return r.status_code, (r.json() if r.status_code == 200 else None)

    try:
        r = admin.post("/auth/v1/admin/users", json={"email": email, "password": password, "email_confirm": True})
        if r.status_code not in (200, 201):
            print(f"setup failed: could not create the test user (HTTP {r.status_code})")
            return 2
        body = r.json()
        uid = str(uuid.UUID(str(body.get("id") or (body.get("user") or {}).get("id"))))
        r = nobody.post("/auth/v1/token", params={"grant_type": "password"}, json={"email": email, "password": password})
        token = r.json().get("access_token") if r.status_code == 200 else None
        if not token:
            print(f"setup failed: the test user could not sign in (HTTP {r.status_code})")
            return 2
        s = Settings(app_tz="UTC", default_user_tz="UTC", local_storage_dir=tmp, auth_mode="supabase",
                     data_mode="supabase", spend_mode="memory", storage_mode="local", invites="off",
                     supabase_url=url, supabase_secret_key=secret)
        app = create_app(s)
        c = Client(app, {"Authorization": f"Bearer {token}", "Accept-Language": "en"})
        cid = f"dev-check-{uuid.uuid4()}"
        note = {"client_id": cid, "screen": "dev-check", "text": "synthetic dev check note", "t": "2026-12-23T06:00:00Z"}

        r = c.post("/api/v1/feedback", json=note)
        ok = r.status_code == 200 and r.json().get("duplicate") is False
        print(f"step 2 post: HTTP {r.status_code} duplicate={r.json().get('duplicate') if r.status_code == 200 else '-'}"
              f"{'' if r.status_code == 200 else ' reason=' + str(r.json().get('reason'))}")
        st, got = rows(cid)
        ok = ok and st == 200 and len(got or []) == 1 and got[0]["user_id"] == uid
        print(f"step 2 row: HTTP {st}, rows={len(got or [])}")
        (fails.append("step 2: note not stored once") if not ok else None)
        first_id = (got or [{}])[0].get("id")

        r = c.post("/api/v1/feedback", json={**note, "text": "a retry"})
        st, got = rows(cid)
        ok = (r.status_code == 200 and r.json().get("duplicate") is True and r.json().get("id") == first_id
              and st == 200 and len(got or []) == 1)
        print(f"step 3 re-post same client_id: HTTP {r.status_code} duplicate="
              f"{r.json().get('duplicate') if r.status_code == 200 else '-'}, rows={len(got or [])}")
        (fails.append("step 3: re-post made a duplicate or failed") if not ok else None)

        me = httpx.Client(base_url=url, headers={"apikey": anon, "Authorization": f"Bearer {token}"}, timeout=20)
        r = me.get("/rest/v1/feedback", params={"select": "id,user_id"})
        mine = r.json() if r.status_code == 200 else []
        ok = r.status_code == 200 and len(mine) == 1 and mine[0]["user_id"] == uid
        print(f"step 4 own read through RLS: HTTP {r.status_code}, rows={len(mine)}")
        (fails.append("step 4: own note not readable through RLS") if not ok else None)
        r = me.post("/rest/v1/feedback", json={"user_id": str(uuid.uuid4()), "client_id": "x", "screen": "s", "text": "t"},
                    headers={"Prefer": "return=minimal"})
        print(f"step 4 note in another user's name: HTTP {r.status_code} (expected 401/403)")
        (fails.append("step 4: insert in another user's name not refused") if r.status_code not in (401, 403) else None)
        me.close()
        code = 1 if fails else 0
    except (httpx.HTTPError, KeyError, ValueError) as e:
        print(f"check stopped: {type(e).__name__}")
        fails.append("stopped")
        code = 1
    finally:
        if app is not None:
            app.state.runner.shutdown()
        if uid:
            r = admin.delete(f"/auth/v1/admin/users/{uid}")
            if r.status_code not in (200, 204):
                left.append(f"auth user {uid} (HTTP {r.status_code})")
            else:
                r = admin.get("/rest/v1/feedback", params={"select": "id", "user_id": f"eq.{uid}"})
                gone = r.status_code == 200 and r.json() == []
                print(f"step 5 user deleted, notes gone (cascade): {gone}"
                      + (" (no feedback table here – migration 20261223000002 not applied)" if r.status_code == 404 else ""))
                if not gone and r.status_code != 404:
                    left.append(f"feedback rows of user {uid}")
        shutil.rmtree(tmp, ignore_errors=True)
        admin.close()
        nobody.close()
    if fails:
        print("dev feedback check FAILED: " + "; ".join(fails))
    elif code == 0:
        print("dev feedback check OK")
    if left:
        print("cleanup incomplete: " + "; ".join(left))
        return 3 if code == 0 else code
    return code


if __name__ == "__main__":
    sys.exit(main())
