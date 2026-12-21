-- D-151 (owner 12-17): a job already started may finish past the user's daily map limit; a new job waits for the
-- next day. The engine decides "started" (server/cloud/api.py started_job) and then calls engine_reserve with
-- p_grace = true, which skips ONLY the per-user daily count: the kill switch and the app's day / month caps still
-- apply, and the grace map is recorded and counted like any other. Without p_grace the function is unchanged.
-- Applying this to production needs the owner's tap (rule C3); until then the engine's grace call fails closed.
drop function if exists public.engine_reserve(uuid, uuid, uuid, text, text, numeric, text);

create function public.engine_reserve(p_user uuid, p_job uuid, p_request uuid, p_service text, p_kind text,
                                      p_est numeric, p_user_tz text, p_grace boolean default false)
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

  -- D-151: p_grace (the engine decided the job is already started) skips only this per-user daily count
  if p_kind = 'map' and not coalesce(p_grace, false) and used >= lim.per_user_daily_maps then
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

revoke all on function public.engine_reserve(uuid, uuid, uuid, text, text, numeric, text, boolean) from public, anon, authenticated;
