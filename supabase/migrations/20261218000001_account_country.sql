-- T-018 (D-157: US first, Israel second): each account has a country. It sets the app's date format, the currency of
-- NEW quotes and the PDF paper size (schema/locales.json); the app language stays separate (profiles.lang).
-- NOT APPLIED. Dev first after QA; production needs the owner's tap (rule C3). Not destructive: one nullable column,
-- one check, one policy and one column grant. Null = not chosen yet: the app asks on the next sign-in.
--
-- RLS: no new table. profiles already has RLS on and profiles_read_own (select own row only). New here: the owner of
-- a profile may UPDATE its own row, and only the `country` column (column grant). No insert, no delete, no other
-- column (tz, lang, jobs_created stay engine-only), never another user's row. The engine (secret key) is unchanged.
-- Checked by server/scripts/rls_check.py (own country set, other's refused, other columns refused) against the dev
-- project, and its text by server/tests/test_rls_check.py.
--
-- To add a country later: add it to schema/locales.json and widen the check in a new migration:
--   alter table public.profiles drop constraint profiles_country_known;
--   alter table public.profiles add constraint profiles_country_known check (country in ('US', 'IL', 'XX'));

-- Safe to run twice (T-019, Vera): every step checks first or is idempotent.

-- ---------------------------------------------------------------- column
alter table public.profiles add column if not exists country text;
do $$
begin
  if not exists (select 1 from pg_constraint
                 where conname = 'profiles_country_known' and conrelid = 'public.profiles'::regclass) then
    alter table public.profiles add constraint profiles_country_known check (country in ('US', 'IL'));
  end if;
end $$;

-- ---------------------------------------------------------------- row-level security: the owner sets its own country
do $$
begin
  if not exists (select 1 from pg_policies
                 where schemaname = 'public' and tablename = 'profiles' and policyname = 'profiles_update_own_country') then
    create policy profiles_update_own_country on public.profiles for update to authenticated
      using (user_id = (select auth.uid()))
      with check (user_id = (select auth.uid()));
  end if;
end $$;

-- only this column: the table-wide revoke of 20261214000001 stays for every other column (a grant is idempotent)
grant update (country) on public.profiles to authenticated;
