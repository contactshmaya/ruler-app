-- Private bucket for the renderer's assets (T-036, route A). 2026-12-22.
-- Holds Yuval's colour library (colors/: library.json, the Formex web scrape per owner D-204, ...) and the material
-- textures (materials/<code>/slab.png | board.jpg + small json), plus manifest.json (path, size, SHA-256 of each file).
-- No customer data, no photos of kitchens or people.
-- Written once by server/scripts/upload_render_assets.py and read by the engine at start-up
-- (server/cloud/render_assets.py), both with the engine's secret key.
-- Private (public = false) and NO storage policy for anon or authenticated: the browser can't list, read, write or
-- sign anything here (same as `training`). No public URLs. No table, function or grant changes
-- (server/scripts/expected_privileges.json unchanged; rls_check.py checks the bucket as private, no browser access).

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types) values
  ('render-assets', 'render-assets', false, 26214400, array['application/json', 'image/png', 'image/jpeg'])
on conflict (id) do update set public = false;
