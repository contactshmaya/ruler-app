// Map JSON checks (Zod). Mirrors schema/map.schema.json (the single JSON Schema of the repo); a test keeps them in step.
// Unknown keys are kept (passthrough) so saving an edited map never drops engine fields (seams, occluders, config …).
import { z } from 'zod';

// T-030 item 9: the CSP has no 'unsafe-eval'. Zod's fast path compiles code with `new Function`, and even its probe
// for that shows up as a CSP violation, so it is switched off before any schema is used (same results, no eval).
z.config({ jitless: true });

export const PointSchema = z.tuple([z.number(), z.number()]);
export const LineSchema = z.tuple([PointSchema, PointSchema]);

// elevation (b): openings, hinges and handles (design 2026-12-17 §1; JSON Schema $defs.handle and fronts.items)
export const OPENINGS = ['hinge_left', 'hinge_right', 'lift_up', 'drop_down', 'drawer', 'fixed'] as const;
export const HANDLE_TYPES = ['none', 'knob', 'bar', 'profile', 'push'] as const;
export const HANDLE_PLACES = ['top', 'middle', 'bottom', 'center'] as const;
export const CUP_EDGES = ['top', 'bottom', 'left', 'right'] as const;
export const SET_BY = ['carpenter', 'measurer'] as const;
export const ROW_OVERRIDES = ['W', 'B'] as const;
export const FACINGS = ['front', 'side', 'under'] as const;   // T-149: missing = front
const Mm = z.number().min(0).max(3000);
export const HandleSchema = z
  .object({
    type: z.enum(HANDLE_TYPES),
    place: z.enum(HANDLE_PLACES).optional(),
    length_mm: Mm.optional(),                    // planned (Q4)
    offset_mm: Mm.optional(),                    // planned (Q4)
  })
  .passthrough();
export const CupSchema = z.object({ edge: z.enum(CUP_EDGES), mm: Mm }).passthrough();

// T-024: engine.glass suggest_glass gives per door / drawer {id, glass, score, why}; on a front it is stored without the id
export const GlassHintSchema = z
  .object({
    glass: z.boolean(),
    score: z.number().min(0).max(1),
    why: z.record(z.string(), z.unknown()).optional(),
  })
  .passthrough();
export const GlassSuggestionSchema = GlassHintSchema.extend({ id: z.string().min(1) });

export const FrontSchema = z
  .object({
    id: z.string().min(1),
    type: z.string().optional(),
    kind: z.string().optional(),
    group: z.string().optional(),
    sides: z.tuple([z.string(), z.string(), z.string(), z.string()]),
    quote: z.boolean().optional(),               // in the quote (missing = door / drawer / panel are in)
    not_quoted: z.enum(['paint_only', 'not_replaced']).optional(),   // D-96: why a door / drawer / panel is out of the quote
    glass_hint: GlassHintSchema.optional(),      // T-024: the engine's glass suggestion (suggest_glass shape); read-only, never auto-applied
    behind: z.array(z.string()).optional(),      // fronts standing in front of this one (covered part not painted)
    checked: z.boolean().optional(),             // carpenter confirmed a part not fully seen in the photo
    sink: z.boolean().optional(),                // the part right under the sink (rule I13)
    own_size: z.boolean().optional(),            // quoted at its own size, not the same as its column partner (I14)
    size_like: z.string().optional(),            // quoted at the size of this other front (owner 12-12)
    opening: z.enum(OPENINGS).optional(),        // how it opens, seen from the front (physical left / right)
    opening_src: z.enum(['guess', 'set']).optional(),   // guess = core/openings.ts rules; set = the carpenter's / measurer's
    set_by: z.enum(SET_BY).optional(),                  // D-159: who set or confirmed it (carpenter / measurer)
    hinges: z.number().int().min(0).max(6).optional(),
    hinge_cups: z.array(CupSchema).max(6).optional(),
    handle: HandleSchema.optional(),
    facing: z.enum(FACINGS).optional(),          // T-149: front (missing) | side (seen at an angle) | under (a wall cabinet's underside)
  })
  .passthrough();

/** T-149 (D-295): the carpenter's underside cover mark for one wall cabinet (its doors / panels). depth_mm > 0 (≤ 3000) is
 * the depth he measured; missing = the line has no price. strip = the underside part drawn on the photo. */
export const UndersideCoverSchema = z
  .object({
    fronts: z.array(z.string()).min(1),
    cover: z.boolean(),
    depth_mm: z.number().gt(0).max(3000).optional(),
    strip: z.string().optional(),
    extra_work: z.boolean().optional(),
  })
  .passthrough();

export const SeamSchema = z
  .object({
    line: z.string(),
    edges: z.record(z.string(), z.string()),
    gap_px: z.number().optional(),
  })
  .passthrough();

/** T-160 (D-245, D-69 I23): an open bay the plinth rule carried the plinth under, so a front may be missing. Written by
 * the auto-map job, never a part: quad = outline in photo px [tl, tr, br, bl] (a preview); answer = the carpenter's reply
 * (front = a front is missing, he draws it; open = open on purpose); missing = still to check. */
export const OPEN_BAY_ANSWERS = ['front', 'open'] as const;
export const OpenBayHintSchema = z
  .object({
    id: z.string().min(1),
    plinth: z.string().optional(),
    kind: z.enum(['end', 'line']).optional(),
    quad: z.array(z.tuple([z.number(), z.number()])).length(4),
    answer: z.enum(OPEN_BAY_ANSWERS).optional(),
  })
  .passthrough();

export const MapSchema = z
  .object({
    lines: z.record(z.string(), LineSchema),
    fronts: z.array(FrontSchema),
    fixed_lines: z.array(z.string()).optional(),
    seams: z.array(SeamSchema).optional(),
    no_plinth: z.boolean().optional(),           // carpenter: this kitchen has no plinth to map (I11)
    tile_plinth: z.boolean().optional(),         // plinth cut in line with the floor tiles: not replaced, not mapped (I12)
    owner_checked: z.string().optional(),        // ISO time the owner marked this map as checked (D-70, D-77); any edit clears it
    carpenter_checked: z.string().optional(),    // ISO time the carpenter pressed "finish" (D-177, T-023 r2); any edit clears it
    quote_moved_out: z.array(z.string()).optional(),   // D-119: appliance / other parts the migration took out of the quote
    handle_default: HandleSchema.optional(),     // elevation (b): one handle for the whole kitchen
    row_override: z.enum(ROW_OVERRIDES).optional(),   // T-009d: type of the row guessed with no floor cue (W / B)
    underside_covers: z.array(UndersideCoverSchema).optional(),   // T-149: one mark per wall cabinet
    open_bay_hints: z.array(OpenBayHintSchema).optional(),       // T-160: open bays to confirm (missing front?)
  })
  .passthrough();

export type Pt = [number, number];
export type Line = [Pt, Pt];
export type Front = z.infer<typeof FrontSchema>;
export type Seam = z.infer<typeof SeamSchema>;
export type UndersideCover = z.infer<typeof UndersideCoverSchema>;
export type OpenBayHint = z.infer<typeof OpenBayHintSchema>;
export type OpenBayAnswer = typeof OPEN_BAY_ANSWERS[number];
export type MapSpec = z.infer<typeof MapSchema>;

/** Parse + check that every side names an existing line. Returns errors as codes (UI translates them). */
export function parseMap(data: unknown): { ok: true; map: MapSpec; warnings?: string[] } | { ok: false; errors: string[] } {
  // T-009d r2 (Vera): a bad row_override (not W / B) is dropped with a warning; the map itself is kept (the engine does
  // the same, cloud/mapdoc.py validate_map): the row then shows its guess again
  const warnings: string[] = [];
  if (data && typeof data === 'object' && 'row_override' in data
    && !(ROW_OVERRIDES as readonly unknown[]).includes((data as { row_override?: unknown }).row_override)) {
    data = { ...(data as object) };
    delete (data as { row_override?: unknown }).row_override;
    warnings.push('ROW_OVERRIDE_DROPPED');
  }
  const r = MapSchema.safeParse(data);
  if (!r.success) return { ok: false, errors: r.error.issues.map((i) => `SCHEMA:${i.path.join('.')}`) };
  const errors: string[] = [];
  const ids = new Set<string>();
  for (const f of r.data.fronts) {
    if (ids.has(f.id)) errors.push(`DUPLICATE_FRONT:${f.id}`);
    ids.add(f.id);
    for (const s of f.sides) if (!(s in r.data.lines)) errors.push(`MISSING_LINE:${f.id}:${s}`);
    errors.push(...openingErrors(f));
  }
  errors.push(...undersideErrors(r.data, ids));
  return errors.length ? { ok: false, errors } : { ok: true, map: r.data, ...(warnings.length ? { warnings } : {}) };
}

const HINGED_OPENINGS: readonly string[] = ['hinge_left', 'hinge_right', 'lift_up'];
/** Elevation (b) rules the schema can't say (the engine checks the same: server/cloud/mapdoc.py `check_openings`).
 * The kind test repeats ops.ts frontKind (door / drawer / panel) so this file needs no other core module. */
export function openingErrors(f: Front): string[] {
  const t = f.type ?? 'front';
  const painted = t === 'panel' || (t === 'front');
  const e: string[] = [];
  if (f.opening !== undefined && !painted) e.push(`OPENING_KIND:${f.id}`);
  if ((f.hinges !== undefined || f.hinge_cups !== undefined) && !HINGED_OPENINGS.includes(f.opening ?? '')) e.push(`HINGES_OPENING:${f.id}`);
  if (f.hinge_cups !== undefined && f.hinge_cups.length !== f.hinges) e.push(`HINGE_CUPS_COUNT:${f.id}`);
  return e;
}

/** T-149: every id an underside cover mark names exists (the engine checks the same: cloud/mapdoc.py check_undersides). */
export function undersideErrors(map: MapSpec, ids: ReadonlySet<string> = new Set(map.fronts.map((f) => f.id))): string[] {
  const e: string[] = [];
  (map.underside_covers ?? []).forEach((c, i) => {
    for (const id of c.fronts) if (!ids.has(id)) e.push(`UNDERSIDE_FRONT:${i}:${id}`);
    if (c.strip !== undefined && !ids.has(c.strip)) e.push(`UNDERSIDE_STRIP:${i}:${c.strip}`);
  });
  return e;
}
