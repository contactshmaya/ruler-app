# Formex demo assets – sources (T-073, owner approval `formex-demo-assets`, 2026-12-24)

Demo only. Served by the engine only behind the simulator's access code (`/api/v1/sim/formex/assets/…`), never in the
web bundle. The image files in this folder are git-ignored; only this file is committed. The config is
`server/sim/makers/formex.json`.

Fetched 2026-12-24 with plain GET from public pages (no login, forms, cookies or scripts). Every file was checked by
magic bytes; non-images were dropped (`/images/apple-touch-icon.png` answered an HTML 404 page, not used).

| Local file | Source URL | What was done |
|---|---|---|
| (read only) | https://www.formex.co.il/ | links to the product groups |
| (read only) | https://www.formex.co.il/%D7%9E%D7%95%D7%A6%D7%A8%D7%99%D7%9D/grp_1948-CleanTech,_Acryl | codes AC01–AC14 + Hebrew names (image alt / labels) |
| logo.png | https://www.formex.co.il/images/logo.svg | SVG rebuilt from an allowlist (shapes, fills, one clip path; no script, foreignObject, external refs, DOCTYPE), rasterised offline in Chromium as an `<img>` with JS off and all network blocked; the SVG is not kept or served |
| ac01.jpg | https://www.formex.co.il/prdPics/products/1950_779047_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac02.jpg | https://www.formex.co.il/prdPics/products/1953_799689_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac03.jpg | https://www.formex.co.il/prdPics/products/1954_123548_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac04.jpg | https://www.formex.co.il/prdPics/products/1955_290464_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac05.jpg | https://www.formex.co.il/prdPics/products/1956_104460_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac06.jpg | https://www.formex.co.il/prdPics/products/1957_112663_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac07.jpg | https://www.formex.co.il/prdPics/products/1958_190339_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac08.jpg | https://www.formex.co.il/prdPics/products/1959_167836_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac09.jpg | https://www.formex.co.il/prdPics/products/1960_698156_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac10.jpg | https://www.formex.co.il/prdPics/products/1961_431640_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac11.jpg | https://www.formex.co.il/prdPics/products/1984_187220_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |
| ac14.jpg | https://www.formex.co.il/prdPics/products/2032_152107_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = median of its centre |

Notes: English colour names are our translation. The thumbnails are photos of gloss panels, so the derived colours are
lighter / greyer than the panels (AC07 "black" reads #515250; AC01 and AC11 both read #FAFAFA). Only the CleanTech Acryl
group was used; it is one flat model here (the renderer paints colour only). No prices were read or stored.
