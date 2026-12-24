// T-063 r2: one test run per port at a time, decided at once. A free-port check alone left a window as long as the
// first run's start-up (synthetic photo + engine import, 4–6 s): its ports stay free until its engines bind, so a second
// run started in that window passed the check and then tested the first run's engines. Now each run first takes a lock
// file per port (created atomically with exclusive create, holding its process id) in the system temp folder, shared by
// every checkout of this user; it is removed when the run exits. A lock whose process is gone is stale and taken over.
import { spawnSync } from 'node:child_process';
import { closeSync, openSync, readFileSync, renameSync, rmSync, statSync, utimesSync, writeFileSync, writeSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

export const lockPath = (port) => join(tmpdir(), `ruler-test-port-${port}.lock`);
const FRESH_MS = 10_000;     // a lock file without a readable id yet: being written right now when younger than this

function alive(pid) {
  try { process.kill(pid, 0); return true; } catch (e) { return e?.code === 'EPERM'; }
}

/** The process id holding the lock of `port`, or null when there is none (or it is stale). */
export function holder(port) {
  const p = lockPath(port);
  let text;
  try { text = readFileSync(p, 'utf8'); } catch { return null; }
  const pid = Number(text.trim().split(/\s+/)[0]);
  if (Number.isInteger(pid) && pid > 0) return alive(pid) ? pid : null;
  try { return Date.now() - statSync(p).mtimeMs < FRESH_MS ? -1 : null; } catch { return null; }
}

function tryCreate(port, label) {
  try {
    const fd = openSync(lockPath(port), 'wx');
    try { writeSync(fd, `${process.pid} ${label} ${new Date().toISOString()}\n`); } finally { closeSync(fd); }
    return true;
  } catch (e) {
    if (e?.code === 'EEXIST') return false;
    throw e;
  }
}

function release(ports) {
  for (const port of ports) {
    try {
      if (Number(readFileSync(lockPath(port), 'utf8').trim().split(/\s+/)[0]) === process.pid) rmSync(lockPath(port), { force: true });
    } catch { /* already gone */ }
  }
}

/** Take the lock of every port, in order. { ok: true, release } or { ok: false, port, pid } (nothing kept then). */
export function takePortLocks(ports, label) {
  const mine = [];
  for (const port of ports) {
    let got = tryCreate(port, label);
    if (!got && holder(port) === null) {
      // stale: its process is gone. Moved aside by an atomic rename (only one run can move it), then created again
      // with exclusive create (again only one winner); the loser sees the winner's live lock below.
      const aside = `${lockPath(port)}.stale-${process.pid}`;
      try { renameSync(lockPath(port), aside); rmSync(aside, { force: true }); } catch { /* another run moved it */ }
      got = tryCreate(port, label);
    }
    if (!got) {
      release(mine);
      return { ok: false, port, pid: holder(port) };
    }
    mine.push(port);
  }
  let done = false;
  return { ok: true, release: () => { if (!done) { done = true; release(mine); } } };
}

// ---------------------------------------------------------------- tests only (src/runLock.test.ts; web/src has no node types)
export const testKit = {
  pid: () => process.pid,
  /** The id of a node process that has already ended. */
  deadPid: () => Number(spawnSync(process.execPath, ['-e', 'process.stdout.write(String(process.pid))'], { encoding: 'utf8' }).stdout),
  read: (port) => { try { return readFileSync(lockPath(port), 'utf8'); } catch { return null; } },
  write: (port, text) => writeFileSync(lockPath(port), text),
  age: (port, ms) => { const t = new Date(Date.now() - ms); utimesSync(lockPath(port), t, t); },
  remove: (port) => rmSync(lockPath(port), { force: true }),
};
