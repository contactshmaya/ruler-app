-- T-035 (T-034 follow-up 6): a retried photo delete must not count the job's automatic-map tries twice.
--
-- Before: DELETE /api/v1/photos/{id} added the photo's D-151 cap tries to projects.map_tries_deleted (one PATCH) and
-- then deleted the photo row (a second call). If the second call failed (or two deletes of the same photo ran at once),
-- the delete sent again found the photo still there and added its tries a second time (the carpenter lost a try).
-- Now: one function, one transaction: delete the photo row (cascade: map versions, jobs) and, only if THIS call deleted
-- it, add p_tries to its job's counter. Both or neither; a retried / parallel delete finds no row and adds nothing.
-- p_tries is counted by the engine (cloud/api.py _cap_tries) from the photo's jobs just before the call.
-- p_check = true (QA F1) changes nothing and returns whether the row is there: the engine calls it BEFORE it deletes
-- the photo's files, so a missing function or a database outage stops the delete with nothing deleted.
--
-- NOT APPLIED. Needs 20261221000001_grace_tries_kept.sql (the column) first; stops with a clear message without it.
-- Dev first after QA; production needs the owner's tap (rule C3). Apply BEFORE the engine that calls it (without the
-- function a photo delete answers 500 and deletes nothing, row and files stay: fail closed). Additive: one new function, no table, column,
-- row or policy change. Safe to run twice.
--
-- Grants (rule of 20261220000003_explicit_grants.sql): EXECUTE for service_role only, explicit; revoked from public,
-- anon, authenticated; listed in server/scripts/expected_privileges.json in the same change.

do $$
begin
  if not exists (select 1 from information_schema.columns
                 where table_schema = 'public' and table_name = 'projects' and column_name = 'map_tries_deleted') then
    raise exception 'photo_delete_keeps_tries: projects.map_tries_deleted missing - apply 20261221000001_grace_tries_kept.sql first';
  end if;
end $$;

create or replace function public.engine_delete_photo_keep_tries(p_user uuid, p_photo uuid, p_tries int, p_check boolean)
returns boolean language plpgsql security definer set search_path = '' as $$
declare
  v_project uuid;
begin
  if p_tries is null or p_tries < 0 then
    raise exception using errcode = '22023', message = 'p_tries must be >= 0';
  end if;
  if p_check then                                   -- check only: nothing changes
    perform 1 from public.photos ph where ph.id = p_photo and ph.user_id = p_user;
    return found;
  end if;
  delete from public.photos ph where ph.id = p_photo and ph.user_id = p_user returning ph.project_id into v_project;
  if not found then
    return false;                                    -- already gone: a retried or parallel delete adds nothing
  end if;
  if p_tries > 0 then
    update public.projects pr set map_tries_deleted = pr.map_tries_deleted + p_tries
      where pr.id = v_project and pr.user_id = p_user;
  end if;
  return true;
end $$;

revoke all on function public.engine_delete_photo_keep_tries(uuid, uuid, int, boolean) from public, anon, authenticated;
grant execute on function public.engine_delete_photo_keep_tries(uuid, uuid, int, boolean) to service_role;
