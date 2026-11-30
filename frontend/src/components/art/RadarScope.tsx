// A radar scope drawn with CSS: rings, a turning sweep, and a few blips that flash when the sweep passes them.
// It decorates the loading screen, so screen readers skip it. Styles: styles/theme.css (.scope).

import type { CSSProperties } from 'react';

/** Where the blips sit: the angle in degrees (clockwise from the top) and how far from the middle (0 to 1). */
const BLIPS = [
  { angle: 52, radius: 0.62 },
  { angle: 171, radius: 0.36 },
  { angle: 249, radius: 0.74 },
  { angle: 318, radius: 0.5 },
];

export default function RadarScope({ className = '' }: { className?: string }) {
  return (
    <div className={`scope ${className}`.trim()} aria-hidden="true">
      <i className="scope-sweep" />
      {BLIPS.map((b) => {
        const rad = (b.angle * Math.PI) / 180;
        // --f is how far round the circle the blip is, so it flashes at the moment the sweep reaches it.
        const style = {
          left: `${50 + 50 * b.radius * Math.sin(rad)}%`,
          top: `${50 - 50 * b.radius * Math.cos(rad)}%`,
          '--f': b.angle / 360,
        } as CSSProperties;
        return <b key={b.angle} className="scope-blip" style={style} />;
      })}
    </div>
  );
}
