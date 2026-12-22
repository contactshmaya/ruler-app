// T-041 part A (D-210): which of a job's photos a step opens and which photos the customer sees. Maps, renders and
// scale are per photo; a job may have several photos and only some of them mapped. No DOM, no React.

/** The photo a job's steps open by default (the render step, the quote's back-links, the simple quote's preview
 * link): the first photo (job order) that has a map, else the first photo, else null (no photos). */
export function defaultPhoto(photoIds: readonly string[], isMapped: (id: string) => boolean): string | null {
  return photoIds.find(isMapped) ?? photoIds[0] ?? null;
}

/** All photos, the mapped ones first; job order kept inside each group (the render step's photo chips). */
export function mappedFirst(photoIds: readonly string[], isMapped: (id: string) => boolean): string[] {
  return [...photoIds.filter((id) => isMapped(id)), ...photoIds.filter((id) => !isMapped(id))];
}

/** Only the mapped photos, in job order (the customer's estimate shows each of them with its latest preview). */
export function mappedPhotos(photoIds: readonly string[], isMapped: (id: string) => boolean): string[] {
  return photoIds.filter((id) => isMapped(id));
}
