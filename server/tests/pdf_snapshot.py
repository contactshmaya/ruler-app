"""T-042 P1b (Vera): a snapshot of the drawing and its PDF for a job WITHOUT a kitchen, to pin it to the code before
P1b (api-v1 0a80b1f): every text drawn (sorted), with its zone and its box (position and size, so a font-size or
placement change shows), plus the elevation JSON and the PDF's own drawing operators (font, size, place of every text; every line). `tests/fixtures/pdf_no_kitchen_0a80b1f.json` was made by this module
run against the 0a80b1f tree (see `make`); test_kitchen_numbers_t042b compares today's code with it.

Synthetic kitchen only (the fake provider's map of server/make_synthetic.py's kitchen), $0.
Regenerate (only with a reason written in the card): from a `git archive 0a80b1f server` tree,
    python -c "import sys; sys.path.insert(0, '<tree>/server'); import runpy; m = runpy.run_path('<repo>/server/tests/pdf_snapshot.py'); m['make']('<out.json>')"
"""
import base64
import copy
import json
import re
import zlib


def drawing_ops(pdf: bytes) -> dict:
    """The page's drawing, as reportlab writes it: every text block (font, size, place, glyphs) and every other
    operator line (lines, boxes, colours, widths), each sorted – the fronts are drawn in a set's order."""
    pages = []
    for body in re.findall(rb"/Filter \[ /ASCII85Decode /FlateDecode \] /Length \d+\s*>>\s*stream\r?\n(.*?)endstream", pdf, re.S):
        raw = body.strip()
        raw = raw[2:] if raw.startswith(b"<~") else raw
        raw = raw[:-2] if raw.endswith(b"~>") else raw
        ops = zlib.decompress(base64.a85decode(raw)).decode("latin-1")
        texts = re.findall(r"BT\b.*?\bET", ops, re.S)
        rest = re.sub(r"BT\b.*?\bET", "", ops, flags=re.S)
        pages.append({"text": sorted(" ".join(t.split()) for t in texts),
                      "other": sorted(ln.strip() for ln in rest.splitlines() if ln.strip())})
    return {"pages": pages}


def cases():
    """(name, map builder, lang, scale, customer_openings)."""
    from tests.test_elevation_pdf import kitchen_map, opened_map
    out = []
    for lang in ("en", "he"):
        for scale in (None, {"front_id": "F1", "width_mm": 600}):
            out.append((f"kitchen-{lang}-{'mm' if scale else 'customer'}", kitchen_map, lang, scale, False))
            out.append((f"opened-{lang}-{'mm' if scale else 'customer'}", opened_map, lang, scale, True))
    return out


def snapshot(**render_kw) -> dict:
    """`render_kw`: extra keyword arguments for render_pdf (today's code may pass numbers=None, photo_no=None)."""
    from cloud.config import DEFAULT_FONT_BOLD_PATH, DEFAULT_FONT_PATH
    from cloud.elevation import analyse_map, elevation_json
    from cloud.elevation_pdf import render_pdf
    out = {}
    for name, build, lang, scale, cust in cases():
        m, w, h = build()
        A = analyse_map(copy.deepcopy(m), w, h)
        lay = {}
        pdf, texts = render_pdf(A, m["fronts"], lang, title="Synthetic", date_text="18.12.2026",
                              font_path=DEFAULT_FONT_PATH if lang == "he" else None,
                              bold_path=DEFAULT_FONT_BOLD_PATH if lang == "he" else None, scale=scale, layout=lay,
                              customer_openings=cust, **render_kw)
        e = elevation_json(copy.deepcopy(m), w, h)
        e.pop("seconds", None)
        out[name] = {
            # sorted: the draw order of the fronts follows a set and changes between runs (also on 0a80b1f); what is
            # drawn, where and how big does not
            "texts": sorted(texts),
            "boxes": sorted([[z, [round(v, 2) for v in box], s] for z, box, s in lay["boxes"]], key=json.dumps),
            "zones": {k: [round(v, 2) for v in z] for k, z in sorted(lay["zones"].items())},
            "elevation": e,
            "pdf": drawing_ops(pdf),
        }
    return json.loads(json.dumps(out, ensure_ascii=False))


def make(path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(snapshot(), f, ensure_ascii=False, indent=0, sort_keys=True)
        f.write("\n")
