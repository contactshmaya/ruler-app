// The end of the carpenter's own email login: set the protected screens' code (twice) when this login has none.
// This is the only place a first code is set; "later" keeps the protected screens locked until the next login.
import { useEffect, useState } from 'react';
import { quoteBackend } from './deps';
import Gate from './Gate';
import './quote.css';

export default function CodeSetup({ onDone }: { onDone: () => void }) {
  const [need, setNeed] = useState<boolean | null>(null);
  useEffect(() => { void quoteBackend.hasPin().then((h) => { if (h) onDone(); else setNeed(true); }); }, []);
  if (!need) return <div className="content"><span className="spin" /></div>;
  return <><div className="content" /><Gate mode="pin" fresh onOpen={onDone} onCancel={onDone} /></>;
}
