// T-038: which app a page load shows. Two apps in one build: the internal map editor (/, the local editor server) and
// the cloud app shell (/app). A production build serves only the shell: any other path is replaced by /app (the hash,
// i.e. the shell's screen, is kept). Dev and local builds keep / = editor, /app = shell. No DOM: the caller passes the
// path and hash in.

export const SHELL_PATH = '/app';

export interface Entry {
  page: 'shell' | 'editor' | 'sim';
  /** T-073: the maker id of a simulator page (/s/<maker>). */
  maker?: string;
  /** Production only: the URL to replace the current one with (path + kept hash); absent = keep the URL. */
  redirect?: string;
}

/** Whether a path is the shell's page (/app, with or without a trailing slash). */
export const isShellPath = (pathname: string): boolean => pathname.replace(/\/+$/, '').endsWith(SHELL_PATH);

/** T-073: the maker-site simulator's page, /s/<maker> (unlisted, behind a demo access code): the maker id, or null. */
export function simMakerOf(pathname: string): string | null {
  const m = /^\/s\/([a-z0-9][a-z0-9-]{1,31})\/?$/.exec(pathname);
  return m ? m[1]! : null;
}

export function entryFor(o: { production: boolean; pathname: string; hash: string }): Entry {
  const maker = simMakerOf(o.pathname);
  if (maker) return { page: 'sim', maker };
  if (isShellPath(o.pathname)) return { page: 'shell' };
  if (!o.production) return { page: 'editor' };
  return { page: 'shell', redirect: SHELL_PATH + o.hash };
}
