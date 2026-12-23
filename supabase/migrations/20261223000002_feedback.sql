-- T-047 (D-101): in-app feedback notes reach us. One row per note the carpenter sent from any screen.
--
-- The engine (POST /api/v1/feedback, cloud/feedback.py, secret key) writes; it checks and clamps every field first.
-- `client_id` is the note's id made on the device: a note sent again (a retry, a flush after the connection came back)
-- hits unique (user_id, client_id) and is stored once. `created_at` is the note's own time from the device (clamped by
-- the engine to the last 400 days, never in the future); `received_at` is when the server took it.
-- Never a photo and never a map: the note holds its screen id, the text and, where there is one, the job (project),
-- photo or background-job id it was written on. No foreign keys on those ids: a note stays readable after its job or
-- photo is deleted (it holds no image data, only the ids); it goes with the account (auth.users on delete cascade).
--
-- Access: RLS on, policies in this same migration. authenticated: INSERT and SELECT of its own rows only (user_id =
-- auth.uid()); no UPDATE / DELETE. anon: nothing. service_role (the engine): all.
-- Grants are explicit (rule of 20261220000003_explicit_grants.sql): ALL revoked first, so DEV and production end the
-- same; server/scripts/expected_privileges.json lists the result.
-- Additive: a new table, nothing existing changes. Production needs the owner's tap (C3); the coder applies DEV only.

create table public.feedback (
  id           uuid primary key default gen_random_uuid(),
  user_id      uuid not null references auth.users (id) on delete cascade,
  client_id    text not null check (char_length(client_id) between 1 and 64),
  screen       text not null check (char_length(screen) between 1 and 64),
  text         text not null check (char_length(text) between 1 and 5000),
  project_id   uuid,
  photo_id     uuid,
  job_id       uuid,
  app_version  text check (app_version is null or char_length(app_version) <= 32),
  created_at   timestamptz not null default now(),
  received_at  timestamptz not null default now(),
  unique (user_id, client_id)
);
create index feedback_received_idx on public.feedback (received_at desc);

alter table public.feedback enable row level security;

create policy feedback_select_own on public.feedback
  for select to authenticated using (user_id = (select auth.uid()));
create policy feedback_insert_own on public.feedback
  for insert to authenticated with check (user_id = (select auth.uid()));

revoke all on public.feedback from anon, authenticated, service_role;
grant select, insert on public.feedback to authenticated;
grant select, insert, update, delete on public.feedback to service_role;
