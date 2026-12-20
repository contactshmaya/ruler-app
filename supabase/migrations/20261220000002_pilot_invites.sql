-- T-030 blocker 3 (security review 2026-12-20 B1): the pilot is invite only. The engine refuses every login token whose
-- user's email is not on the invite list (reason NOT_INVITED, HTTP 403), even if Supabase Auth ever lets a new user
-- sign up. T-030 blocker 4 (privacy review B1 / security F4): account delete also removes that user's invite row, so the
-- email address is not kept after "delete my account".
-- Schema `access` is not exposed to the browser API (like `billing`): RLS on, NO policies, browser roles get nothing.
-- The engine calls only the three public.engine_* functions below (security definer), with its secret key; it never sees
-- or logs an email address (it sends a user id, gets an answer word back).
-- The owner adds a carpenter by SQL in the dashboard (email in lower case):
--   insert into access.invites (email) values ('carpenter@example.com') on conflict do nothing;
-- and removes one with:  delete from access.invites where email = 'carpenter@example.com';
-- D-196 (until the blur, D-184, exists): only accounts with raw_upload_allowed = true may upload customer photos; the
-- engine refuses every other upload with UPLOAD_NOT_ALLOWED (403). Only the owner's own account gets it, by SQL:
--   update access.invites set raw_upload_allowed = true where email = '<owner email>';
-- Additive only, safe to run twice. Applying to production needs the owner's tap (rule C3).

create schema if not exists access;
revoke all on schema access from public, anon, authenticated;

create table if not exists access.invites (
  email       text primary key check (email = lower(btrim(email)) and length(email) between 3 and 320
                                      and position('@' in email) > 1),
  raw_upload_allowed  boolean not null default false,       -- D-196: may upload raw customer photos (owner only)
  created_at  timestamptz not null default now()
);
alter table access.invites enable row level security;
revoke all on all tables in schema access from public, anon, authenticated;

-- 'ok' = the login's user exists and its email is invited · 'not_invited' = it exists, no invite ·
-- 'no_user' = no such auth user (deleted account: its old token is still signed, but the account is gone)
create or replace function public.engine_access(p_user uuid)
returns text language sql stable security definer set search_path = '' as $$
  select case
           when u.id is null then 'no_user'
           when exists (select 1 from access.invites i where i.email = lower(btrim(u.email))) then 'ok'
           else 'not_invited'
         end
    from (select 1) one
    left join auth.users u on u.id = p_user
$$;

-- account delete: removes the user's invite row (the email) before the engine deletes the auth user. Returns how many
-- rows it deleted (0 when there was none or the user is already gone: safe to call again).
create or replace function public.engine_forget_invite(p_user uuid)
returns int language plpgsql security definer set search_path = '' as $$
declare
  n int;
begin
  delete from access.invites i using auth.users u where u.id = p_user and i.email = lower(btrim(u.email));
  get diagnostics n = row_count;
  return n;
end $$;

-- D-196: true only when the user exists, is invited and its invite row has raw_upload_allowed
create or replace function public.engine_may_upload_raw(p_user uuid)
returns boolean language sql stable security definer set search_path = '' as $$
  select exists (select 1 from auth.users u join access.invites i on i.email = lower(btrim(u.email))
                  where u.id = p_user and i.raw_upload_allowed)
$$;

revoke all on function public.engine_access(uuid) from public, anon, authenticated;
revoke all on function public.engine_may_upload_raw(uuid) from public, anon, authenticated;
revoke all on function public.engine_forget_invite(uuid) from public, anon, authenticated;
-- The engine's EXECUTE comes from the project's default privileges, as for every earlier engine_* function. T-027 step 3
-- QA found production without the default grants: the planned explicit-grants migration must cover these three too.
