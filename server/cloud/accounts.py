"""Who may use the engine (pilot = invite only) and deleting a login account (T-030 blockers 3 and 4).

- `access(user_id)` → "ok" | "not_invited" | "no_user". The API refuses "not_invited" with NOT_INVITED (403) and
  "no_user" (the account was deleted; its old token is still signed) with AUTH_INVALID (401). Checked only when
  INVITES is `list` or `supabase` (config.py); production needs `supabase`.
- `may_upload_raw(user_id)` (D-196): until the blur (D-184) exists only accounts with the flag (the owner's) may
  upload customer photos; the API refuses others with UPLOAD_NOT_ALLOWED (403). Checked when INVITES is not `off`.
- `delete(user_id)`: the login account itself (and its invite row), after the API deleted the files and rows. The
  invite row goes last: while the Auth step fails the user stays invited and can try again. Safe to call again (an
  account already gone is not an error).

`SupabaseAccounts`: public.engine_access / engine_may_upload_raw / engine_mark_invite_delete / engine_forget_invite (migration 20261220000002_pilot_invites.sql) and the
Auth admin API (`DELETE /auth/v1/admin/users/{id}`) with the engine's secret key. The engine never sees an email.
`MemoryAccounts`: the fake login (development / tests): allowlists of user ids (INVITE_ALLOWLIST, RAW_UPLOAD_ALLOWLIST),
None = everyone.
Logs and errors: ids only.
"""
import threading
import uuid

ACCESS = ("ok", "not_invited", "no_user")


class MemoryAccounts:
    def __init__(self, allow=None, upload=None):
        self.allow = None if allow is None else {str(uuid.UUID(str(u))) for u in allow}
        self.upload = None if upload is None else {str(uuid.UUID(str(u))) for u in upload}
        self.deleted: set[str] = set()
        self._lock = threading.Lock()

    def access(self, user_id: str) -> str:
        with self._lock:
            if user_id in self.deleted:
                return "no_user"
            return "ok" if self.allow is None or user_id in self.allow else "not_invited"

    def may_upload_raw(self, user_id: str) -> bool:
        with self._lock:
            return user_id not in self.deleted and (self.upload is None or user_id in self.upload)

    def delete(self, user_id: str) -> None:
        with self._lock:
            self.deleted.add(user_id)
            for s in (self.allow, self.upload):
                if s is not None:
                    s.discard(user_id)


class SupabaseAccounts:
    def __init__(self, client):
        self.c = client

    def access(self, user_id: str) -> str:
        from .supabase import SupabaseUnavailable
        res = self.c.rpc("engine_access", {"p_user": user_id})
        if res not in ACCESS:
            raise SupabaseUnavailable("engine_access: unexpected answer")     # fail closed: no answer, no entry
        return res

    def may_upload_raw(self, user_id: str) -> bool:
        from .supabase import SupabaseUnavailable
        res = self.c.rpc("engine_may_upload_raw", {"p_user": user_id})
        if not isinstance(res, bool):
            raise SupabaseUnavailable("engine_may_upload_raw: unexpected answer")   # fail closed
        return res

    def delete(self, user_id: str) -> None:
        uuid.UUID(user_id)
        self.c.rpc("engine_mark_invite_delete", {"p_user": user_id})          # 1. mark the invite row with the id
        r = self.c._send("DELETE", f"/auth/v1/admin/users/{user_id}")         # 2. the login account (email)
        if r.status_code not in (200, 204, 404):                              # 404: already gone (idempotent)
            self.c._fail(r)
        self.c.rpc("engine_forget_invite", {"p_user": user_id})               # 3. the invite row, LAST
