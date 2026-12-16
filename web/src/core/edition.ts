// D-97: two editor versions. 'internal' keeps every development option; 'carpenter' shows only the carpenter's flow.
// Chosen by config (DEFAULT_EDITION) and a URL flag (?edition=carpenter | ?edition=internal). No DOM: the UI passes the
// query string in. Not a security boundary – it only decides what the screen shows.
import type { MapSource } from './api';

export type Edition = 'internal' | 'carpenter';
export const EDITIONS: readonly Edition[] = ['internal', 'carpenter'];

/** Config: the version shown without a URL flag. The editor runs on the local dev server today, so internal. */
export const DEFAULT_EDITION: Edition = 'internal';

export interface EditionFeatures {
  mapSource: boolean;          // map source buttons hand / agent / best
  folders: boolean;            // folder (set) picker, D-84
  ownerCheck: boolean;         // "mark as checked", D-70 / D-77
  agentAppliances: boolean;    // add the agent map's appliances (I26)
  serverDetails: boolean;      // messages that name the local server / start-editor.cmd
  straighten: boolean;         // "Straighten to perspective" (I18, D-85)
  numberIds: boolean;          // fronts named by number only ("1", not "F1"; owner's eye 12-16, B2)
  /** Precise mapping default when a map opens (D-97 gap 3). */
  preciseFor(base: MapSource): boolean;
}

const FEATURES: Record<Edition, EditionFeatures> = {
  internal: {
    mapSource: true, folders: true, ownerCheck: true, agentAppliances: true, serverDetails: true, straighten: true,
    numberIds: false,                                // the owner matches map ids with the map files
    preciseFor: (base) => base === 'hand',          // hand maps are mapped from scratch; AI maps are fixed up
  },
  carpenter: {
    mapSource: false, folders: false, ownerCheck: false, agentAppliances: false, serverDetails: false, straighten: false,
    numberIds: true,
    preciseFor: () => false,                         // the carpenter fixes an AI map: edges move together
  },
};

/** The version from a URL query string (`?edition=carpenter`); an unknown or missing value gives `fallback`. */
export function editionFrom(query: string, fallback: Edition = DEFAULT_EDITION): Edition {
  // plain parsing: core compiles without DOM types (no URLSearchParams)
  const pair = query.replace(/^\?/, '').split('&').map((x) => x.split('=')).find(([k]) => k === 'edition');
  let v: string | null = null;
  try { v = pair?.[1] ? decodeURIComponent(pair[1]) : null; } catch { v = null; }
  return v && (EDITIONS as readonly string[]).includes(v) ? (v as Edition) : fallback;
}

export const featuresOf = (e: Edition): EditionFeatures => FEATURES[e];

/** Messages that tell the developer about the local server have a plain carpenter wording (same reason, same help). */
const CARPENTER_MESSAGES: Record<string, string> = {
  'error.engineDown': 'carpenter.engineDown',
  'error.save': 'carpenter.save',
  'error.feedback': 'carpenter.feedback',
};

export function messageFor(code: string, e: Edition): string {
  return featuresOf(e).serverDetails ? code : CARPENTER_MESSAGES[code] ?? code;
}
