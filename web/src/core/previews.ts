// T-041b: a finished preview (render) shows on every device and after a reload. The engine adds each photo's newest
// finished preview to the photo (`latest_render`, GET /projects/{id} and /photos/{id}); the app keeps previews made in
// this session in memory (shellStore `previews`). These rules pick which one is shown. No DOM, no React.
import type { Job, LatestRender, Photo } from './cloud';

/** Preview state of one photo: the colour asked, its render job (null = asked, request on its way), the refusal
 * (shellStore's PreviewState is this with its Refusal). */
export interface PreviewStateOf<E> { color: string; job: Job | null; error: E | null }

/** The engine's latest finished preview as a done render job (its image: the job-image route). */
export function renderJobOf(photoId: string, lr: LatestRender): Job {
  return { job_id: lr.job_id, kind: 'render', status: 'done', request_id: '', photo_id: photoId, attempts: 0,
    created_at: lr.finished_at, finished_at: lr.finished_at, result: { color: lr.color, map_version: lr.map_version } };
}

const newer = (a: string | null | undefined, b: string | null | undefined) =>
  !!a && (!b || Date.parse(a) > Date.parse(b));

/** The state to keep for a photo once the engine's latest preview is known. Nothing in memory → the engine's one.
 * In memory and newer (or still asked / running, or refused) → kept as it is. In memory, done, but the engine has a
 * newer one (made on another device since) → the engine's. */
export function seedPreview<E>(cur: PreviewStateOf<E> | undefined, photoId: string, lr: LatestRender | null | undefined): PreviewStateOf<E> | undefined {
  if (!lr) return cur;
  if (!cur) return { color: lr.color, job: renderJobOf(photoId, lr), error: null };
  const done = cur.job?.status === 'done' ? cur.job : null;
  if (done && done.job_id !== lr.job_id && newer(lr.finished_at, done.finished_at)) {
    return { ...cur, color: lr.color, job: renderJobOf(photoId, lr), error: null };
  }
  return cur;
}

/** Every photo of a job: the previews with the engine's latest ones seeded in (the same object when nothing changes). */
export function seedPreviews<E>(cur: Record<string, PreviewStateOf<E>>, photos: readonly Photo[]): Record<string, PreviewStateOf<E>> {
  let out = cur;
  for (const ph of photos) {
    const next = seedPreview(cur[ph.photo_id], ph.photo_id, ph.latest_render);
    if (next !== undefined && next !== cur[ph.photo_id]) out = { ...out, [ph.photo_id]: next };
  }
  return out;
}

/** The render job whose image a screen shows for a photo (the customer's estimate): this session's done preview, or
 * the engine's latest one when it is newer or there is none here. Null = no preview yet. */
export function shownPreviewJob(cur: PreviewStateOf<unknown> | undefined, lr: LatestRender | null | undefined): string | null {
  const done = cur?.job?.status === 'done' ? cur.job : null;
  if (done && !(lr && lr.job_id !== done.job_id && newer(lr.finished_at, done.finished_at))) return done.job_id;
  return lr?.job_id ?? null;
}

/** T-053: what the preview button waits for. 'queued' / 'painting' = the render job (asked or queued / running on the
 * server); 'loading' = the job is done but its picture is not on screen yet (being downloaded, or decoded – the image's
 * load event has not come); 'idle' = nothing to wait for (the button is on again). The button stays busy until the new
 * picture has actually appeared, not only until the job ends (owner's note 2026-12-23: it came on 3–4 s too early). */
export type PreviewPhase = 'idle' | 'queued' | 'painting' | 'loading';

export function previewPhase(o: {
  /** The render was asked and has not ended (request on its way, queued or running). */
  running: boolean;
  /** Its job's status, null while the request is on its way. */
  status: Job['status'] | null;
  /** The done render job whose picture should show, or null. */
  shownJob: string | null;
  /** The picture's address once downloaded for that job (null while downloading), and whether the download failed. */
  imageUrl: string | null; imageFailed: boolean;
  /** The address of the last picture whose load (or error) event came. */
  loadedUrl: string | null;
}): PreviewPhase {
  if (o.running) return o.status === 'running' ? 'painting' : 'queued';
  if (!o.shownJob || o.imageFailed) return 'idle';
  return o.imageUrl !== null && o.loadedUrl === o.imageUrl ? 'idle' : 'loading';
}

/**
 * T-067: the preview picture's height on a sideways phone, so the whole picture (and the zoom buttons beside it) shows
 * on the first view, under the real bars. `view` = the page's visible height; `top` = the stage's top from the page's
 * top (the bars and anything above the stage); `padTop` / `padBottom` = the stage's own bands (the label band above
 * the picture); `gap` = the room kept under the stage. Whole px, rounded down; never under `min` (then the page
 * scrolls, as before) and never above `max`. The preview has no corner points, so no grab room is kept.
 */
export const previewFitHeight = (o: { view: number; top: number; padTop: number; padBottom: number; gap: number },
  min = 120, max = 640): number =>
  Math.max(min, Math.min(max, Math.floor(o.view - o.top - o.padTop - o.padBottom - o.gap)));
