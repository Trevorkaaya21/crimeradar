// The CrimeRadar mark: a spruce tile with cream radar rings and compass ticks, a honey sweep and one vermilion blip.
// Colors come from CSS (styles/theme.css). The gradient id is unique, so many marks can sit on one page.

import { useId } from 'react';

export default function RadarMark({ size = 32, className = '' }: { size?: number; className?: string }) {
  const id = useId().replace(/:/g, '');
  return (
    <svg className={`rm ${className}`.trim()} width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id={`${id}-sw`} gradientUnits="userSpaceOnUse" x1="32" y1="0" x2="12" y2="0">
          <stop offset="0" stopColor="#f2c767" stopOpacity=".9" />
          <stop offset="1" stopColor="#f2c767" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect className="rm-tile" x="1" y="1" width="62" height="62" rx="15" />
      <circle className="rm-ring" cx="32" cy="32" r="21" />
      <circle className="rm-ring" cx="32" cy="32" r="11" />
      <path className="rm-tick" d="M32 7.5v4M32 52.5v4M7.5 32h4M52.5 32h4" />
      <g className="rm-sweep">
        <path d="M32 32 L13.8 21.5 A21 21 0 0 1 32 11 Z" fill={`url(#${id}-sw)`} />
        <path className="rm-edge" d="M32 32 V11" />
      </g>
      <circle className="rm-halo" cx="44" cy="22" r="6.5" />
      <circle className="rm-blip" cx="44" cy="22" r="3" />
      <circle className="rm-hub" cx="32" cy="32" r="2.2" />
    </svg>
  );
}