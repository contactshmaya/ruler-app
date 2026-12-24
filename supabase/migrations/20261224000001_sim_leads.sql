-- T-073 (D-235): leads from the maker-site simulator ("send to a carpenter" on /s/<maker>).
--
-- Written only by the engine (POST /api/v1/sim/{maker}/leads, server/cloud/sim.py, secret key) when SIM_LEADS=supabase.
-- Demo rule: a lead is STORED ONLY, never sent anywhere (no email, webhook or outside call).
-- A homeowner has no login: `user_id` is the visitor's pseudonymous id (uuid5 of the maker and the device's random id),
-- NOT an auth user (no foreign key, like billing.ledger.user_id), so a repeated send (same id + request id) is stored
-- once. Named user_id so the cross-user check (server/scripts/rls_check.py, ENGINE_ONLY) covers it like quote_pins.
-- The photos are in the private `photos` bucket under `<user_id>/sim-leads/<lead id>/<n>.jpg` (faces and people blurred, EXIF dropped); `photo_paths` lists them.
-- `privacy_consent` must be true (the form's required tick); `marketing_opt_in` is a separate, unticked-by-default tick.
-- No prices in any column.
--
-- Access: RLS on, NO client policy (like the spend tables): anon and authenticated get nothing. service_role (the
-- engine): all. Grants are explicit (rule of 20261220000003_explicit_grants.sql): ALL revoked first, so DEV and
-- production end the same; server/scripts/expected_privileges.json lists the result.
-- Additive: a new table, nothing existing changes. Production needs the owner's tap (C3).

create table public.sim_leads (
  id               uuid primary key default gen_random_uuid(),
  maker            text not null check (maker ~ '^[a-z0-9][a-z0-9-]{1,31}$'),
  user_id          uuid not null,                       -- the visitor's pseudonymous id; no foreign key
  request_id       uuid not null,
  first_name       text not null check (char_length(first_name) between 1 and 60),
  contact          text not null check (char_length(contact) between 3 and 254),
  contact_kind     text not null check (contact_kind in ('phone', 'email')),
  region           text not null check (region in ('north', 'centre', 'south')),
  privacy_consent  boolean not null check (privacy_consent),
  consent_version  text not null check (char_length(consent_version) <= 40),
  marketing_opt_in boolean not null default false,
  model_code       text check (model_code is null or model_code ~ '^[A-Z][A-Z0-9-]{1,15}$'),
  colour_code      text check (colour_code is null or colour_code ~ '^[A-Z][A-Z0-9-]{1,15}$'),
  fronts           integer not null default 0 check (fronts between 0 and 1000),
  photo_paths      text[] not null default '{}' check (cardinality(photo_paths) <= 3),
  lang             text not null default 'he' check (lang in ('he', 'en')),
  created_at       timestamptz not null default now(),
  unique (user_id, request_id)
);
create index sim_leads_created_idx on public.sim_leads (maker, created_at desc);

alter table public.sim_leads enable row level security;

revoke all on public.sim_leads from anon, authenticated, service_role;
grant select, insert, update, delete on public.sim_leads to service_role;
