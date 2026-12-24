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
| ac01.jpg | https://www.formex.co.il/prdPics/products/1950_779047_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac02.jpg | https://www.formex.co.il/prdPics/products/1953_799689_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac03.jpg | https://www.formex.co.il/prdPics/products/1954_123548_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac04.jpg | https://www.formex.co.il/prdPics/products/1955_290464_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac05.jpg | https://www.formex.co.il/prdPics/products/1956_104460_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac06.jpg | https://www.formex.co.il/prdPics/products/1957_112663_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac07.jpg | https://www.formex.co.il/prdPics/products/1958_190339_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac08.jpg | https://www.formex.co.il/prdPics/products/1959_167836_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac09.jpg | https://www.formex.co.il/prdPics/products/1960_698156_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac10.jpg | https://www.formex.co.il/prdPics/products/1961_431640_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac11.jpg | https://www.formex.co.il/prdPics/products/1984_187220_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |
| ac14.jpg | https://www.formex.co.il/prdPics/products/2032_152107_prc_image.jpg | thumbnail (first copy; replaced by the large image below) |

| ac01.jpg | https://www.formex.co.il/prdPics/products/big_1950_779047_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac02.jpg | https://www.formex.co.il/prdPics/products/big_1953_799689_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac03.jpg | https://www.formex.co.il/prdPics/products/big_1954_123548_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac04.jpg | https://www.formex.co.il/prdPics/products/big_1955_290464_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac05.jpg | https://www.formex.co.il/prdPics/products/big_1956_104460_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac06.jpg | https://www.formex.co.il/prdPics/products/big_1957_112663_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac07.jpg | https://www.formex.co.il/prdPics/products/big_1958_190339_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac08.jpg | https://www.formex.co.il/prdPics/products/big_1959_167836_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac09.jpg | https://www.formex.co.il/prdPics/products/big_1960_698156_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac10.jpg | https://www.formex.co.il/prdPics/products/big_1961_431640_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac11.jpg | https://www.formex.co.il/prdPics/products/big_1984_187220_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| ac14.jpg | https://www.formex.co.il/prdPics/products/big_2032_152107_prc_image.jpg | large image, downloaded 2026-12-24 by the CTO (R-76 form), magic-checked, re-encoded (no metadata); render colour = matte side (`server/scripts/swatch_colour.py`, D-236) |
| (read only) | https://www.formex.co.il/%D7%A2%D7%9E%D7%95%D7%93_%D7%9E%D7%95%D7%A6%D7%A8/1958-AC07 | product page: names the large image (`big_` + the thumbnail name); the other 11 pages were not read (held R-78), their URLs follow the same pattern and all 12 came back as JPEGs |

Notes: English colour names are our translation. Colours are taken from the matte / shadow side (highlights dropped,
D-236). The large images are the same photos at higher resolution and give the same colours (within 1 level), so the
site's own pictures set the limit: AC07 "black" reads #4C4C4A, as shown on Formex's site; **AC07 is hidden** (`"hidden": true`, CTO 2026-12-24): it renders mid grey until T-078 (dark-colour render fix) passes. The demo opens on AC09 (`lead_colour`) and shows 10 colours. **AC01 and AC11 are one identical picture on the site**
(thumbnail and large image byte-identical; the group page's own alt tags pair 1950 = AC01, 1984 = AC11), so AC11 "snow"
cannot be told apart from AC01 "antique white" here. **AC11 is hidden** (`"hidden": true` in formex.json; CTO 2026-12-24): the site uses AC01's picture for it, so the demo shows 11 colours. AC10 and AC14 are flat
fills (the same colour in every half of the image): stable. Only the CleanTech Acryl group was used; it is one flat model
here (the renderer paints colour only). No prices were read or stored.
