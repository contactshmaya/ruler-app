// T-045 (Vera): the e2e run's ports must be really free before anything starts. A port counts as taken when anything
// accepts a connection on it (127.0.0.1 or ::1), or when it can't be bound on 127.0.0.1 or 0.0.0.0. Checking only one
// bind address is not enough on Windows: a server on 0.0.0.0 still lets 127.0.0.1 bind, and the tests then talk to it.
import { connect, createServer } from 'node:net';

/** Does anything answer a TCP connection on host:port (within `ms`)? */
export function answers(port, host = '127.0.0.1', ms = 500) {
  return new Promise((ok) => {
    const s = connect({ port, host });
    const done = (v) => { s.destroy(); ok(v); };
    s.setTimeout(ms, () => done(false));
    s.once('connect', () => done(true));
    s.once('error', () => done(false));
  });
}

/** Can this process bind host:port? (an address the machine doesn't have, e.g. no IPv6, counts as free) */
export function bindable(port, host) {
  return new Promise((ok) => {
    const s = createServer();
    s.once('error', (e) => ok(!(e && (e.code === 'EADDRINUSE' || e.code === 'EACCES'))));
    s.once('listening', () => s.close(() => ok(true)));
    s.listen({ port, host, exclusive: true });
  });
}

/** Why `port` is taken ('answers' / 'in use'), or null when it is free. */
export async function portTaken(port) {
  if (await answers(port, '127.0.0.1') || await answers(port, '::1')) return 'answers';
  for (const host of ['127.0.0.1', '0.0.0.0']) if (!await bindable(port, host)) return 'in use';
  return null;
}

/** The taken ports of `named` ({ engine: 8811, app: 8812 }), each with its name and reason; [] when all are free. */
export async function takenPorts(named) {
  const out = [];
  for (const [name, port] of Object.entries(named)) {
    const why = await portTaken(port);
    if (why) out.push({ name, port, why });
  }
  return out;
}

/** Tests only: hold a free port on `host` (something listening and answering) until `close()`. */
export function holdPort(host) {
  return new Promise((ok, no) => {
    const s = createServer((c) => c.end());
    s.once('error', no);
    s.listen({ port: 0, host }, () => ok({ port: s.address().port, close: () => new Promise((r) => s.close(() => r(undefined))) }));
  });
}
