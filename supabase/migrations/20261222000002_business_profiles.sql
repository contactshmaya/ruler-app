-- T-040 item 4: the carpenter's business details + logo, shown on the customer's estimate.
--
-- One row per account (user_id = the profile's). Text fields only, each with a length cap; the logo itself is a file in
-- the private `photos` bucket at `<user_id>/business/logo.png` or `.jpg` (re-encoded by the engine: PNG / JPEG,
-- ≤ 1 MB, ≤ 1024 px, no EXIF); `logo_path` may only name that folder of the row's own user.
--
-- Access, as every other user table (engine_core): RLS on, policies in this same migration – own row only, for
-- select, insert, update and delete. The engine (service_role, secret key) writes; the browser roles get SELECT only
-- (the own-row read). The insert / update / delete policies are there so a later browser write path (a GRANT) is
-- already limited to the own row; until then the grants keep browser writes closed (belt and braces, as engine_core).
-- Grants are explicit (rule of 20261220000003_explicit_grants.sql): ALL revoked first, so DEV (old default
-- privileges) and production (none) end the same; server/scripts/expected_privileges.json lists the result.
-- The row goes with the profile (on delete cascade), so account delete removes it; the logo file goes with the
-- account's files (storage delete_owner).
-- Additive: a new table, nothing existing changes.

create table public.business_profiles (
  user_id      uuid primary key references public.profiles (user_id) on delete cascade,
  name         text not null default '' check (length(name) <= 120),
  phone        text not null default '' check (length(phone) <= 40),
  email        text not null default '' check (length(email) <= 254),
  address      text not null default '' check (length(address) <= 240),
  tax_id       text not null default '' check (length(tax_id) <= 40),          -- ח.פ. / עוסק מורשה / EIN
  logo_path    text check (logo_path is null
                           or logo_path in (user_id::text || '/business/logo.png', user_id::text || '/business/logo.jpg')),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);

alter table public.business_profiles enable row level security;

create policy business_profiles_select_own on public.business_profiles
  for select to authenticated using (user_id = (select auth.uid()));
create policy business_profiles_insert_own on public.business_profiles
  for insert to authenticated with check (user_id = (select auth.uid()));
create policy business_profiles_update_own on public.business_profiles
  for update to authenticated using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));
create policy business_profiles_delete_own on public.business_profiles
  for delete to authenticated using (user_id = (select auth.uid()));

revoke all on public.business_profiles from anon, authenticated, service_role;
grant select on public.business_profiles to authenticated;
grant select, insert, update, delete on public.business_profiles to service_role;
