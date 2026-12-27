// A small drawing of a door style (generic, no catalogue): the homeowner sim and the carpenter's job setup (T-123).
import type { SimProfile } from '../core/sim';

export function DoorIcon({ profile, size = 1, className }: { profile: SimProfile; size?: number; className?: string }) {
  return (
    <svg viewBox="0 0 24 32" width={22 * size} height={30 * size} aria-hidden="true" className={className}>
      <rect x="1" y="1" width="22" height="30" rx="1.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
      {profile === 'frame' && <rect x="5" y="5" width="14" height="22" fill="none" stroke="currentColor" strokeWidth="1.2" />}
      {profile === 'groove' && [9, 16, 23].map((y) => <line key={y} x1="3" x2="21" y1={y} y2={y} stroke="currentColor" strokeWidth="1" />)}
      {profile === 'handleless' && <line x1="1" x2="23" y1="5" y2="5" stroke="currentColor" strokeWidth="2.4" />}
      {profile !== 'handleless' && <line x1="18" x2="18" y1="13" y2="19" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />}
    </svg>
  );
}
