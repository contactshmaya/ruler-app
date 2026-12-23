// The end of the carpenter's own email login: set the protected screens' code (twice) when this login has none.
// This is the only place a first code is set; "later" keeps the protected screens locked until the next login.
import { useEffect, useState } from 'react';
import { quoteBackend } from './deps';
import Gate from './Gate';
import './quote.css';

export default function CodeSetup({ onDone }: { onDone: () => void }) {
  const [need, setNeed] = useState<boolean | null>(null);
  // T-056: the account's code is on the engine: a carpenter who set one (on any device) is not asked again. Can't be
  // read (login refused): nothing asked now; the protected screens ask for the login when opened.
  useEffect(() => { void quoteBackend.hasPin().then((h) => { if (h) onDone(); else setNeed(true); }, onDone); }, []);
  if (!need) return <div className="content"><span className="spin" /></div>;
  return <><div className="content" /><Gate mode="pin" fresh onOpen={onDone} onCancel={onDone} /></>;
}
