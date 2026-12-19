# supabase/dev-only – DEV project only, never production

SQL here is for the DEV Supabase project (`dqhsshhhtbmypxzusvuy`) only. It is **not** in `supabase/migrations/`, so
"apply all migrations" to production (T-027 step 3) never picks it up. Never apply a file from this folder to the
production project (`tndwcjvgmrhxysfatpii`).

| File | What | DEV status |
|---|---|---|
| `20261219000002_bench_bucket.sql` | private bucket `bench` for Yuval's blurred bench photos (T-026, D-182, D-184); written only by `server/scripts/bench_upload.py` | already applied to DEV on 2026-12-19 as `bench_bucket`; never applied to production |

`server/scripts/rls_check.py` checks `bench` as a private bucket (no browser access) where it exists and skips it with
a note where it doesn't (T-027 audit fix 3).
