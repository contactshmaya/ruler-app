// @NATIVE_MIGRATION canvas: draws with CanvasRenderingContext2D; native: @shopify/react-native-skia with the same core geometry.
// Drawing only: every position comes from core/ (quads, extents, view maths).
import type { Front, Line, MapSpec, Pt } from '../core/schema';
import { centroid, lineExtent, quads, usedLines } from '../core/geom';
import { frontKind, type FrontKind } from '../core/ops';
import { toScreen, type View } from '../core/view';
import { inQuote, type PhotoSize } from '../core/quote';
import { paintsFront } from '../core/classes';
import { glassHintOpen, glassOn, glassPainted, isGlass } from '../core/glass';
import { fitLabel, quadWidth } from '../core/labels';
import { isUnderside, stripPainted } from '../core/underside';
import { openBayQuad, openBaysToCheck } from '../core/openBays';

export const KIND_TINT: Record<FrontKind, string> = {
  door: 'rgba(59,130,246,0.16)',
  drawer: 'rgba(245,158,11,0.18)',
  panel: 'rgba(139,92,246,0.18)',
  glass: 'rgba(34,211,238,0.20)',
  plinth: 'rgba(16,185,129,0.20)',
  opening: 'rgba(244,63,94,0.20)',
  appliance: 'rgba(71,85,105,0.35)',
  other: 'rgba(148,163,184,0.22)',
};

export interface DrawInput {
  /** T-111: the review's "wrong" spot (image px), drawn under the front labels so a label stays readable. */
  mark?: Pt | null;
  map: MapSpec | null;
  image: CanvasImageSource | null;
  view: View;
  selectedFront: string | null;
  highlight: Set<string>;     // lines of the current drag / selection (they move together)
  active: string | null;      // the one line pressed or selected: drawn apart from its group, with its name
  grab: { name: string; at: Pt; mode: 'shift' | 'tilt-start' | 'tilt-end'; ext: Line | null } | null;   // image px of the finger; ext = pressed piece
  preview: boolean;
  previewColor: string;
  showLabels: boolean;
  addRect: [Pt, Pt] | null;   // image px
  addPts: Pt[];               // corners tapped so far for a new front (image px)
  photo: PhotoSize | null;    // parts beyond it are drawn dashed (estimated, not seen)
  toCheck: Set<string>;       // parts the carpenter still has to confirm (shown with "?")
  openBayPicked?: string | null;   // T-160 r2: this open-bay box stands out (thicker, light fill), the others fade
  focus?: string | null;      // D-80 inspect: only this front is drawn in full; neighbours dashed and faint
  label: (f: Front) => string;
  /** The front's short name (shown alone when the full label does not fit the front, T-111 r2). */
  code?: (f: Front) => string;
}

export function draw(ctx: CanvasRenderingContext2D, w: number, h: number, dpr: number, d: DrawInput) {
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = '#1f2937';
  ctx.fillRect(0, 0, w, h);
  const v = d.view;
  if (d.image) {
    ctx.imageSmoothingEnabled = v.scale < 2;
    const iw = (d.image as { width: number }).width;
    const ih = (d.image as { height: number }).height;
    ctx.drawImage(d.image, v.tx, v.ty, iw * v.scale, ih * v.scale);
  }
  if (!d.map) return;
  const map = d.map;
  const qs = quads(map);
  const path = (pts: Pt[]) => {
    ctx.beginPath();
    pts.forEach((p, i) => {
      const s = toScreen(v, p);
      if (i === 0) ctx.moveTo(s[0], s[1]);
      else ctx.lineTo(s[0], s[1]);
    });
    ctx.closePath();
  };

  // fronts: tint by kind, or the flat preview colour on painted fronts. Fronts standing behind others first.
  const ordered = [...map.fronts].sort((a, b) => (b.behind?.length ? 1 : 0) - (a.behind?.length ? 1 : 0));
  for (const f of ordered) {
    const q = qs.get(f.id);
    if (!q) continue;
    if (d.preview) {
      if (!paintsFront(f)) continue;   // D-96: quoted, or "paint, don't quote"
      ctx.save();
      path(q);
      ctx.clip();
      // a front behind others: the covered part is never painted (only what the photo shows)
      const cover = (f.behind ?? []).map((id) => qs.get(id)).filter((x): x is Pt[] => !!x);
      if (cover.length) {
        ctx.beginPath();
        ctx.rect(0, 0, w, h);
        for (const c of cover) c.forEach((p, i) => { const s = toScreen(v, p); if (i) ctx.lineTo(s[0], s[1]); else ctx.moveTo(s[0], s[1]); });
        ctx.clip('evenodd');
      }
      ctx.globalAlpha = 0.88;
      ctx.fillStyle = d.previewColor;
      ctx.fillRect(0, 0, w, h);
      ctx.restore();
    } else if (d.focus && f.id !== d.focus) {
      path(q);
      ctx.setLineDash([5, 5]);
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(255,255,255,0.45)';
      ctx.stroke();
      ctx.setLineDash([]);
    } else {
      path(q);
      // D-96: "paint, don't quote" keeps its kind tint (hatched); "client keeps it" is grey (hatched)
      // T-149: an underside strip in the panel colour while its cover mark is on (painted), else grey hatched
      const under = isUnderside(f) ? stripPainted(map, f.id) : null;
      ctx.fillStyle = under ? KIND_TINT.panel : under === false ? 'rgba(100,116,139,0.10)'
        : inQuote(f) || paintsFront(f) ? KIND_TINT[frontKind(f)] : 'rgba(100,116,139,0.10)';
      ctx.fill();
      if (under === false || (under === null && !inQuote(f))) hatch(ctx, q.map((p) => toScreen(v, p)));
      // T-024 (flag `glass`): glass drawn apart – cyan cross-hatch and outline (dashed: left as it is; solid: included)
      if (glassOn() && isGlass(f)) {
        const sq = q.map((p) => toScreen(v, p));
        hatch(ctx, sq, 'rgba(103,232,249,0.55)', -1);
        path(q);
        if (!glassPainted(f)) ctx.setLineDash([8, 5]);
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#67e8f9';
        ctx.stroke();
        ctx.setLineDash([]);
      }
      if (f.behind?.length) {
        path(q);
        ctx.setLineDash([3, 4]);
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#fb923c';
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }
  }

  // occluders (I35 keep-from-photo fills and drawn ones): the engine never paints there.
  // Preview: the photo is drawn again over them; edit view: a yellow veil shows what stays as in the photo.
  const occ = ((map as unknown as { occluders?: unknown[] }).occluders ?? [])
    .map((o) => (Array.isArray(o) ? o : (o as { polygon?: unknown; poly?: unknown })?.polygon ?? (o as { poly?: unknown })?.poly))
    .filter((o): o is Pt[] => Array.isArray(o) && o.length >= 3);
  if (occ.length) {
    ctx.save();
    ctx.beginPath();
    for (const o of occ) o.forEach((p, i) => { const s = toScreen(v, p); if (i) ctx.lineTo(s[0], s[1]); else ctx.moveTo(s[0], s[1]); });
    if (d.preview && d.image) {
      ctx.clip();
      const iw = (d.image as { width: number }).width;
      const ih = (d.image as { height: number }).height;
      ctx.drawImage(d.image, v.tx, v.ty, iw * v.scale, ih * v.scale);
    } else if (!d.preview) {
      ctx.fillStyle = 'rgba(250,204,21,0.45)';
      ctx.fill();
    }
    ctx.restore();
  }

  // beyond the photo edge: parts are estimated, drawn dashed (I7)
  if (d.photo) {
    const o = toScreen(v, [0, 0]);
    const e = toScreen(v, [d.photo.w, d.photo.h]);
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, w, h);
    ctx.rect(o[0], o[1], e[0] - o[0], e[1] - o[1]);
    ctx.clip('evenodd');
    ctx.setLineDash([6, 5]);
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = 'rgba(255,255,255,0.8)';
    for (const f of map.fronts) {
      const q = qs.get(f.id);
      if (!q) continue;
      path(q);
      ctx.stroke();
    }
    ctx.restore();
  }

  // lines (visible extents)
  const fixed = new Set(map.fixed_lines ?? []);
  const own = d.focus ? new Set(map.fronts.find((f) => f.id === d.focus)?.sides ?? []) : null;
  for (const n of usedLines(map)) {
    if (own && !own.has(n)) continue;   // inspect: neighbours' lines are only the dashed outlines above
    const e = lineExtent(map, n, qs);
    if (!e) continue;
    const a = toScreen(v, e[0]);
    const b = toScreen(v, e[1]);
    const hi = d.highlight.has(n);
    ctx.setLineDash(fixed.has(n) ? [6, 4] : []);
    ctx.lineWidth = 1.5;   // owner 2026-12-04: a picked line changes colour, never width (a thick line hides the photo edge)
    ctx.strokeStyle = hi ? '#f43f5e' : d.preview ? 'rgba(255,255,255,0.55)' : '#22c55e';
    ctx.beginPath();
    ctx.moveTo(a[0], a[1]);
    ctx.lineTo(b[0], b[1]);
    ctx.stroke();
  }
  ctx.setLineDash([]);

  // the active line on top: same thin width, other colour, dashed, so the photo edge shows through the gaps
  // (owner feedback 2026-12-04: colour, not thickness; dashed makes matching the photo easier)
  const act = d.grab?.ext ?? (d.active ? lineExtent(map, d.active, qs) : null);
  if (act && d.active) {
    const a = toScreen(v, act[0]);
    const b = toScreen(v, act[1]);
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = '#22d3ee';
    ctx.setLineDash([8, 6]);
    ctx.beginPath();
    ctx.moveTo(a[0], a[1]);
    ctx.lineTo(b[0], b[1]);
    ctx.stroke();
    ctx.setLineDash([]);
    // name tag + what a drag does here: ↔ moves the line, ↻ tilts it around its far end
    const at = d.grab ? toScreen(v, d.grab.at) : [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2] as Pt;
    // end handles: press one to move that end only (the other end stays); press anywhere else to move the line
    for (const [i, e] of [a, b].entries()) {
      const moving = d.grab && d.grab.name === d.active && d.grab.mode === (i === 0 ? 'tilt-start' : 'tilt-end');
      ctx.beginPath();
      ctx.arc(e[0], e[1], 9, 0, Math.PI * 2);   // hollow ring: the photo corner stays visible inside it
      if (moving) {
        ctx.fillStyle = 'rgba(34,211,238,0.35)';
        ctx.fill();
      }
      ctx.lineWidth = 2;
      ctx.strokeStyle = '#22d3ee';
      ctx.stroke();
    }
    const tag = d.active + (d.grab ? (d.grab.mode === 'shift' ? '  ↔' : '  ↻') : '');
    ctx.font = 'bold 14px system-ui, sans-serif';
    ctx.textAlign = 'start';
    ctx.textBaseline = 'middle';
    const tw = ctx.measureText(tag).width + 10;
    const tx = Math.min(at[0] + 12, w - tw - 4);
    const ty = Math.max(at[1] - 22, 12);
    ctx.fillStyle = 'rgba(0,0,0,0.8)';
    ctx.fillRect(tx, ty - 11, tw, 22);
    ctx.fillStyle = '#22d3ee';
    ctx.fillText(tag, tx + 5, ty);
  }

  // T-160 open bay to confirm (a hint, never a part): a dashed amber outline, no fill, until the carpenter answers.
  // r2: the picked one stands out (thicker, light orange fill); the others fade while one is picked
  if (!d.preview && !d.focus) {
    const picked = d.openBayPicked ?? null;
    for (const h of openBaysToCheck(map)) {
      const on = picked === h.id;
      path(openBayQuad(h));
      ctx.save();
      if (picked && !on) ctx.globalAlpha = 0.35;
      if (on) { ctx.fillStyle = 'rgba(251,146,60,0.12)'; ctx.fill(); }   // a light tint of the orange #fb923c (not the drawers' amber)
      ctx.setLineDash(on ? [] : [10, 6]);
      ctx.lineWidth = on ? 4.5 : 2.5;
      ctx.strokeStyle = '#f59e0b';
      ctx.stroke();
      ctx.restore();
    }
  }

  // T-024 engine hint (never applied by itself): a dashed cyan outline, no fill, over the lines (owner-eye r3 #6)
  if (glassOn() && !d.preview) {
    for (const f of map.fronts) {
      const q = qs.get(f.id);
      if (!q || !glassHintOpen(f) || (d.focus && f.id !== d.focus)) continue;
      path(q);
      ctx.setLineDash([8, 6]);
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = '#22d3ee';
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }

  // selected front outline + corners
  if (d.selectedFront && qs.get(d.selectedFront)) {
    const q = qs.get(d.selectedFront)!;
    path(q);
    ctx.lineWidth = 3;
    ctx.strokeStyle = '#facc15';
    ctx.stroke();
    ctx.fillStyle = '#facc15';
    for (const c of q) {
      const s = toScreen(v, c);
      ctx.beginPath();
      ctx.arc(s[0], s[1], 4, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  // T-111 r3: the "wrong" spot, before the labels (owner's eye: the ring covered the label on the tablet)
  if (d.mark) {
    const [x, y] = toScreen(v, d.mark);
    ctx.save();
    ctx.lineWidth = 2.5;
    for (const [r, c] of [[21, 'rgba(0,0,0,0.6)'], [18, '#f43f5e']] as const) {
      ctx.strokeStyle = c;
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.fillStyle = '#f43f5e';
    ctx.beginPath();
    ctx.arc(x, y, 4, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  // front ids
  if (d.showLabels) {
    ctx.font = '12px system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (const f of map.fronts) {
      const q = qs.get(f.id);
      if (!q || (d.focus && f.id !== d.focus)) continue;
      const s = toScreen(v, centroid(q));
      const check = d.toCheck.has(f.id);
      // T-111 r2: never wider than the front itself (labels overlapped on a phone): full, else the code, else none
      const room = quadWidth(q.map((p) => toScreen(v, p))) - 4;
      const text = fitLabel((check ? '? ' : '') + d.label(f), (check ? '? ' : '') + (d.code ? d.code(f) : f.id), room, (x) => ctx.measureText(x).width);
      if (text === null) continue;
      const tw = ctx.measureText(text).width + 8;
      ctx.fillStyle = check ? 'rgba(180,83,9,0.9)' : inQuote(f) ? 'rgba(0,0,0,0.6)' : 'rgba(71,85,105,0.85)';
      ctx.fillRect(s[0] - tw / 2, s[1] - 9, tw, 18);
      ctx.fillStyle = inQuote(f) ? '#fff' : '#cbd5e1';
      ctx.fillText(text, s[0], s[1]);
      if (!inQuote(f) && !(glassOn() && isGlass(f))) {   // left out of the quote: crossed out (glass: plain text, owner-eye r3 #5)
        ctx.fillRect(s[0] - tw / 2 + 3, s[1], tw - 6, 1.5);
      }
    }
  }

  if (d.addPts.length) {
    const ps = d.addPts.map((p) => toScreen(v, p));
    ctx.setLineDash([6, 4]);
    ctx.lineWidth = 2;
    ctx.strokeStyle = '#facc15';
    ctx.beginPath();
    ps.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.font = 'bold 12px system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ps.forEach((p, i) => {
      ctx.beginPath();
      ctx.arc(p[0], p[1], 9, 0, Math.PI * 2);
      ctx.fillStyle = '#facc15';
      ctx.fill();
      ctx.fillStyle = '#111';
      ctx.fillText(String(i + 1), p[0], p[1]);
    });
  }

  if (d.addRect) {
    const [p, q] = d.addRect;
    path([p, [q[0], p[1]], q, [p[0], q[1]]]);
    ctx.setLineDash([6, 4]);
    ctx.lineWidth = 2;
    ctx.strokeStyle = '#facc15';
    ctx.stroke();
    ctx.setLineDash([]);
  }
}

/** Diagonal hatching inside a polygon (screen px): marks a part left out of the quote. */
function hatch(ctx: CanvasRenderingContext2D, q: Pt[], color = 'rgba(203,213,225,0.45)', dir: 1 | -1 = 1) {
  ctx.save();
  ctx.beginPath();
  q.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
  ctx.closePath();
  ctx.clip();
  const xs = q.map((p) => p[0]), ys = q.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  ctx.strokeStyle = color;
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = x0 - (y1 - y0); x < x1; x += 10) {
    if (dir === 1) {
      ctx.moveTo(x, y1);
      ctx.lineTo(x + (y1 - y0), y0);
    } else {
      ctx.moveTo(x, y0);
      ctx.lineTo(x + (y1 - y0), y1);
    }
  }
  ctx.stroke();
  ctx.restore();
}
