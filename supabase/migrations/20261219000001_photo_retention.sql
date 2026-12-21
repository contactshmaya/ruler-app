-- T-025 (D-181 item 3, D-17, CTO 2026-12-19): photo retention. A closed job without the training tick has its photos
-- and renders deleted PHOTO_RETENTION_DAYS (90) after `closed_at`; an open job with no activity for
-- INACTIVE_CLOSE_MONTHS (6) counts as closed at last activity + 6 months. Both numbers live in ONE place:
-- server/cloud/retention.py (not in SQL). The purge itself is server/scripts/retention_purge.py (engine, secret key).
--
-- NOT APPLIED. Dev first after QA; production needs the owner's tap (rule C3). Not destructive: one nullable column
-- and two partial indexes; no row changes, no policy changes, no extension.
--
-- RLS: no new table, no new policy. projects keeps RLS on and only projects_read_own (select own rows). The new column
-- is readable by the owner like every other column and writable by nobody but the engine (the table-wide revoke of
-- insert / update / delete from anon + authenticated in 20261214000001 stays; no column grant here). The browser can
-- therefore not set closed_at or photos_purged_at (it can't stop or start the retention clock).
-- Storage (checked for T-025, unchanged): buckets photos / renders / training are private; the only storage policy is
-- storage_read_own_photos_renders (select, own first folder, photos + renders). No insert / update / delete policy for
-- browser roles: deleting a photo or a job goes through the engine API (DELETE /api/v1/photos/{id},
-- DELETE /api/v1/projects/{id}), which checks the owner. server/scripts/rls_check.py proves both against the dev project.
--
-- Scheduling (proposal, nothing enabled here): run `python scripts/retention_purge.py` once a day from the engine's
-- host (e.g. a Railway cron service with the engine's variables). pg_cron would also need pg_net or SQL-side storage
-- deletion (Storage objects must be deleted through the Storage API, not by deleting rows of storage.objects), so it is
-- not proposed for now. If pg_cron is ever wanted, the owner enables it on the plan first; no migration enables it.
--
-- Safe to run twice: every step checks first.

alter table public.projects add column if not exists photos_purged_at timestamptz;   -- T-025: purge done (rows stay)

comment on column public.projects.closed_at is
  'Closed by the carpenter (PATCH closed=true) or by inactivity (last activity + 6 months). Photos of a closed job '
  'without training consent are deleted 90 days later (D-17, server/cloud/retention.py)';
comment on column public.projects.photos_purged_at is
  'When the retention purge deleted this job''s photos and renders (T-025); null = not purged';

-- the daily purge reads closed, un-ticked, not yet purged jobs by closed_at
create index if not exists projects_purge_idx on public.projects (closed_at)
  where closed_at is not null and photos_purged_at is null and training_consent = false;
-- the inactivity step reads open jobs by age
create index if not exists projects_open_idx on public.projects (created_at) where closed_at is null;
