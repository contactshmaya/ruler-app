// T-038: which app a page load shows. Two apps in one build: the internal map editor (/, the local editor server) and
// the cloud app shell (/app). A production build serves only the shell: any other path is replaced by /app (the hash,
// i.e. the shell's screen, is kept). Dev and local builds keep / = editor, /app = shell. No DOM: the caller passes the
// path and hash in.

export const SHELL_PATH = '/app';

export interface Entry {
  page: 'shell' | 'editor';
  /** Production only: the URL to replace the current one with (path + kept hash); absent = keep the URL. */
  redirect?: string;
}

/** Whether a path is the shell's page (/app, with or without a trailing slash). */
export const isShellPath = (pathname: string): boolean => pathname.replace(/\/+$/, '').endsWith(SHELL_PATH);

export function entryFor(o: { production: boolean; pathname: string; hash: string }): Entry {
  if (isShellPath(o.pathname)) return { page: 'shell' };
  if (!o.production) return { page: 'editor' };
  return { page: 'shell', redirect: SHELL_PATH + o.hash };
}
