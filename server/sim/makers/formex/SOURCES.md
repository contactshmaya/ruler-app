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
| ac01.jpg | https://www.formex.co.il/prdPics/products/1950_779047_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac02.jpg | https://www.formex.co.il/prdPics/products/1953_799689_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac03.jpg | https://www.formex.co.il/prdPics/products/1954_123548_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac04.jpg | https://www.formex.co.il/prdPics/products/1955_290464_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac05.jpg | https://www.formex.co.il/prdPics/products/1956_104460_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac06.jpg | https://www.formex.co.il/prdPics/products/1957_112663_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac07.jpg | https://www.formex.co.il/prdPics/products/1958_190339_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac08.jpg | https://www.formex.co.il/prdPics/products/1959_167836_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac09.jpg | https://www.formex.co.il/prdPics/products/1960_698156_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac10.jpg | https://www.formex.co.il/prdPics/products/1961_431640_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac11.jpg | https://www.formex.co.il/prdPics/products/1984_187220_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac14.jpg | https://www.formex.co.il/prdPics/products/2032_152107_prc_image.jpg | thumbnail re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |

Notes: English colour names are our translation. The thumbnails are photos of gloss panels; colours are taken from the
matte / shadow side (highlights dropped, D-236), yet a small washed-out thumbnail still reads lighter than the panel:
AC07 "black" reads #4C4C4A (the darkest pixel in its thumbnail is about #41); AC01 and AC11 both read #F6F6F7. Only the CleanTech Acryl
group was used; it is one flat model here (the renderer paints colour only). No prices were read or stored.
