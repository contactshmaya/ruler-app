// The map editor's Api (core/api.ts) on top of the cloud engine API: one photo = one "kitchen" in the editor.
// The editor store stays the same for the local editor and the cloud app; what the engine has no route for yet is
// stubbed here (edit log, history, snap, straighten, folders) and listed in the T-013 hand-off.
import { ApiError, type Api, type FeedbackNote, type FeedbackOutcome, type SnapResult } from './api';
import { EngineError, type CloudClient } from './cloud';
import type { MapSpec } from './schema';

export interface CloudEditorOptions {
  client: CloudClient;
  /** Object URL of the photo's work image (fetched with the login header by the image adapter). */
  photoUrl: (photoId: string) => string;
  /** D-101: feedback from any screen; stored by the feedback adapter. */
  feedback: (note: FeedbackNote) => Promise<void | FeedbackOutcome>;
  /** D-159: true while the editor's openings gate is open (the customer signed); sent with each save so the engine
   * applies the same gate. Absent: never signed (the map editor). */
  openingsSigned?: () => boolean;
}

/** An empty map: the carpenter marks fronts by hand when no automatic map exists (what still works, D-13). */
export const EMPTY_MAP: MapSpec = { lines: {}, fronts: [] };

const toApiError = (e: unknown) =>
  e instanceof EngineError ? new ApiError(e.reason === 'ENGINE_DOWN' ? 'ENGINE_DOWN' : e.reason, e.status) : e;

export function createCloudEditorApi(o: CloudEditorOptions): Api & { version(photoId: string): number | null; photos: string[] } {
  const versions = new Map<string, number | null>();
  const photos: string[] = [];
  return {
    photos,
    version: (k) => versions.get(k) ?? null,
    kitchens: async () => photos.map((id) => ({ id, maps: ['agent'], edits: [] })),
    photoUrl: (k) => o.photoUrl(k),
    async getMap(k) {
      try {
        const mv = await o.client.getMap(k);
        versions.set(k, mv?.version ?? null);
        return mv?.map ?? structuredCloneMap(EMPTY_MAP);
      } catch (e) { throw toApiError(e); }
    },
    async saveMap(k, _base, map) {
      try {
        const mv = await o.client.putMap(k, map, versions.get(k) ?? null, o.openingsSigned?.() ?? false);
        versions.set(k, mv.version);
      } catch (e) { throw toApiError(e); }
    },
    log: async () => { /* stub: the engine has no edit-log route yet (T-013 hand-off) */ },
    feedback: (note) => o.feedback(note),
    history: async () => [],
    // stub: no snap route on the engine yet – the line stays where the finger left it ("not snapped")
    snap: async (_k, map, names): Promise<SnapResult> => ({
      lines: Object.fromEntries(names.filter((n) => map.lines[n]).map((n) => [n, { line: map.lines[n]!, action: null, shift_px: null }])),
      ms: 0, engine: 'none',
    }),
    straighten: async () => ({ lines: {}, ms: 0, engine: 'none' }),
    getSet: async () => { throw new ApiError('NO_FOLDERS', 0); },
    openSet: async () => { throw new ApiError('NO_FOLDERS', 0); },
    browse: async () => { throw new ApiError('NO_FOLDERS', 0); },
  };
}

function structuredCloneMap(m: MapSpec): MapSpec {
  return JSON.parse(JSON.stringify(m)) as MapSpec;
}
