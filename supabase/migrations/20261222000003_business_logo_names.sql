-- T-040c (Vera's T-040b note): each logo upload gets its own file name, so logo_path can be set by compare-and-set and
-- the file it replaced deleted afterwards without ever deleting the file logo_path names (cloud/business.py).
--
-- The check on business_profiles.logo_path (20261222000002) allowed only `<user_id>/business/logo.png|jpg`. It now
-- also allows `<user_id>/business/logo-<16 hex>.png|jpg` – still only the row's own user's `business/` folder
-- (user_id::text is a uuid: hex digits and hyphens only, so it is safe inside the pattern). The old names stay allowed
-- (rows written before this change keep working).
--
-- Constraint names: 20261222000002 left the check unnamed. It reads TWO columns (logo_path and user_id), so Postgres
-- names it `<table>_check` = `business_profiles_check` (a one-column check would be `<table>_<column>_check`; checked
-- on DEV with pg_constraint, T-040c QA). That one is dropped here, and the widened check gets an explicit name,
-- `business_profiles_logo_path_check`, so later migrations can rely on it. Both drops are IF EXISTS, so a re-run (or a
-- database that already has the explicit name) ends the same.
--
-- Not destructive: no data changes; the check only gets wider. No table, policy or grant changes, so
-- server/scripts/expected_privileges.json is unchanged.

alter table public.business_profiles drop constraint if exists business_profiles_check;

alter table public.business_profiles drop constraint if exists business_profiles_logo_path_check;

alter table public.business_profiles add constraint business_profiles_logo_path_check check (
  logo_path is null
  or logo_path ~ ('^' || user_id::text || '/business/logo(-[0-9a-f]{16})?\.(png|jpg)$')
);
