// The Zod map check and the repo's JSON Schema (schema/map.schema.json) must describe the same required fields.
import { describe, expect, it } from 'vitest';
import js from '../../../schema/map.schema.json';
import { CUP_EDGES, FrontSchema, HANDLE_PLACES, HANDLE_TYPES, MapSchema, OPENINGS, parseMap, ROW_OVERRIDES, SeamSchema } from './schema';

const req = (z: { shape: Record<string, { isOptional(): boolean }> }) =>
  Object.entries(z.shape).filter(([, v]) => !v.isOptional()).map(([k]) => k).sort();

describe('map schema', () => {
  it('required keys match the JSON Schema', () => {
    expect(req(MapSchema as never)).toEqual([...js.required].sort());
    expect(req(FrontSchema as never)).toEqual([...js.properties.fronts.items.required].sort());
    expect(req(SeamSchema as never)).toEqual([...js.properties.seams.items.required].sort());
  });
  it('optional keys of the JSON Schema exist in Zod', () => {
    expect(Object.keys(js.properties).sort()).toEqual(Object.keys((MapSchema as never as { shape: object }).shape).sort());
    // elevation (b): the front's fields too (opening, opening_src, hinges, hinge_cups, handle …)
    expect(Object.keys(js.properties.fronts.items.properties).sort()).toEqual(Object.keys((FrontSchema as never as { shape: object }).shape).sort());
  });
  it('enums match the JSON Schema (openings, handles, cup edges)', () => {
    const p = js.properties.fronts.items.properties;
    expect([...OPENINGS]).toEqual(p.opening.enum);
    expect([...HANDLE_TYPES]).toEqual(js.$defs.handle.properties.type.enum);
    expect([...HANDLE_PLACES]).toEqual(js.$defs.handle.properties.place.enum);
    expect([...CUP_EDGES]).toEqual(p.hinge_cups.items.properties.edge.enum);
    expect(p.hinges.maximum).toBe(6);
    expect([...ROW_OVERRIDES]).toEqual(js.properties.row_override.enum);   // T-009d
  });
  it('T-009d: row_override takes W or B only', () => {
    const m = { lines: {}, fronts: [] };
    expect(parseMap({ ...m, row_override: 'B' }).ok).toBe(true);
    expect(parseMap({ ...m, row_override: 'W' }).ok).toBe(true);
    expect(parseMap({ ...m, row_override: 'T' }).ok).toBe(false);
  });
});
