-- Private bucket for the blurred bench photos (T-026, D-182 + D-184). 2026-12-19. DEV project only.
-- Applied to DEV on 2026-12-19 as migration "bench_bucket". Never applied to production: it lives in supabase/dev-only/,
-- not supabase/migrations/, so "apply all migrations" never picks it up (T-027 audit fix 3).
-- Holds only blurred copies (people, photos, papers, screens, plates, other personal data blurred; no EXIF / GPS),
-- written by server/scripts/bench_upload.py with the engine's secret key after the blur review is passed.
-- No public access and no storage policy: neither the browser nor a logged-in user can list, read or write it
-- (same as `training`). Object names: yuval-bench/<photo>.jpg. No public URLs.

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types) values
  ('bench', 'bench', false, 26214400, array['image/jpeg'])
on conflict (id) do update set public = false;
