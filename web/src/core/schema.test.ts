// The Zod map check and the repo's JSON Schema (schema/map.schema.json) must describe the same required fields.
import { describe, expect, it } from 'vitest';
import js from '../../../schema/map.schema.json';
import { FrontSchema, MapSchema, SeamSchema } from './schema';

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
  });
});
