// Juno: a friendly humanoid robot, drawn in SVG so it stays sharp at every size. The look of each state is in
// styles/companion.css (blinking eyes, a talking mouth, a tilted head while she listens, a breathing chest).

import { useId } from 'react';

export type JunoUi = 'idle' | 'listening' | 'thinking' | 'speaking' | 'breathing';

interface Props {
  state: JunoUi;
  /** Worried while the person seems upset: softer eyes. Juno herself stays calm. */
  worried?: boolean;
  /** Wave hello (the right arm). */
  wave?: boolean;
  className?: string;
}

export default function JunoAvatar({ state, worried = false, wave = false, className = '' }: Props) {
  const id = useId().replace(/:/g, '');
  const shell = `${id}-shell`;
  const visor = `${id}-visor`;
  const aura = `${id}-aura`;
  const glow = `${id}-glow`;
  return (
    <svg className={`juno-bot ${className}`.trim()} viewBox="0 0 200 232" role="img" aria-label="Juno, a friendly robot" data-state={state} data-worried={worried || undefined}>
      <defs>
        <radialGradient id={aura} cx="50%" cy="46%" r="52%">
          <stop offset="0" stopColor="#f4c95d" stopOpacity=".26" />
          <stop offset="1" stopColor="#f4c95d" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={shell} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fffaf0" />
          <stop offset="1" stopColor="#ebdcc0" />
        </linearGradient>
        <linearGradient id={visor} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#2a6b55" />
          <stop offset="1" stopColor="#10382b" />
        </linearGradient>
        <filter id={glow} x="-40%" y="-40%" width="180%" height="180%">
          <feGaussianBlur stdDeviation="1.8" result="b" />
          <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
        </filter>
      </defs>

      <circle className="bot-aura" cx="100" cy="120" r="94" fill={`url(#${aura})`} />

      <g className="bot-body">
        {/* arms */}
        <rect className="bot-arm-l" x="26" y="170" width="21" height="72" rx="10.5" fill={`url(#${shell})`} stroke="#d2c1a1" strokeWidth="1.5" />
        <rect className={`bot-arm-r${wave ? ' is-waving' : ''}`} x="153" y="170" width="21" height="72" rx="10.5" fill={`url(#${shell})`} stroke="#d2c1a1" strokeWidth="1.5" />
        {/* torso with the chest light */}
        <path d="M40 236 C40 186 64 160 100 160 C136 160 160 186 160 236 Z" fill={`url(#${shell})`} stroke="#d2c1a1" strokeWidth="1.5" />
        <circle cx="100" cy="199" r="17" fill="#10382b" />
        <circle className="bot-chest" cx="100" cy="199" r="12" fill="none" stroke="#f4c95d" strokeWidth="3" />
        <circle cx="100" cy="199" r="4" fill="#f4c95d" />
        {/* neck */}
        <rect x="87" y="138" width="26" height="26" rx="9" fill="#d8c9ab" />

        <g className="bot-head">
          {/* antenna */}
          <line x1="100" y1="36" x2="100" y2="17" stroke="#d2c1a1" strokeWidth="4" strokeLinecap="round" />
          <circle className="bot-antenna" cx="100" cy="13" r="6.5" fill="#f4c95d" />
          {/* ears */}
          <circle cx="37" cy="88" r="12" fill={`url(#${shell})`} stroke="#d2c1a1" strokeWidth="1.5" />
          <circle cx="163" cy="88" r="12" fill={`url(#${shell})`} stroke="#d2c1a1" strokeWidth="1.5" />
          <circle className="bot-ear" cx="37" cy="88" r="5" fill="#f4c95d" />
          <circle className="bot-ear" cx="163" cy="88" r="5" fill="#f4c95d" />
          {/* head and the dark face screen */}
          <rect x="42" y="34" width="116" height="110" rx="40" fill={`url(#${shell})`} stroke="#d2c1a1" strokeWidth="1.5" />
          <rect x="54" y="52" width="92" height="68" rx="27" fill={`url(#${visor})`} />
          <path d="M66 60 Q100 52 134 60" fill="none" stroke="#ffffff" strokeOpacity=".16" strokeWidth="3" strokeLinecap="round" />
          {/* eyes */}
          <g className="bot-eyes" filter={`url(#${glow})`}>
            <ellipse className="bot-eye bot-eye-l" cx="80" cy="83" rx="9" ry="11" fill="#f4c95d" />
            <ellipse className="bot-eye bot-eye-r" cx="120" cy="83" rx="9" ry="11" fill="#f4c95d" />
          </g>
          {/* mouth: a smile at rest, a moving bar when she talks */}
          <path className="bot-smile" d="M85 104 Q100 115 115 104" fill="none" stroke="#f4c95d" strokeWidth="3.5" strokeLinecap="round" />
          <g className="bot-mouth" fill="#f4c95d">
            {[0, 1, 2, 3, 4].map((i) => (
              <rect key={i} className="bot-bar" style={{ ['--i' as string]: i }} x={81 + i * 9.5} y="99" width="5.5" height="14" rx="2.75" />
            ))}
          </g>
        </g>
      </g>
    </svg>
  );
}
