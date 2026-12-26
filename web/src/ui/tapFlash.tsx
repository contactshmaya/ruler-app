// T-121: the swatch tap flash for React screens (timing and targets in core/tapFlash.ts). The overlay is an SVG over the
// picture in image px (viewBox = the image size, meet = the picture's object-fit: contain); the editor canvas draws
// its own (draw.ts `flash`). Selection amber = the design base token --c-select (ds.css #F5B800).
import { useEffect, useRef, useState } from 'react';
import { createTapFlash, quadPoints } from '../core/tapFlash';
import type { Pt } from '../core/schema';
import { reducedMotion } from '../adapters/motion';

export function useTapFlash() {
  const [flashing, setFlashing] = useState<string | null>(null);
  const runner = useRef<ReturnType<typeof createTapFlash> | null>(null);
  if (!runner.current) {
    runner.current = createTapFlash({ after: (ms, fn) => setTimeout(fn, ms), cancel: (h) => clearTimeout(h as ReturnType<typeof setTimeout>) }, setFlashing);
  }
  useEffect(() => () => runner.current?.dispose(), []);
  const [still] = useState(reducedMotion);
  return { flashing, still, tap: runner.current.tap };
}

/** The amber flash over a picture. `still` (reduced motion): an outline only, no animation. */
export function FlashOverlay({ quads, width, height, still, style, className }: {
  quads: Pt[][]; width: number; height: number; still: boolean; style?: React.CSSProperties; className?: string;
}) {
  if (!quads.length || !(width > 0) || !(height > 0)) return null;
  return (
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMidYMid meet" aria-hidden="true" data-testid="tap-flash"
      data-still={still ? 'true' : undefined} className={`tap-flash${still ? ' still' : ''}${className ? ` ${className}` : ''}`} style={style}>
      {/* r2 (owner's eye, option c): an opaque white layer under each flashed front only, so the light amber fill reads
          the same pale amber over a light Before, a dark After or the editor's preview colour; none when still */}
      {!still && quads.map((q, i) => <polygon key={`u${i}`} className="under" points={quadPoints(q)} />)}
      {quads.map((q, i) => <polygon key={`m${i}`} className="mark" points={quadPoints(q)} vectorEffect="non-scaling-stroke" />)}
    </svg>
  );
}
