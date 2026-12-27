# Formex demo assets – sources (T-073, owner approval `formex-demo-assets`, 2026-12-24)

Demo only. Served by the engine only behind the simulator's access code (`/api/v1/sim/formex/assets/…`), never in the
web bundle. The image files in this folder are git-ignored, except the logo and the 10 shown colours committed under
D-240 (list and hashes at the end); the hidden colours stay on this PC only. The config is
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
cannot be told apart from AC01 "antique white" here. **AC11 is hidden** (`"hidden": true` in formex.json; CTO 2026-12-24): the site uses AC01's picture for it, so the demo shows 10 colours (12 in the file, AC07 and AC11 hidden; corrected under T-141, it said 11). AC10 and AC14 are flat
fills (the same colour in every half of the image): stable. Only the CleanTech Acryl group was used; it is one flat model
here (the renderer paints colour only). No prices were read or stored.

## T-141 (D-301): three more colours, no new pictures

AC15 Bistro #A19E95, AC16 Rosemary #414D43, AC17 Coffee #BEA795 and AC18 Greige #F3E9D4 are shown. AC16 (dark) was
added hidden and shown only after its renders on the two example kitchens passed the shown colours' checks (bleed
0.00 %, colour error dE76 3.9 / 4.8 against 5.1-11.4 for the shown colours, light ratio 0.781 / 0.742 like every
colour: no dark lift, T-078). Their codes, Hebrew names and hex values come from the shade library we already hold (Yuval's colour library,
`colors/library.json` in the render assets, flat fills); English names are our translation. **Nothing was fetched from
formex.co.il and no picture was added**: these colours have no `image`, so the app fills their chip with the hex
(CSS). The committed set below is unchanged (logo + 10 pictures). Before T-141 the demo showed 10 colours; after it, 14.

## D-240: committed for the live demo (owner approval D-240, 2026-12-24; T-080)

Scope: the live demo only. Demo-only maker, served only by `/api/v1/sim/formex/assets/{name}` behind the demo access
code (404 SIM_OFF with no code set, 403 SIM_CODE with a wrong one), every answer `noindex`; never under `web/public/`
and never in the web bundle. Exactly the logo and the 10 shown colours are committed (`.gitignore` names each file);
the hidden colours AC07 and AC11 have no committed image. Sources: the URLs logged above (unchanged files: byte copies
of the checked set, magic bytes + Pillow decode, no metadata). No gallery, no kitchen photos.

| Committed file | SHA-256 |
|---|---|
| logo.png | 4ef581d5091bf1b2947e799867ab7dc395bc646b5e3bd9833298edab9e806881 |
| ac01.jpg | c85f1eb35b43a9d5e1a0a0bd05980f7f837d0481320e08c71fd3f5e3cd23dee2 |
| ac02.jpg | f2a2b5855e855adcaa5960a88c2efe735adcb21ccdb000479efedfc11beb8d26 |
| ac03.jpg | 9de45722d4e3fe6979e54b912f6a0bc6ce155a0249b16452963a464073e38407 |
| ac04.jpg | 038cc904dfc2db3bccc4d62192efad410e88b8c379cb92bd1862d4618b51854c |
| ac05.jpg | e42b6c6d33770b6ce6153c8f179fbae75ff662e877441326a3310fd73dee5ea5 |
| ac06.jpg | 566887fab7b4bde80896aefa2e9c8a0dc1cd6ff07688f5b602cb7e8d858d17ab |
| ac08.jpg | 5f597ed08998d924e298edaa67b4d18b4c15d9a20581c71bc1385f4fe0ec8152 |
| ac09.jpg | cc809e8345cfcb76f958ed8fa947843715c06a609b3d17df1c5d7960346988c7 |
| ac10.jpg | eb889a3e088dd5d7ae65376f7cdc5937cfa69e66bcc25863c58d4cfece16959e |
| ac14.jpg | 09f9ffa598e7bf1504727a973cd789a1adfa6bf37e0359504ba6cedd3bd4cad5 |
