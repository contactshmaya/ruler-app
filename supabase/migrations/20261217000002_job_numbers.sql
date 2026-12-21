-- T-013f (CTO decision after owner-eye, 12-17): an unnamed job shows a short per-account job number («עבודה 12» /
-- "Job 12") instead of part of its uuid. The engine assigns it when the job is created: counting per account, unique,
-- stable, and NEVER reused, even after a job is deleted (the counter lives on the profile and only goes up).
-- NOT APPLIED. Dev first after review; production needs the owner's tap (rule C3). Not destructive: two new columns,
-- a backfill and one function.
--
-- RLS: no new table. `projects.job_number` and `profiles.jobs_created` are covered by the existing read-own policies
-- (projects_read_own, profiles_read_own) and the existing revokes (no browser writes to either table).

-- ---------------------------------------------------------------- columns
alter table public.profiles add column jobs_created int not null default 0 check (jobs_created >= 0);
alter table public.projects add column job_number int;

-- ---------------------------------------------------------------- backfill: existing jobs numbered in created order
-- (a project whose owner has no profile row yet gets one with the column defaults, so its counter can be kept)
insert into public.profiles (user_id)
  select distinct pr.user_id from public.projects pr
  where not exists (select 1 from public.profiles p where p.user_id = pr.user_id)
on conflict (user_id) do nothing;

update public.projects pr set job_number = n.num
from (select id, row_number() over (partition by user_id order by created_at, id) as num from public.projects) n
where pr.id = n.id;

update public.profiles p set jobs_created = greatest(p.jobs_created, m.top)
from (select user_id, max(job_number) as top from public.projects group by user_id) m
where p.user_id = m.user_id;

alter table public.projects alter column job_number set not null;
alter table public.projects add constraint projects_job_number_positive check (job_number >= 1);
alter table public.projects add constraint projects_user_job_number_key unique (user_id, job_number);

-- ---------------------------------------------------------------- create a job with the next number (atomic)
-- The profile row is locked by the update, so two jobs created at once get different numbers. Returns the number.
create or replace function public.engine_add_project(p_id uuid, p_user uuid, p_title text, p_consent boolean,
                                                     p_created timestamptz)
returns int language plpgsql security definer set search_path = '' as $$
declare
  n int;
begin
  update public.profiles set jobs_created = jobs_created + 1 where user_id = p_user returning jobs_created into n;
  if not found then
    insert into public.profiles (user_id, jobs_created) values (p_user, 1)
    on conflict (user_id) do update set jobs_created = public.profiles.jobs_created + 1
    returning jobs_created into n;
  end if;
  insert into public.projects (id, user_id, title, training_consent, created_at, job_number)
  values (p_id, p_user, p_title, p_consent, p_created, n);
  return n;
end $$;
revoke all on function public.engine_add_project(uuid, uuid, text, boolean, timestamptz) from public, anon, authenticated;
