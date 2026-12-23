-- T-056: the carpenter's price-screen code (D-131), one per account, kept on the server so another device, another
-- browser, the home-screen app or a cleared device storage does not ask for a new code.
--
-- Never the code itself: `algo` pbkdf2-sha256 (random salt, iterations, hash) or device-sha256 (a code that was set on a
-- device before T-056 and moved here once as its salted hash; the engine turns it into pbkdf2 at the first right
-- check). `fails` / `blocked_until`: the wrong tries in a row and the wait before the next one (engine
-- cloud/quote_pin.py: 5 free, then 30 s doubling up to 15 min).
--
-- Access: engine only. RLS on with NO policy, and no grant to anon or authenticated: the browser can't read, write or
-- even see whether a row exists (the engine answers set / not set through GET /api/v1/me/quote-pin after the login
-- check). service_role (the engine, secret key): select / insert / update / delete.
-- Grants are explicit (rule of 20261220000003_explicit_grants.sql): ALL revoked first, so DEV and production end the
-- same; server/scripts/expected_privileges.json lists the result.
-- The row goes with the profile (on delete cascade), so account delete removes it.
-- Additive: a new table, nothing existing changes. Production needs the owner's tap (C3); the coder applies DEV only.

create table public.quote_pins (
  user_id        uuid primary key references public.profiles (user_id) on delete cascade,
  algo           text not null check (algo in ('pbkdf2-sha256', 'device-sha256')),
  salt           text not null check (char_length(salt) between 8 and 64),
  hash           text not null check (hash ~ '^[0-9a-f]{64}$'),
  iterations     integer not null default 0 check (iterations >= 0),
  fails          integer not null default 0 check (fails >= 0),
  blocked_until  timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);

alter table public.quote_pins enable row level security;
-- no policy on purpose: with RLS on and no policy, a browser role sees no row even if a grant is added by mistake

revoke all on public.quote_pins from anon, authenticated, service_role;
grant select, insert, update, delete on public.quote_pins to service_role;
