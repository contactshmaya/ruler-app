-- T-033 (T-030 item 8, billing review 3): the D-151 grace must not come back when a photo is deleted and uploaded again.
--
-- The engine counts a job's automatic-map tries against its cap (MAX_PHOTOS_PER_PROJECT) from the jobs rows, which go
-- with a deleted photo (cascade). This column keeps the tries of the job's deleted photos; the engine adds to it in
-- DELETE /api/v1/photos/{id} before the rows go (compare-and-set PATCH, server/cloud/supabase.py) and only ever adds.
--
-- NOT APPLIED. Dev first after QA; production needs the owner's tap (rule C3). Apply BEFORE the engine that reads it
-- (without the column a photo delete answers 500, fail closed). Not destructive: one column with a default, no row
-- changes beyond the default, no policy change.
--
-- Grants (rule of 20261220000003_explicit_grants.sql): no new table, sequence or function, so no new GRANT and no new
-- object in server/scripts/expected_privileges.json. The table-level grants of 20261220000003 cover the new column:
-- the engine role reads and writes it; `authenticated` can only SELECT its own rows (RLS projects_read_own), and the
-- table-wide revoke of insert / update / delete from browser roles (20261214000001) stays, so a carpenter can't reset it.
--
-- Safe to run twice.

alter table public.projects add column if not exists map_tries_deleted int not null default 0
  check (map_tries_deleted >= 0);

comment on column public.projects.map_tries_deleted is
  'D-151 cap tries (grace tries + accepted maps) of this job''s deleted photos; only goes up (T-033)';
