-- Private storage buckets (architecture §2, app-CLAUDE §3). 2026-12-14.
-- Object names are <user_id>/<project_id>/<photo_id>/... (cloud/storage.py). No public bucket, no public URLs.
-- The engine writes and reads with its secret key. The browser may only read its own photos / renders, by a signed URL
-- (≤ 10 min) or with its login token; it can never write. `training` has no browser access at all (owner's admin only).

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types) values
  ('photos',   'photos',   false, 26214400, array['image/jpeg']),
  ('renders',  'renders',  false, 26214400, array['image/jpeg']),
  ('training', 'training', false, 52428800, null)
on conflict (id) do update set public = false;

create policy storage_read_own_photos_renders on storage.objects
  for select to authenticated
  using (bucket_id in ('photos', 'renders') and (storage.foldername(name))[1] = (select auth.uid())::text);
