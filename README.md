# owner-photos (orphan branch): owner test photos for CI

**Never merge into main. Never push to autorep.** This branch is made and pushed only from the separate clone
`C:/DIR/AIDIR/ruler-app-photos`; it is never fetched or checked out in ruler-app or its worktrees.

- **What:** set 1, the owner's own kitchen (9 photos, 2016 x 1512, plus their maps), for engine checks in CI.
- **Record:** D-307, owner 2026-12-27: "My own kitchen photoes can also go to github". Card T-146.
- **Source:** copies of `ruler-app/data/own-kitchen/images/` (same bytes as the owner's `owner-kitchen/` folder);
  maps copied from `ruler-app/data/own-kitchen/{verified_d290,edits/<k>/hand.json}` and
  `Ruler/output/T7_own_kitchen_agent/<k>.json`. Originals untouched.
- **Covers:** solid opaque grey (#808080) boxes written into the pixels of each copy (not overlays), then re-encoded
  as plain JPEG (quality 92): no EXIF, GPS, XMP, ICC or comments. Boxes are [x0, y0, x1, y1] in photo pixels.
  Framed family photos and fridge photos are covered; three oven / microwave glass reflections are covered (075332 on the CTO's look).
  Nobody else's photos are here.

| photo | covers | SHA-256 copy | SHA-256 original |
|---|---|---|---|
| own_075318.jpg | fridge photos [30, 0, 242, 178]; framed family photo [1428, 105, 1650, 292] | AF11F4DAE5861843670998ED03503D8847B7F74D94E03F2B39EAA3397FB59062 | 4CCBC0A389C62B4F5FC215238E2375A5784639F21CEAAF3EE0CD396D7A5F923F |
| own_075332.jpg | oven glass (reflection with a figure-like shape, CTO 12-28) [1063, 685, 1319, 924] | 514BA8EE819C46EA6DED99CD8239B7250852FFFA81CC666CB11E714DE4910AF0 | A71FF9DFBA68A58B222F07CA4E49DEDCD235D2C3A4406937AADBA4FEE7831764 |
| own_075348.jpg | fridge photos [490, 0, 990, 300]; microwave glass (precaution: faint reflection, maybe the photographer) [1020, 440, 1272, 612] | 75BE140E63301D430F5B98D9C5D8494F2787A0EF6A68FAC47E3F4DA03B69B213 | 3F12DD1EB2712BE625D5D68E6504413D7F8E8F14509508C85BEDEE46335A6C9F |
| own_075356.jpg | fridge photos [470, 262, 935, 558] | B737FBEE630DAE00831B251CECBF3BF5A1BB73DD7221BB0ACD4A801126D052C5 | DBD046F89AB93DC42C8399F764024F8408334F878F18EB1025A40CB844E4AE8A |
| own_075418.jpg | none | A2F6F74C2E1280DBC97C58A02FE7FDF35FBE5F31A50DCD0BBBA8FE6882994CA1 | 8A6EAE8E3762D5B37C760887016D4B365DB3A5701D7575FA7BD5633C27E7D6F1 |
| own_075426.jpg | none | C69316B66BAAEEC608D752D26965B474D33135F42A78984B0E24EDC21D6C9C56 | 5DAA47E9EC2EBEB5A429E0A78FDA1145243F1E362743D9ECEC44C61FA78AEC98 |
| own_075445.jpg | oven glass (precaution: faint reflection, maybe the photographer) [745, 812, 1000, 985] | B7383573800EF61DD7386EBF57F1DB20B25CC95A38C2F9DA28C2F744ABA46F98 | B5A356EB749696276192B3BDA4A9AF08DA15AEE40C3FDF7E2F3409D5E22BD966 |
| own_hob_low.jpg | framed family photo [1565, 82, 1835, 302] | B35671FC2258BA1A9A464E07FE4FA282CC846F7A523A9D78BB9C866D39D3AD2B | F5F9B5877CDA4A8C170C8605917BE035833EEA5EE522D141E23E009DD0B7030B |
| own_hob_std.jpg | fridge photos [0, 330, 300, 670]; framed family photo [1510, 370, 1748, 560] | 629D7BDAF71EC792587AEA2A549A0C99AD8652E20B917DFDDDC6E4C295662BAC | 15C3BAA05F108291BE5495B39392617B4FC9EE294D158B3952B15B751E03FF6E |

Layout: `own-kitchen/images/<k>.jpg`, `own-kitchen/maps/verified_d290/<k>/{hand,hand_render}.json` (+ `not_verified.json`),
`own-kitchen/maps/edits/<k>/hand.json`, `own-kitchen/maps/agent/<k>.json`. own_075426 has no hand or agent map.
