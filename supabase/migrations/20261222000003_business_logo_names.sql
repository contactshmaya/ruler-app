-- T-040c (Vera's T-040b note): each logo upload gets its own file name, so logo_path can be set by compare-and-set and
-- the file it replaced deleted afterwards without ever deleting the file logo_path names (cloud/business.py).
--
-- The check on business_profiles.logo_path (20261222000002) allowed only `<user_id>/business/logo.png|jpg`. It now
-- also allows `<user_id>/business/logo-<16 hex>.png|jpg` – still only the row's own user's `business/` folder
-- (user_id::text is a uuid: hex digits and hyphens only, so it is safe inside the pattern). The old names stay allowed
-- (rows written before this change keep working).
--
-- Not destructive: no data changes; the check only gets wider. No table, policy or grant changes, so
-- server/scripts/expected_privileges.json is unchanged. The constraint name is Postgres's name for the column check of
-- 20261222000002 (`<table>_<column>_check`); the drop has no IF EXISTS on purpose, so a different name fails loudly
-- instead of leaving the narrow check in place.

alter table public.business_profiles drop constraint business_profiles_logo_path_check;

alter table public.business_profiles add constraint business_profiles_logo_path_check check (
  logo_path is null
  or logo_path ~ ('^' || user_id::text || '/business/logo(-[0-9a-f]{16})?\.(png|jpg)$')
);
