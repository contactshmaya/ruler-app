// @NATIVE_MIGRATION canvas: draws with CanvasRenderingContext2D; native: @shopify/react-native-skia with the same core geometry.
// Drawing only: every position comes from core/ (quads, extents, view maths).
import type { Line, MapSpec, Pt } from '../core/schema';
import { centroid, lineExtent, quads, usedLines } from '../core/geom';
import { frontKind, isPainted, type FrontKind } from '../core/ops';
import { toScreen, type View } from '../core/view';

const KIND_TINT: Record<FrontKind, string> = {
  door: 'rgba(59,130,246,0.16)',
  drawer: 'rgba(245,158,11,0.18)',
  panel: 'rgba(139,92,246,0.18)',
  glass: 'rgba(34,211,238,0.20)',
  other: 'rgba(148,163,184,0.22)',
};

export interface DrawInput {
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

  // fronts: tint by kind, or the flat preview colour on painted fronts
  for (const f of map.fronts) {
    const q = qs.get(f.id);
    if (!q) continue;
    path(q);
    if (d.preview) {
      if (!isPainted(f)) continue;
      ctx.globalAlpha = 0.88;
      ctx.fillStyle = d.previewColor;
      ctx.fill();
      ctx.globalAlpha = 1;
    } else {
      ctx.fillStyle = KIND_TINT[frontKind(f)];
      ctx.fill();
    }
  }

  // lines (visible extents)
  const fixed = new Set(map.fixed_lines ?? []);
  for (const n of usedLines(map)) {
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

  // front ids
  if (d.showLabels) {
    ctx.font = '12px system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    for (const f of map.fronts) {
      const q = qs.get(f.id);
      if (!q) continue;
      const s = toScreen(v, centroid(q));
      ctx.fillStyle = 'rgba(0,0,0,0.55)';
      const tw = ctx.measureText(f.id).width + 8;
      ctx.fillRect(s[0] - tw / 2, s[1] - 9, tw, 18);
      ctx.fillStyle = '#fff';
      ctx.fillText(f.id, s[0], s[1]);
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
