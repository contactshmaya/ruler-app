"""Cross-user check against a REAL Supabase project (app-CLAUDE §4). Run after the migrations are applied to the dev
project; later on every push (CI, with the values as CI secrets – owner's setup).

From the browser's side: two test users (A, B) log in with the publishable (anon) key only. Expected:
  - A sees only A's rows; B can read none of A's rows in profiles / projects / photos / map_versions / jobs;
  - neither can insert, update or delete any row in those tables (writes go through the engine only);
  - neither can call the engine_* functions or read anything in schema billing;
  - B can't download A's photos / renders from Storage; anon (not logged in) can't read anything.
A must already own at least one project with a photo (make it through the engine API with A's token first).

Environment (names only; the owner sets the values, the script never prints them):
  SUPABASE_URL, SUPABASE_ANON_KEY, RLS_USER_A_TOKEN, RLS_USER_B_TOKEN   (access tokens of two test users)
Run from server/:  .venv/Scripts/python scripts/rls_check.py      → exit 0 = all refused as expected
"""
import os
import sys

import httpx

TABLES = ("profiles", "projects", "photos", "map_versions", "jobs")
FUNCS = ("engine_reserve", "engine_settle", "engine_spend_status", "engine_expire_stale", "engine_save_map")


def main() -> int:
    try:
        url, anon = os.environ["SUPABASE_URL"].rstrip("/"), os.environ["SUPABASE_ANON_KEY"]
        tok_a, tok_b = os.environ["RLS_USER_A_TOKEN"], os.environ["RLS_USER_B_TOKEN"]
    except KeyError as e:
        print(f"missing environment variable {e.args[0]}")
        return 2
    fails = []

    def client(token):
        h = {"apikey": anon}
        if token:
            h["Authorization"] = f"Bearer {token}"
        return httpx.Client(base_url=url, headers=h, timeout=15)

    a, b, nobody = client(tok_a), client(tok_b), client(None)
    a_rows = {t: a.get(f"/rest/v1/{t}", params={"select": "*"}).json() for t in TABLES}
    if not a_rows["photos"]:
        print("user A has no photo yet – make one through the engine API first")
        return 2
    a_user = a_rows["projects"][0]["user_id"]
    for t in TABLES:
        for who, c in (("B", b), ("anon", nobody)):
            r = c.get(f"/rest/v1/{t}", params={"select": "*", "user_id": f"eq.{a_user}"})
            if r.status_code == 200 and r.json():
                fails.append(f"{who} read A's {t}")
        for who, c in (("A", a), ("B", b)):
            r = c.post(f"/rest/v1/{t}", json={"user_id": a_user}, headers={"Prefer": "return=minimal"})
            if r.status_code < 400:
                fails.append(f"{who} inserted into {t}")
            r = c.patch(f"/rest/v1/{t}", params={"user_id": f"eq.{a_user}"}, json={"user_id": a_user},
                        headers={"Prefer": "return=representation"})
            if r.status_code < 400 and r.json():
                fails.append(f"{who} updated {t}")
            r = c.delete(f"/rest/v1/{t}", params={"user_id": f"eq.{a_user}"}, headers={"Prefer": "return=representation"})
            if r.status_code < 400 and r.json():
                fails.append(f"{who} deleted from {t}")
    for f in FUNCS:
        for who, c in (("A", a), ("anon", nobody)):
            if c.post(f"/rest/v1/rpc/{f}", json={}).status_code < 400:
                fails.append(f"{who} called {f}")
    for who, c in (("A", a), ("anon", nobody)):
        r = c.get("/rest/v1/ledger", headers={"Accept-Profile": "billing"})
        if r.status_code < 400:
            fails.append(f"{who} reached schema billing")
    ph = a_rows["photos"][0]
    key = f"{a_user}/{ph['project_id']}/{ph['id']}/work.jpg"
    if a.get(f"/storage/v1/object/authenticated/photos/{key}").status_code != 200:
        fails.append("A can't read A's own photo (storage policy too strict?)")
    for who, c in (("B", b), ("anon", nobody)):
        if c.get(f"/storage/v1/object/authenticated/photos/{key}").status_code == 200:
            fails.append(f"{who} downloaded A's photo")
        if c.post(f"/storage/v1/object/photos/{key}", content=b"x", headers={"x-upsert": "true"}).status_code < 400:
            fails.append(f"{who} overwrote A's photo")
    if c.get(f"/storage/v1/object/public/photos/{key}").status_code == 200:
        fails.append("photos bucket is public")
    print("RLS check: OK – every cross-user access refused" if not fails else "RLS check FAILED:\n  " + "\n  ".join(fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
