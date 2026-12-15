// Map JSON checks (Zod). Mirrors schema/map.schema.json (the single JSON Schema of the repo); a test keeps them in step.
// Unknown keys are kept (passthrough) so saving an edited map never drops engine fields (seams, occluders, config …).
import { z } from 'zod';

export const PointSchema = z.tuple([z.number(), z.number()]);
export const LineSchema = z.tuple([PointSchema, PointSchema]);

export const FrontSchema = z
  .object({
    id: z.string().min(1),
    type: z.string().optional(),
    kind: z.string().optional(),
    group: z.string().optional(),
    sides: z.tuple([z.string(), z.string(), z.string(), z.string()]),
    quote: z.boolean().optional(),               // in the quote (missing = door / drawer / panel are in)
    not_quoted: z.enum(['paint_only', 'not_replaced']).optional(),   // D-96: why a door / drawer / panel is out of the quote
    behind: z.array(z.string()).optional(),      // fronts standing in front of this one (covered part not painted)
    checked: z.boolean().optional(),             // carpenter confirmed a part not fully seen in the photo
    sink: z.boolean().optional(),                // the part right under the sink (rule I13)
    own_size: z.boolean().optional(),            // quoted at its own size, not the same as its column partner (I14)
    size_like: z.string().optional(),            // quoted at the size of this other front (owner 12-12)
  })
  .passthrough();

export const SeamSchema = z
  .object({
    line: z.string(),
    edges: z.record(z.string(), z.string()),
    gap_px: z.number().optional(),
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
    quote_moved_out: z.array(z.string()).optional(),   // D-119: appliance / other parts the migration took out of the quote
  })
  .passthrough();

export type Pt = [number, number];
export type Line = [Pt, Pt];
export type Front = z.infer<typeof FrontSchema>;
export type Seam = z.infer<typeof SeamSchema>;
export type MapSpec = z.infer<typeof MapSchema>;

/** Parse + check that every side names an existing line. Returns errors as codes (UI translates them). */
export function parseMap(data: unknown): { ok: true; map: MapSpec } | { ok: false; errors: string[] } {
  const r = MapSchema.safeParse(data);
  if (!r.success) return { ok: false, errors: r.error.issues.map((i) => `SCHEMA:${i.path.join('.')}`) };
  const errors: string[] = [];
  const ids = new Set<string>();
  for (const f of r.data.fronts) {
    if (ids.has(f.id)) errors.push(`DUPLICATE_FRONT:${f.id}`);
    ids.add(f.id);
    for (const s of f.sides) if (!(s in r.data.lines)) errors.push(`MISSING_LINE:${f.id}:${s}`);
  }
  return errors.length ? { ok: false, errors } : { ok: true, map: r.data };
}
