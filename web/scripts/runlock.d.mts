// Types for scripts/runlock.mjs (T-063 r2), so src/runLock.test.ts type-checks.
export declare function lockPath(port: number): string;
export declare function holder(port: number): number | null;
export declare function takePortLocks(ports: number[], label: string):
  { ok: true; release: () => void } | { ok: false; port: number; pid: number | null };
export declare const testKit: {
  pid(): number;
  deadPid(): number;
  read(port: number): string | null;
  write(port: number, text: string): void;
  age(port: number, ms: number): void;
  remove(port: number): void;
};
