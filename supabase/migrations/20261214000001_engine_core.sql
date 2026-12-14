-- Ruler engine core tables (architecture §2, §5; app-CLAUDE §4). Written 2026-12-14 with the engine's Supabase adapter.
-- Every table: RLS on, policies in this same migration. The browser may only READ its own rows (user_id = auth.uid());
-- every write goes through the engine API (cloud/supabase.py), which uses the project's secret key (bypasses RLS)
-- and checks the owner itself on every call. Applying to production needs the owner's tap (rule C3).

-- ---------------------------------------------------------------- tables
create table public.profiles (
  user_id     uuid primary key references auth.users (id) on delete cascade,
  tz          text not null default 'Asia/Jerusalem' check (length(tz) between 1 and 64),
  lang        text not null default 'he' check (lang in ('he', 'en')),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);

create table public.projects (                       -- a carpenter's kitchen job ("עבודה" in the app)
  id                uuid primary key,
  user_id           uuid not null references auth.users (id) on delete cascade,
  title             text not null default '' check (length(title) <= 120),
  training_consent  boolean not null default false,
  created_at        timestamptz not null default now(),
  closed_at         timestamptz,                       -- photos without training consent: deleted 90 days later (D-17)
  unique (id, user_id)
);
create index projects_user_idx on public.projects (user_id, created_at);

create table public.photos (
  id              uuid primary key,
  user_id         uuid not null,
  project_id      uuid not null,
  width           int not null check (width > 0),
  height          int not null check (height > 0),
  small_override  boolean not null default false,      -- D-37: "use it anyway" on a < 1600 px photo
  request_id      uuid not null,
  created_at      timestamptz not null default now(),
  unique (user_id, request_id),
  unique (id, user_id),
  foreign key (project_id, user_id) references public.projects (id, user_id) on delete cascade
);
create index photos_project_idx on public.photos (project_id, created_at);

create table public.map_versions (
  photo_id   uuid not null,
  user_id    uuid not null,
  version    int not null check (version >= 1),
  source     text not null check (source in ('auto', 'edit')),
  map        jsonb not null,
  saved_at   timestamptz not null default now(),
  primary key (photo_id, version),
  foreign key (photo_id, user_id) references public.photos (id, user_id) on delete cascade
);

create table public.jobs (
  id           uuid primary key,
  user_id      uuid not null,
  kind         text not null check (kind in ('auto_map', 'render')),
  request_id   uuid not null,
  fingerprint  text not null,
  photo_id     uuid not null,
  params       jsonb not null default '{}'::jsonb,
  status       text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed')),
  attempts     int not null default 0,
  result       jsonb,
  error        jsonb,
  ledger_id    uuid,
  created_at   timestamptz not null default now(),
  started_at   timestamptz,
  finished_at  timestamptz,
  unique (user_id, kind, request_id),                  -- a double tap / retry is the same job (app-CLAUDE §5)
  foreign key (photo_id, user_id) references public.photos (id, user_id) on delete cascade
);
create index jobs_user_idx on public.jobs (user_id, created_at);

-- ---------------------------------------------------------------- row-level security: read own rows only
alter table public.profiles     enable row level security;
alter table public.projects     enable row level security;
alter table public.photos       enable row level security;
alter table public.map_versions enable row level security;
alter table public.jobs         enable row level security;

create policy profiles_read_own     on public.profiles     for select to authenticated using (user_id = (select auth.uid()));
create policy projects_read_own     on public.projects     for select to authenticated using (user_id = (select auth.uid()));
create policy photos_read_own       on public.photos       for select to authenticated using (user_id = (select auth.uid()));
create policy map_versions_read_own on public.map_versions for select to authenticated using (user_id = (select auth.uid()));
create policy jobs_read_own         on public.jobs         for select to authenticated using (user_id = (select auth.uid()));

-- belt and braces: no write path for browser roles even if a policy is added by mistake
revoke insert, update, delete, truncate on public.profiles, public.projects, public.photos, public.map_versions, public.jobs
  from anon, authenticated;
revoke all on public.profiles, public.projects, public.photos, public.map_versions, public.jobs from anon;

-- ---------------------------------------------------------------- map save with optimistic version (atomic)
-- Raises P0002 'NOT_FOUND' when the photo isn't this user's; P0001 'MAP_CONFLICT:<current>' when base_version is stale.
create or replace function public.engine_save_map(p_user uuid, p_photo uuid, p_source text, p_map jsonb, p_base int)
returns table (version int, saved_at timestamptz)
language plpgsql security definer set search_path = '' as $$
#variable_conflict use_column
declare
  cur int;
begin
  perform 1 from public.photos ph where ph.id = p_photo and ph.user_id = p_user for update;
  if not found then
    raise exception using errcode = 'P0002', message = 'NOT_FOUND';
  end if;
  select coalesce(max(mv.version), 0) into cur from public.map_versions mv where mv.photo_id = p_photo;
  if p_base is not null and p_base <> cur then
    raise exception using errcode = 'P0001', message = 'MAP_CONFLICT:' || cur;
  end if;
  return query
    insert into public.map_versions (photo_id, user_id, version, source, map)
    values (p_photo, p_user, cur + 1, p_source, p_map)
    returning map_versions.version, map_versions.saved_at;
end $$;
revoke all on function public.engine_save_map(uuid, uuid, text, jsonb, int) from public, anon, authenticated;
