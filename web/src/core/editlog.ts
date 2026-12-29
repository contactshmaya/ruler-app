// Edit log: every correction with a timestamp (D-52: the real quality measure; backlog H2: time per correction).
import type { Line } from './schema';

export type EditOp =
  | 'open' | 'drag' | 'snap' | 'split' | 'join' | 'add' | 'delete' | 'type' | 'undo' | 'redo' | 'reset'
  | 'quote' | 'check' | 'square' | 'behind' | 'finish' | 'sink' | 'size' | 'plinth' | 'gaps' | 'reopen' | 'appliances' | 'owner_check' | 'straighten' | 'floor' | 'seam' | 'nudge' | 'fill' | 'move' | 'opening' | 'row' | 'underside' | 'open_bay';

export interface EditEvent {
  t: string;                 // ISO time on the device
  k: string;                 // kitchen
  base: string;              // map the edit started from: hand | agent | best
  op: EditOp;
  seq: number;               // 1, 2, 3 … within this editor session
  dt_ms: number | null;      // time since the previous event in this session (the "time per correction")
  session_ms: number;        // time since the kitchen was opened
  target?: string[];         // line names or front ids
  moved_px?: Record<string, number>;     // per line: how far it moved (largest end move, px)
  before?: Record<string, Line>;
  after?: Record<string, Line>;
  detail?: Record<string, unknown>;
}

export class EditClock {
  private seq = 0;
  private last: number | null = null;
  constructor(private readonly started: number) {}
  stamp(nowMs: number): Pick<EditEvent, 't' | 'seq' | 'dt_ms' | 'session_ms'> {
    const dt = this.last === null ? null : nowMs - this.last;
    this.last = nowMs;
    this.seq += 1;
    return { t: new Date(nowMs).toISOString(), seq: this.seq, dt_ms: dt, session_ms: nowMs - this.started };
  }
}
