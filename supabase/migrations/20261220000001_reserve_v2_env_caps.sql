-- T-030 (go-live billing review 2026-12-20, B1 + B2). Additive: two NEW functions and a body change of
-- public.engine_reserve with the same signature (create or replace). No table or column is dropped.
--
-- B1 - one ledger row per paid provider call. A repeated (user, request id) returns the earlier reservation ONLY when
-- it is for the same job and still 'reserved'. Otherwise (the row is settled / failed, or the job was deleted with its
-- photo and the engine made a new job id) the answer is refused 'REQUEST_ID_REUSED' and no provider call is made.
-- Before this, delete photo + re-send the same request id reused a settled row, so engine_settle ignored the new
-- call's cost (repro: 6 provider calls, 1 ledger row). The ledger keeps unique (user_id, request_id), so a request id
-- can never be reused for a new paid call, also after a delete (the ledger row is the tombstone).
--
-- B2 - the engine's env settings (SPEND_KILL_SWITCH, CAP_USER_DAILY_MAPS, CAP_DAILY_USD, CAP_MONTHLY_USD) go with
-- every call as p_env_*; the stricter of each pair and billing.limits applies (null = billing.limits alone). The
-- engine also refuses KILL itself before calling when SPEND_KILL_SWITCH=on. To RAISE a cap, change both
-- billing.limits and the env variable; to stop all paid calls, either one is enough:
--   update billing.limits set kill_switch = true, updated_by = 'owner', updated_at = now() where id = 1;
--
-- D-196 (owner 12-20): each user gets 5 automatic maps a day (was 20, D-11); the engine's default
-- CAP_USER_DAILY_MAPS is 5 too. Last section of this file.
--
-- The engine calls engine_reserve_v2 / engine_spend_status_v2 from T-030 on; until this file is applied its paid
-- calls fail closed (ENGINE_DOWN, no provider call). Applying to production needs the owner's tap (rule C3).

-- ---------------------------------------------------------------- reserve (v2)
create or replace function public.engine_reserve_v2(p_user uuid, p_job uuid, p_request uuid, p_service text,
                                                    p_kind text, p_est numeric, p_user_tz text,
                                                    p_grace boolean default false,
                                                    p_env_kill boolean default null,
                                                    p_env_user_maps int default null,
                                                    p_env_daily_usd numeric default null,
                                                    p_env_monthly_usd numeric default null)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  lim         billing.limits%rowtype;
  t           timestamptz := now();
  user_reset  timestamptz;
  used        int;
  prev        billing.ledger%rowtype;
  max_maps    int;
  max_day     numeric;
  max_month   numeric;
  spent_day   numeric;
  spent_month numeric;
  new_id      uuid;
begin
  perform pg_advisory_xact_lock(hashtext('ruler.billing.reserve'));   -- serialises reservations (no slipping under a cap)
  select * into lim from billing.limits where id = 1;
  if not found then
    raise exception using errcode = 'P0001', message = 'LIMITS_MISSING';
  end if;
  if lim.kill_switch or coalesce(p_env_kill, false) then              -- first: not even a repeated request id passes
    return jsonb_build_object('refused', 'KILL');
  end if;
  max_maps  := least(lim.per_user_daily_maps, coalesce(p_env_user_maps, lim.per_user_daily_maps));
  max_day   := least(lim.daily_usd, coalesce(p_env_daily_usd, lim.daily_usd));
  max_month := least(lim.monthly_usd, coalesce(p_env_monthly_usd, lim.monthly_usd));
  select d.used, d.resets_at into used, user_reset from billing.user_day(p_user, p_user_tz, t) d;

  select * into prev from billing.ledger l where l.user_id = p_user and l.request_id = p_request;
  if found then
    if prev.job_id is not distinct from p_job and prev.status = 'reserved' then   -- double tap / retry of the same job
      return jsonb_build_object('ledger_id', prev.id, 'repeated', true, 'user_resets_at', user_reset,
                                'maps_left_today', greatest(0, max_maps - used));
    end if;
    return jsonb_build_object('refused', 'REQUEST_ID_REUSED');         -- B1: never a new paid call on an old row
  end if;

  -- D-151: p_grace (the engine decided the job is already started) skips only this per-user daily count
  if p_kind = 'map' and not coalesce(p_grace, false) and used >= max_maps then
    return jsonb_build_object('refused', 'USER_DAILY', 'resets_at', user_reset, 'limit', max_maps);
  end if;
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into spent_day from billing.ledger l
   where (l.created_at at time zone lim.app_tz)::date = (t at time zone lim.app_tz)::date;
  if spent_day + p_est > max_day then
    return jsonb_build_object('refused', 'APP_DAILY',
      'resets_at', (date_trunc('day', t at time zone lim.app_tz) + interval '1 day') at time zone lim.app_tz);
  end if;
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into spent_month from billing.ledger l
   where date_trunc('month', l.created_at at time zone lim.app_tz) = date_trunc('month', t at time zone lim.app_tz);
  if spent_month + p_est > max_month then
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
                            'maps_left_today', greatest(0, max_maps - used));
end $$;

-- The old entry point gets the same B1 rule (same signature as 20261217000001, so no drop is needed).
create or replace function public.engine_reserve(p_user uuid, p_job uuid, p_request uuid, p_service text, p_kind text,
                                                 p_est numeric, p_user_tz text, p_grace boolean default false)
returns jsonb language sql security definer set search_path = '' as $$
  select public.engine_reserve_v2(p_user, p_job, p_request, p_service, p_kind, p_est, p_user_tz, p_grace,
                                  null, null, null, null)
$$;

-- ---------------------------------------------------------------- status for the banner (v2)
create or replace function public.engine_spend_status_v2(p_user uuid, p_user_tz text,
                                                         p_env_kill boolean default null,
                                                         p_env_user_maps int default null,
                                                         p_env_daily_usd numeric default null,
                                                         p_env_monthly_usd numeric default null)
returns jsonb language plpgsql stable security definer set search_path = '' as $$
declare
  lim          billing.limits%rowtype;
  t            timestamptz := now();
  max_maps     int;
  max_day      numeric;
  max_month    numeric;
  spent_day    numeric;
  spent_month  numeric;
  used         int;
  user_reset   timestamptz;
  res          jsonb;
begin
  select * into lim from billing.limits where id = 1;
  if not found then                                                   -- the banner fails closed too
    raise exception using errcode = 'P0001', message = 'LIMITS_MISSING';
  end if;
  max_maps  := least(lim.per_user_daily_maps, coalesce(p_env_user_maps, lim.per_user_daily_maps));
  max_day   := least(lim.daily_usd, coalesce(p_env_daily_usd, lim.daily_usd));
  max_month := least(lim.monthly_usd, coalesce(p_env_monthly_usd, lim.monthly_usd));
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into spent_day from billing.ledger l
   where (l.created_at at time zone lim.app_tz)::date = (t at time zone lim.app_tz)::date;
  select coalesce(sum(billing.cost(l.status, l.est_usd, l.actual_usd)), 0) into spent_month from billing.ledger l
   where date_trunc('month', l.created_at at time zone lim.app_tz) = date_trunc('month', t at time zone lim.app_tz);
  if lim.kill_switch or coalesce(p_env_kill, false) then
    res := jsonb_build_object('paused', 'KILL', 'paused_until', null);
  elsif spent_day >= max_day then
    res := jsonb_build_object('paused', 'APP_DAILY', 'paused_until',
      (date_trunc('day', t at time zone lim.app_tz) + interval '1 day') at time zone lim.app_tz);
  elsif spent_month >= max_month then
    res := jsonb_build_object('paused', 'APP_MONTHLY', 'paused_until',
      (date_trunc('month', t at time zone lim.app_tz) + interval '1 month') at time zone lim.app_tz);
  else
    res := jsonb_build_object('paused', null, 'paused_until', null);
  end if;
  if p_user is not null then
    select d.used, d.resets_at into used, user_reset from billing.user_day(p_user, p_user_tz, t) d;
    res := res || jsonb_build_object('maps_left_today', greatest(0, max_maps - used),
      'maps_per_day', max_maps, 'maps_reset_at', user_reset);
  end if;
  return res;
end $$;

revoke all on function public.engine_reserve_v2(uuid, uuid, uuid, text, text, numeric, text, boolean, boolean, int,
                                                numeric, numeric) from public, anon, authenticated;
revoke all on function public.engine_reserve(uuid, uuid, uuid, text, text, numeric, text, boolean)
  from public, anon, authenticated;
revoke all on function public.engine_spend_status_v2(uuid, text, boolean, int, numeric, numeric)
  from public, anon, authenticated;

-- ---------------------------------------------------------------- D-196: 5 automatic maps per user per day
alter table billing.limits alter column per_user_daily_maps set default 5;
update billing.limits set per_user_daily_maps = 5, updated_by = 'D-196 migration', updated_at = now() where id = 1;
