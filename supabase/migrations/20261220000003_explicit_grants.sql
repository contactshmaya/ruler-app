-- T-030 explicit_grants (go-live step 3 QA, evidence reviews/2026-12-20_step3_db_evidence.md §7b).
--
-- Why: newer Supabase projects (production, Ruler-Kitchens) give NO default privileges on new tables and functions in
-- `public`. The DEV project still has the old defaults, so the same migrations left production without:
--   - SELECT for `authenticated` on the 5 public tables (the browser's own-row read policies could never match), and
--   - SELECT / INSERT / UPDATE / DELETE for `service_role` on those tables and EXECUTE on the engine_* functions
--     (the engine could not work at all): the 6 of the earlier migrations, the 2 of
--     20261220000001_reserve_v2_env_caps.sql (engine_reserve_v2, engine_spend_status_v2) and the 3 invite functions of
--     20261220000002_pilot_invites.sql (engine_access, engine_may_upload_raw, engine_mark_invite_delete,
--     engine_forget_invite).
-- Order: runs after 20261220000001 and 20261220000002; if their functions are missing it stops with a clear message
-- (nothing granted, the whole migration rolls back).
-- This migration grants exactly what DEV has, so production = DEV. `server/scripts/rls_check.py privileges` compares a
-- project's full privilege matrix (anon / authenticated / service_role over public + billing + access) with
-- `server/scripts/expected_privileges.json` and fails on ANY difference.
--
-- Additive and idempotent (GRANT of a privilege already held is a no-op); nothing is revoked.
-- Nothing to anon. Nothing on schemas billing and access (nor on access.invites): the engine reaches them only through
-- the security-definer public.engine_* functions (DEV has no billing grants either), so no USAGE is needed there.
-- public.rls_auto_enable is left alone (owner's own migration revoked its EXECUTE from PUBLIC on production; allowed
-- difference in the privilege check).
-- Row access for `authenticated` is still decided by RLS: SELECT only reaches rows the read-own policies allow.
--
-- RULE FOR FUTURE MIGRATIONS: every migration that creates a table, sequence or function must GRANT what it needs
-- explicitly, the same way as below (never rely on the project's default privileges), and add the new object to
-- server/scripts/expected_privileges.json in the same change.

grant select on public.profiles, public.projects, public.photos, public.map_versions, public.jobs to authenticated;

grant select, insert, update, delete
  on public.profiles, public.projects, public.photos, public.map_versions, public.jobs
  to service_role;

grant execute on function public.engine_save_map(uuid, uuid, text, jsonb, int) to service_role;
grant execute on function public.engine_reserve(uuid, uuid, uuid, text, text, numeric, text, boolean) to service_role;
grant execute on function public.engine_settle(uuid, numeric, boolean) to service_role;
grant execute on function public.engine_spend_status(uuid, text) to service_role;
grant execute on function public.engine_expire_stale(interval) to service_role;
grant execute on function public.engine_add_project(uuid, uuid, text, boolean, timestamptz) to service_role;

-- Functions of 20261220000001 (reserve v2) and 20261220000002 (invites): those migrations must be applied first
do $$
begin
  if to_regprocedure('public.engine_reserve_v2(uuid, uuid, uuid, text, text, numeric, text, boolean, boolean, int, numeric, numeric)') is null
     or to_regprocedure('public.engine_spend_status_v2(uuid, text, boolean, int, numeric, numeric)') is null then
    raise exception 'explicit_grants: reserve v2 functions missing - apply 20261220000001_reserve_v2_env_caps.sql first';
  end if;
  if to_regprocedure('public.engine_access(uuid)') is null
     or to_regprocedure('public.engine_may_upload_raw(uuid)') is null
     or to_regprocedure('public.engine_mark_invite_delete(uuid)') is null
     or to_regprocedure('public.engine_forget_invite(uuid)') is null then
    raise exception 'explicit_grants: invite functions missing - apply 20261220000002_pilot_invites.sql first';
  end if;
end $$;
grant execute on function public.engine_reserve_v2(uuid, uuid, uuid, text, text, numeric, text, boolean, boolean, int,
                                                  numeric, numeric) to service_role;
grant execute on function public.engine_spend_status_v2(uuid, text, boolean, int, numeric, numeric) to service_role;
grant execute on function public.engine_access(uuid) to service_role;
grant execute on function public.engine_may_upload_raw(uuid) to service_role;
grant execute on function public.engine_mark_invite_delete(uuid) to service_role;
grant execute on function public.engine_forget_invite(uuid) to service_role;
