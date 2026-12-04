# CHANGELOG – ruler-app

| Version | Date | Files | Changes & rationale | Checks |
|---|---|---|---|---|
| (untagged, pre-A1) | 2026-12-03 | whole repo | New clean repo. Map editor v1 for the owner's review of the 12 bench maps (D-52 tentative): load hand / agent / best map over the photo, zoom / pan, drag a line → photo snap (engine `line_fit` T7 copy), shared lines and whole rows move together, best maps' collinear sides joined, split / join / add / delete fronts, door / drawer / panel / glass, flat colour preview, every edit saved + logged with time and px moved. Packages D-54. | web 33 unit tests, core no-DOM compile, native tags, bundle scan; server 5 tests; privacy check. All 36 bench maps parse and snap (0.25–0.55 s for all lines of a map). |
