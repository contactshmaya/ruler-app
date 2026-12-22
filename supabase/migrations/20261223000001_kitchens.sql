-- T-042 P1 (D-211, D-212): one kitchen structure per job, built from all of the job's photos.
--
-- One row per saved version of a job's kitchen document (like map_versions): the photo order left to right, the kitchen
-- fronts with their global numbers and their sightings (photo id + the map's front id), the carpenter's "size from this
-- photo" pick and the linked pairs (proposed / confirmed). The document is checked by the engine (cloud/kitchen.py);
-- `doc` is capped here too. Every photo id in it belongs to the same job (checked by the engine on save).
--
-- Access, as every other user table (engine_core): RLS on, policies in this same migration – own rows only. The engine
-- (service_role, secret key) writes; the browser roles get SELECT only (the own-row read). The insert / update / delete
-- policies are there so a later browser write path (a GRANT) is already limited to the own rows; until then the grants
-- keep browser writes closed (belt and braces, as engine_core and business_profiles).
-- Grants are explicit (rule of 20261220000003_explicit_grants.sql): ALL revoked first, so DEV and production end the
-- same; server/scripts/expected_privileges.json lists the result.
-- The rows go with the job (foreign key to projects (id, user_id), on delete cascade), so a job delete and an account
-- delete remove them. No image data, no names: ids, numbers and front ids only.
-- Additive: a new table, nothing existing changes. NOT APPLIED by the coder: production needs the owner's tap (C3).

create table public.kitchens (
  project_id  uuid not null,
  user_id     uuid not null,
  version     int not null check (version >= 1),
  doc         jsonb not null check (jsonb_typeof(doc) = 'object' and pg_column_size(doc) <= 262144),
  saved_at    timestamptz not null default now(),
  primary key (project_id, version),
  foreign key (project_id, user_id) references public.projects (id, user_id) on delete cascade
);
create index kitchens_user_idx on public.kitchens (user_id, project_id);

alter table public.kitchens enable row level security;

create policy kitchens_select_own on public.kitchens
  for select to authenticated using (user_id = (select auth.uid()));
create policy kitchens_insert_own on public.kitchens
  for insert to authenticated with check (user_id = (select auth.uid()));
create policy kitchens_update_own on public.kitchens
  for update to authenticated using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
create policy kitchens_delete_own on public.kitchens
  for delete to authenticated using (user_id = (select auth.uid()));

revoke all on public.kitchens from anon, authenticated, service_role;
grant select on public.kitchens to authenticated;
grant select, insert, update, delete on public.kitchens to service_role;
