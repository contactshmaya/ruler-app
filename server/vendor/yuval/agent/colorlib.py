"""
Risotto colour library: real Formex (and other) shades for the renderer.

  python colorlib.py build          -> builds colors/library.json from the raw web scan
  python colorlib.py list [series]  -> prints the library
  python colorlib.py find AC18      -> prints one entry

Each entry:
  code, name_he, series, supplier, finish, gloss (0 matte .. 1 high gloss),
  texture (True = wood/stone pattern; the renderer can only paint it as a flat tone),
  web_hex      : median of the centre of the swatch picture on formex.co.il
  web_image_type: flat (a colour fill) | photo (a photo of the sample) | clipped (burnt to white)
  measured_hex : from a photo of the physical sample next to a white reference
                 (calibrate_sample.py). Empty until measured.
  render_hex   : what the renderer uses = measured_hex if present, else web_hex
  confidence   : "משוער – מתמונת האתר" for every shade (decision 7.11.2026: work with the
                 Formex website colours, no sample photos at this stage);
                 "measured" only for a shade measured later with calibrate_sample.py
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
import _assets  # noqa: E402  RULER-APP: assets outside git (RENDER_ASSETS_DIR)
LIB = os.path.join(_assets.root(), "colors", "library.json")

SERIES = {
    "Acryl":      dict(family="CleanTech Acryl",    finish="מט קטיפתי, אקריל 0.5 מ״מ על MDF", gloss=0.10, texture=False),
    "Xtex":       dict(family="CleanTech Xtex",     finish="סופר מט, 6 שכבות צבע UV",          gloss=0.05, texture=False),
    "Glax":       dict(family="CleanTech Glax",     finish="מט, אפקט זכוכית חלבית, קנט 45°",   gloss=0.08, texture=False),
    "Metallic":   dict(family="CleanTech Metallic", finish="אקריל מטאלי מוברש, מט",            gloss=0.20, texture=True),
    "Polymer":    dict(family="CleanTech Polymer",  finish="פולימר N.E.P, 100% מט, עוטף קנט",  gloss=0.05, texture=False),
    "Prizma":     dict(family="Prizma",             finish="מבריק (יהלום)",                     gloss=0.90, texture=False),
    "NanoCarbon": dict(family="Nano Carbon",        finish="מט (חלק דמויי עץ/מתכת)",            gloss=0.08, texture=False),
    "MitoPET":    dict(family="Mito PET",           finish="PET מט / מבריק",                    gloss=0.10, texture=False),
    "Synchro":    dict(family="Synchro",            finish="לוח מסונכרן, דמוי עץ/אבן",          gloss=0.10, texture=True),
    "Veneer":     dict(family="פורניר",             finish="פורניר אלון טבעי",                  gloss=0.10, texture=True),
}
WOOD_WORDS = ("אלון", "אגוז", "שיטת", "דובדבן", "חרוב", "מוברש", "נירוסטה", "מרס", "טרוונטין")
GLOSS_WORDS = ("מבריק",)

ESTIMATED = "משוער – מתמונת האתר"

# Shades that are not in the CleanTech product pages, taken from other pages of formex.co.il
WEB_EXTRA = {
    # Formex ABET catalogue tile (flat colour). For information only: at kitchen-B the installed
    # 842T measured #8D9770 (sample photo #93956F) - much darker than the website tile.
    "ABET-842T": dict(name_he="ורדה סאב (ירוק מרווה)", series="ABET", supplier="ABET LAMINATI",
                      family="פורמייקה ABET", finish="למינציה מט (SEI)", gloss=0.10, texture=False,
                      web_hex="#BBCA91", web_image_type="flat", web_texture_sd=0,
                      web_image="https://www.formex.co.il/prdPics/catalog/image_2055_347315_mat_image.jpg",
                      note="מתמונת קטלוג ABET באתר פורמקס. לידיעה בלבד: במטבח-B נמדד בפועל #8D9770 (כהה בהרבה)"),
}
# Hand notes on web swatches that are known to be off
NOTES = {
    "AC18": "באתר נקרא גרייז׳; על דוגמת הלוח הפיזית כתוב 'שמנת'. גוון מתמונת האתר.",
    "AC01": "תמונת האתר שרופה ללבן; הגוון האמיתי חם יותר – לצלם דוגמה",
    "AC11": "תמונת האתר שרופה ללבן – לצלם דוגמה",
    "AC04": "תמונת האתר כהה מדי ל'אפור בהיר' – לצלם דוגמה",
    "SM61": "תמונת האתר לבן טהור (שרוף) – לצלם דוגמה",
    "P617": "תמונת האתר לבן טהור (שרוף) – לצלם דוגמה",
    "8685G": "תמונת האתר לבן טהור (שרוף) – לצלם דוגמה",
}


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(int(round(c)) for c in rgb)


RAW = os.path.join(_assets.root(), "colors", "formex_web_raw.json")


def build():
    # RULER-APP (T-036): the Formex web scrape is an optional source. Without it there is nothing to build the
    # library from: an existing library.json is kept as it is (not emptied), else only WEB_EXTRA is written.
    if not os.path.exists(RAW):
        if os.path.exists(LIB):
            return load_lib()
        raw = []
    else:
        raw = json.load(open(RAW, encoding="utf-8"))
    old = {}
    if os.path.exists(LIB):                         # keep measurements made earlier
        for e in json.load(open(LIB, encoding="utf-8"))["shades"]:
            old[e["code"]] = e
    shades = []
    for series, code, name, rgb, sd, img in raw:
        meta = SERIES[series]
        tex = meta["texture"] or any(w in name for w in WOOD_WORDS) or sd > 8
        gloss = 0.9 if any(w in name for w in GLOSS_WORDS) or code == "8685G" else meta["gloss"]
        clipped = min(rgb) >= 248
        e = dict(code=code, name_he=name, series=series, supplier="Formex", family=meta["family"],
                 finish=meta["finish"] + (" (מבריק)" if gloss > 0.5 and "מבריק" not in meta["finish"] else ""),
                 gloss=gloss, texture=bool(tex), web_hex=_hex(rgb), web_texture_sd=sd,
                 web_image_type="clipped" if clipped else ("flat" if sd == 0 else "photo"),
                 web_image="https://www.formex.co.il/prdPics/products/" + img,
                 measured_hex="", note=NOTES.get(code, ""))
        if code in old and old[code].get("measured_hex"):
            e["measured_hex"] = old[code]["measured_hex"]
            e["note"] = old[code].get("note", e["note"])
        e["confidence"] = "measured" if e["measured_hex"] else ESTIMATED
        e["render_hex"] = e["measured_hex"] or e["web_hex"]
        shades.append(e)
    for code, m in WEB_EXTRA.items():
        e = dict(code=code, measured_hex="", **m)
        e["confidence"] = ESTIMATED
        e["render_hex"] = e["web_hex"]
        shades.append(e)
    lib = dict(version="2026-11-07 (סגירה 12:45)", source="formex.co.il (סריקה 7.11.2026)",
               status="כל הגוונים: " + ESTIMATED + ". החלטת יובל 7.11.2026: ממשיכים עם גווני האתר, בלי צילום דוגמאות בשלב זה.",
               warning="פורמקס עצמה כותבת באתר: הגוונים להמחשה בלבד, יש לבחור ממניפה. לפני התחייבות מול לקוח – להשוות לדוגמה פיזית.",
               shades=shades)
    os.makedirs(os.path.dirname(LIB), exist_ok=True)
    json.dump(lib, open(LIB, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return lib


def load_lib():
    return json.load(open(LIB, encoding="utf-8"))


# מנוע 7 (20.11, "עץ במנוע"): אלון בהיר ואגוז = גוונים רגילים לכל מקום שמחפש גוון בספרייה (render_hex = הגוון
# הממוצע של הלוח; המרקם – render.WOODS / materials\<code>\board.jpg).  מחוץ ל־library.json, כדי שבנייה מחדש לא תמחק.
WOOD_SHADES = {
    "OAK": {"code": "OAK", "name_he": "אלון דבש", "series": "ABET wood", "supplier": "Formex", "family": "ABET wood",
            "finish": "פורמייקה איטלקית, עץ", "gloss": 0.05, "texture": True, "render_hex": "#BC9466",
            "confidence": "procedural", "note": "אין קוד ABET מאומת – לאישור יובל (materials\\OAK\\meta.json)"},
    "WAL": {"code": "WAL", "name_he": "אגוז", "series": "ABET wood", "supplier": "Formex", "family": "ABET wood",
            "finish": "פורמייקה איטלקית, עץ (ABET 616W)", "gloss": 0.05, "texture": True, "render_hex": "#8A6C59",
            "confidence": "measured", "note": "צילום דוגמת Formex 616W ABET של יובל"},
    # מנוע 25 (22.11): אלון בהיר OAK_LIGHT בדף (render.WOODS, מנוע 21) – בלי זה build_manifest נעצר ("לא נמצא בספרייה")
    "OAK_LIGHT": {"code": "OAK_LIGHT", "name_he": "אלון בהיר", "series": "ABET wood", "supplier": "Formex",
                  "family": "ABET wood", "finish": "פורמייקה איטלקית, עץ", "gloss": 0.05, "texture": True,
                  "render_hex": "#CFBBA4", "confidence": "procedural", "note": "לוח procedural (materials\\OAK_LIGHT)"},
}


def find(code):
    c = code.strip().upper().replace(" ", "")
    for e in load_lib()["shades"]:
        if e["code"].upper().replace(" ", "") == c:
            return e
    return WOOD_SHADES.get(c)


def resolve(paint):
    """'#RRGGBB' -> itself;  shade code (AC18, NA41, ABET-842T...) -> its render_hex."""
    if paint.startswith("#"):
        return paint, None
    e = find(paint)
    if not e:
        raise SystemExit(f"גוון {paint} לא נמצא בספרייה")
    return e["render_hex"], e


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "build":
        lib = build(); print(len(lib["shades"]), "shades ->", LIB)
    elif cmd == "find":
        print(json.dumps(find(sys.argv[2]), ensure_ascii=False, indent=1))
    else:
        flt = sys.argv[2] if len(sys.argv) > 2 else None
        for e in load_lib()["shades"]:
            if not flt or e["series"] == flt:
                print(f'{e["code"]:10} {e["render_hex"]}  {e["confidence"]:11} {e["series"]:10} {e["name_he"]}')
