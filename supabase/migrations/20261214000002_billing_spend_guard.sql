-- Server spend guard (design product-governance/design/2026-11-28_server-spend-guard.md, caps D-11). 2026-12-14.
-- Schema `billing` is not exposed to the browser API; RLS on with NO policies; the browser roles get nothing.
-- The engine calls only the public.engine_* functions below (security definer), with its secret key.
-- Same rules as the engine's in-memory guard (cloud/spend.py, tested): kill · user's maps today (their midnight) ·
-- app spend today (Israel day) · app spend this month. Money charged on a failed call also counts (safer than the
-- design text). A repeated (user, request id) returns the first reservation, but only while the kill switch is off
-- (the kill switch is checked first). Fail closed is on the engine side; a missing limits row is an error everywhere.
-- User's day: each ledger row keeps the user's time zone at reservation; a map counts toward "today" while it is today
-- in that zone OR the user's current one, so a time-zone change can't free quota early (billing.user_day).
-- Rev 2026-12-14 (T-006 qa findings 5-7), before this file was ever applied.
-- Limits are changed only by the owner (SQL in the dashboard): update billing.limits set ... where id = 1;

create schema if not exists billing;
revoke all on schema billing from public, anon, authenticated;

create table billing.limits (
  id                   int primary key default 1 check (id = 1),
  kill_switch          boolean not null default false,
  per_user_daily_maps  int not null default 20 check (per_user_daily_maps >= 0),
  daily_usd            numeric(10, 2) not null default 10 check (daily_usd >= 0),
  monthly_usd          numeric(10, 2) not null default 200 check (monthly_usd >= 0),
  app_tz               text not null default 'Asia/Jerusalem',
  updated_by           text not null default 'migration',
  updated_at           timestamptz not null default now()
);
insert into billing.limits (id) values (1) on conflict do nothing;

create table billing.ledger (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null,                          -- no foreign key: money records stay after an account is deleted
  job_id      uuid,
  request_id  uuid not null,
  user_tz     text not null check (length(user_tz) between 1 and 64),   -- the user's zone at reservation
  service     text not null,
  kind        text not null,
  est_usd     numeric(10, 4) not null check (est_usd >= 0),
  actual_usd  numeric(10, 4) check (actual_usd >= 0),
  status      text not null default 'reserved' check (status in ('reserved', 'settled', 'failed')),
  created_at  timestamptz not null default now(),
  settled_at  timestamptz,
  unique (user_id, request_id)
);
create index ledger_created_idx on billing.ledger (created_at);
create index ledger_user_idx on billing.ledger (user_id, created_at);

create table billing.alerts (
  id          bigserial primary key,
  month       text not null,                          -- YYYY-MM in the app's time zone
  level       text not null check (level in ('usage_100', 'monthly_cap', 'daily_cap', 'kill')),
  step_usd    numeric(10, 2) not null,
  amount_usd  numeric(10, 4) not null,
  created_at  timestamptz not null default now(),
  seen        boolean not null default false,
  unique (month, level, step_usd)                      -- each alert once per month
);

alter table billing.limits enable row level security;
alter table billing.ledger enable row level security;
alter table billing.alerts enable row level security;
revoke all on all tables in schema billing from public, anon, authenticated;

create or replace function billing.cost(p_status text, p_est numeric, p_actual numeric)
returns numeric language sql immutable set search_path = '' as $$
  select case when p_status = 'failed' then coalesce(p_actual, 0) else coalesce(p_actual, p_est) end
$$;

-- ---------------------------------------------------------------- the user's maps today (see the header)
create or replace function billing.user_day(p_user uuid, p_user_tz text, p_now timestamptz,
                                            out used int, out resets_at timestamptz)
language sql stable set search_path = '' as $$
  with counted as (                                          -- per map: when it stops counting
    select greatest(
             case when (l.created_at at time zone p_user_tz)::date = (p_now at time zone p_user_tz)::date
                  then (date_trunc('day', p_now at time zone p_user_tz) + interval '1 day') at time zone p_user_tz end,
             case when (l.created_at at time zone l.user_tz)::date = (p_now at time zone l.user_tz)::date
                  then (date_trunc('day', p_now at time zone l.user_tz) + interval '1 day') at time zone l.user_tz end
           ) as ends_at
      from billing.ledger l
     where l.user_id = p_user and l.kind = 'map' and l.status <> 'failed'
       and l.created_at > p_now - interval '3 days'          -- "today" in any zone is within the last ~50 h
  )
  select count(*)::int,
         coalesce(max(ends_at),
                  (date_trunc('day', p_now at time zone p_user_tz) + interval '1 day') at time zone p_user_tz)
    from counted
   where ends_at is not null
$$;

-- ---------------------------------------------------------------- reserve
create or replace function public.engine_reserve(p_user uuid, p_job uuid, p_request uuid, p_service text, p_kind text,
                                                 p_est numeric, p_user_tz text)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  lim         billing.limits%rowtype;
  t           timestamptz := now();
  user_reset  timestamptz;
  used        int;
  existing    uuid;
  spent_day   numeric;
  spent_month numeric;
  new_id      uuid;
begin
  perform pg_advisory_xact_lock(hashtext('ruler.billing.reserve'));   -- serialises reservations (no slipping under a cap)
  select * into lim from billing.limits where id = 1;
  if not found then
    raise exception using errcode = 'P0001', message = 'LIMITS_MISSING';
  end if;
  if lim.kill_switch then                                             -- first: not even a repeated request id passes
    return jsonb_build_object('refused', 'KILL');
  end if;
  select d.used, d.resets_at into used, user_reset from billing.user_day(p_user, p_user_tz, t) d;

  select l.id into existing from billing.ledger l where l.user_id = p_user and l.request_id = p_request;
  if found then                                                       -- double tap / retry: same reservation
    return jsonb_build_object('ledger_id', existing, 'repeated', true, 'user_resets_at', user_reset,
                              'maps_left_today', greatest(0, lim.per_user_daily_maps - used));
  end if;

  if p_kind = 'map' and used >= lim.per_user_daily_maps then
    return jsonb_build_object('refused', 'USER_DAILY', 'resets_at', user_reset, 'limit', lim.per_user_daily_maps);
  end if;
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into spent_day from billing.ledger l
   where (l.created_at at time zone lim.app_tz)::date = (t at time zone lim.app_tz)::date;
  if spent_day + p_est > lim.daily_usd then
    return jsonb_build_object('refused', 'APP_DAILY',
      'resets_at', (date_trunc('day', t at time zone lim.app_tz) + interval '1 day') at time zone lim.app_tz);
  end if;
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into spent_month from billing.ledger l
   where date_trunc('month', l.created_at at time zone lim.app_tz) = date_trunc('month', t at time zone lim.app_tz);
  if spent_month + p_est > lim.monthly_usd then
    return jsonb_build_object('refused', 'APP_MONTHLY',
      'resets_at', (date_trunc('month', t at time zone lim.app_tz) + interval '1 month') at time zone lim.app_tz);
  end if;

  insert into billing.ledger (user_id, job_id, request_id, user_tz, service, kind, est_usd, created_at)
  values (p_user, p_job, p_request, p_user_tz, p_service, p_kind, p_est, t) returning id into new_id;
  if p_kind = 'map' then                                             -- the new map counts until the user's midnight
    used := used + 1;
    user_reset := greatest(user_reset,
                           (date_trunc('day', t at time zone p_user_tz) + interval '1 day') at time zone p_user_tz);
  end if;
  return jsonb_build_object('ledger_id', new_id, 'repeated', false, 'user_resets_at', user_reset,
                            'maps_left_today', greatest(0, lim.per_user_daily_maps - used));
end $$;

-- ---------------------------------------------------------------- settle (+ alerts)
create or replace function public.engine_settle(p_ledger uuid, p_actual numeric, p_ok boolean)
returns void language plpgsql security definer set search_path = '' as $$
declare
  lim     billing.limits%rowtype;
  r       billing.ledger%rowtype;
  t       timestamptz := now();
  mon     text;
  m_before  numeric;
  m_after   numeric;
  step    int;
begin
  perform pg_advisory_xact_lock(hashtext('ruler.billing.reserve'));
  select * into lim from billing.limits where id = 1;
  if not found then              -- still record the real cost (never lose a charge); Israel month for the alerts
    lim.app_tz := 'Asia/Jerusalem';
  end if;
  select * into r from billing.ledger where id = p_ledger for update;
  if not found or r.status <> 'reserved' then
    return;
  end if;
  mon := to_char(t at time zone lim.app_tz, 'YYYY-MM');
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into m_before from billing.ledger l
   where l.id <> p_ledger
     and date_trunc('month', l.created_at at time zone lim.app_tz) = date_trunc('month', t at time zone lim.app_tz);
  update billing.ledger set actual_usd = p_actual, status = case when p_ok then 'settled' else 'failed' end, settled_at = t
   where id = p_ledger;
  m_after := m_before + billing.cost(case when p_ok then 'settled' else 'failed' end, r.est_usd, p_actual);
  for step in (floor(m_before / 100)::int + 1) .. floor(m_after / 100)::int loop
    insert into billing.alerts (month, level, step_usd, amount_usd) values (mon, 'usage_100', step * 100, m_after)
    on conflict do nothing;
  end loop;
  if lim.monthly_usd is not null and m_after >= lim.monthly_usd then
    insert into billing.alerts (month, level, step_usd, amount_usd) values (mon, 'monthly_cap', lim.monthly_usd, m_after)
    on conflict do nothing;
  end if;
end $$;

-- ---------------------------------------------------------------- status for the banner (architecture §4)
create or replace function public.engine_spend_status(p_user uuid, p_user_tz text)
returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare
  lim          billing.limits%rowtype;
  t            timestamptz := now();
  spent_day    numeric;
  spent_month  numeric;
  used         int;
  user_reset   timestamptz;
  res          jsonb;
begin
  select * into lim from billing.limits where id = 1;
  if not found then                                                   -- the banner fails closed too (finding 6)
    raise exception using errcode = 'P0001', message = 'LIMITS_MISSING';
  end if;
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into spent_day from billing.ledger l
   where (l.created_at at time zone lim.app_tz)::date = (t at time zone lim.app_tz)::date;
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into spent_month from billing.ledger l
   where date_trunc('month', l.created_at at time zone lim.app_tz) = date_trunc('month', t at time zone lim.app_tz);
  if lim.kill_switch then
    res := jsonb_build_object('paused', 'KILL', 'paused_until', null);
  elsif spent_day >= lim.daily_usd then
    res := jsonb_build_object('paused', 'APP_DAILY', 'paused_until',
      (date_trunc('day', t at time zone lim.app_tz) + interval '1 day') at time zone lim.app_tz);
  elsif spent_month >= lim.monthly_usd then
    res := jsonb_build_object('paused', 'APP_MONTHLY', 'paused_until',
      (date_trunc('month', t at time zone lim.app_tz) + interval '1 month') at time zone lim.app_tz);
  else
    res := jsonb_build_object('paused', null, 'paused_until', null);
  end if;
  if p_user is not null then
    select d.used, d.resets_at into used, user_reset from billing.user_day(p_user, p_user_tz, t) d;
    res := res || jsonb_build_object('maps_left_today', greatest(0, lim.per_user_daily_maps - used),
      'maps_per_day', lim.per_user_daily_maps, 'maps_reset_at', user_reset);
  end if;
  return res;
end $$;

-- ---------------------------------------------------------------- nightly: stale reservations stay counted (fail closed)
create or replace function public.engine_expire_stale(p_max_age interval default interval '1 hour')
returns int language plpgsql security definer set search_path = '' as $$
declare
  n int;
begin
  update billing.ledger set status = 'failed', actual_usd = est_usd, settled_at = now()
   where status = 'reserved' and created_at < now() - p_max_age;
  get diagnostics n = row_count;
  return n;
end $$;
-- Schedule (owner, once pg_cron is enabled):  select cron.schedule('ruler-expire-stale', '15 3 * * *', 'select public.engine_expire_stale()');

revoke all on function public.engine_reserve(uuid, uuid, uuid, text, text, numeric, text) from public, anon, authenticated;
revoke all on function public.engine_settle(uuid, numeric, boolean) from public, anon, authenticated;
revoke all on function public.engine_spend_status(uuid, text) from public, anon, authenticated;
revoke all on function public.engine_expire_stale(interval) from public, anon, authenticated;
revoke all on function billing.cost(text, numeric, numeric) from public, anon, authenticated;
revoke all on function billing.user_day(uuid, text, timestamptz) from public, anon, authenticated;
