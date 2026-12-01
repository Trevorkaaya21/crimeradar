// The turn banner at the top of the map while you navigate, like Apple Maps: a big arrow for the next maneuver, the
// distance to it in large type, what to do ("Turn left onto Pine Street"), and the maneuver after it ("Then ↱").
// Survival guidance uses the same banner in green.

import { useEffect, useState, type ReactElement } from 'react';
import { useApp } from '../../context';
import { formatDistance, formatDuration, walkSeconds } from '../../lib/format';
import { compassWord } from '../../lib/geo';
import type { RouteStep } from '../../lib/osrm';
import { glyphFor, type Glyph } from '../../lib/turns';

export { glyphFor };
export type { Glyph };
import { Floating, Icon } from '../ui';

export function useMapBearing(): number {
  const { ctrl } = useApp();
  const [b, setB] = useState(() => ctrl.map.getBearing());
  useEffect(() => {
    const on = () => setB(ctrl.map.getBearing());
    ctrl.map.on('rotate', on);
    return () => { ctrl.map.off('rotate', on); };
  }, [ctrl]);
  return b;
}

/** Maneuver arrows, drawn for a right turn; left turns are mirrored. */
export function TurnGlyph({ glyph, left, className }: { glyph: Glyph; left?: boolean; className?: string }) {
  const paths: Record<Glyph, ReactElement> = {
    straight: <><path d="M12 21V4" /><path d="M6 10l6-6 6 6" /></>,
    turn: <><path d="M7 21v-8a4 4 0 0 1 4-4h9" /><path d="M15 4l5 5-5 5" /></>,
    slight: <><path d="M8 21v-5.5a3 3 0 0 1 .9-2.1L17 5.3" /><path d="M10.5 5H17v6.5" /></>,
    sharp: <><path d="M7 3v8a4 4 0 0 0 1.2 2.8L15 20.6" /><path d="M8.6 20.8H15v-6.4" /></>,
    uturn: <><path d="M16 21V9a5 5 0 0 0-10 0v6" /><path d="M2 11l4 4 4-4" /></>,
    arrive: <><path d="M12 21s-6.5-5.6-6.5-10.5a6.5 6.5 0 0 1 13 0C18.5 15.4 12 21 12 21z" /><circle cx="12" cy="10.5" r="2.3" /></>,
    off: <><path d="M12 3l9.5 17h-19z" /><path d="M12 10v4.5M12 17.4v.1" /></>,
  };
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2.4"
      strokeLinecap="round" strokeLinejoin="round" style={left ? { transform: 'scaleX(-1)' } : undefined}>
      {paths[glyph]}
    </svg>
  );
}

export interface NavInfo {
  heading: number;
  remainingM: number;
  remainingS?: number;
  toName: string;
  nextStep: RouteStep | null;
  /** The maneuver after the next one ("Then…"). */
  thenStep?: RouteStep | null;
  distToNext: number;
  arrived: boolean;
  offRoute?: boolean;
  safe?: boolean;
  /** Before the trip starts: "Route ready" instead of live progress. */
  preview?: boolean;
}

export default function NavChip({ info, survival, muted, onMute }: { info: NavInfo; survival?: boolean; muted?: boolean; onMute?: () => void }) {
  const mapBearing = useMapBearing();
  const seconds = info.remainingS ?? walkSeconds(info.remainingM);
  const cls = `nav-chip mx${survival ? ' is-survival' : ''}${info.offRoute ? ' is-off' : ''}${info.arrived ? ' is-arrived' : ''}`;
  const mute = onMute && (
    <button type="button" className="mx-mute" onClick={onMute} aria-pressed={muted} aria-label={muted ? 'Turn spoken directions on' : 'Mute spoken directions'}>
      <Icon name={muted ? 'mute' : 'volume'} className="icon-sm" />
    </button>
  );

  if (info.arrived) {
    return (
      <Floating>
        <div className={cls} role="status" aria-live="polite">
          <div className="mx-main">
            <span className="mx-glyph"><TurnGlyph glyph="arrive" /></span>
            <div className="mx-text"><b className="mx-dist">You have arrived</b>
              <span className="mx-what">{info.toName}. {info.safe ? 'Stay here and follow official instructions.' : 'Trip complete.'}</span></div>
          </div>
        </div>
      </Floating>
    );
  }

  if (info.offRoute) {
    return (
      <Floating>
        <div className={cls} role="status" aria-live="polite">
          <div className="mx-main">
            <span className="mx-glyph" style={{ transform: `rotate(${info.heading - mapBearing}deg)` }}><TurnGlyph glyph="straight" /></span>
            <div className="mx-text"><b className="mx-dist">Off the route</b><span className="mx-what">Head back to the {survival ? 'green' : 'blue'} line</span></div>
            {mute}
          </div>
        </div>
      </Floating>
    );
  }

  const next = info.nextStep && info.nextStep.type !== 'depart' ? info.nextStep : null;
  const { glyph, left } = glyphFor(next);
  const what = !next ? `Continue ${compassWord(info.heading)} to ${info.toName}`
    : next.type === 'arrive' ? `Arrive at ${info.toName}` : next.instruction;
  const then = info.thenStep && info.thenStep.type !== 'depart' ? info.thenStep : null;
  const thenGlyph = glyphFor(then);
  return (
    <Floating>
      <div className={cls} role="status" aria-live="polite">
        <div className="mx-main">
          <span className="mx-glyph"><TurnGlyph glyph={glyph} left={left} /></span>
          <div className="mx-text">
            <b className="mx-dist">{formatDistance(next ? info.distToNext : info.remainingM)}</b>
            <span className="mx-what">{what}</span>
          </div>
          {mute}
        </div>
        {then && (
          <div className="mx-then">
            <span>Then</span>
            <TurnGlyph glyph={thenGlyph.glyph} left={thenGlyph.left} className="mx-then-ico" />
            <span className="mx-then-what">{then.type === 'arrive' ? `Arrive at ${info.toName}` : then.instruction}</span>
          </div>
        )}
        {survival && <div className="mx-then"><span>{formatDistance(info.remainingM)} · {formatDuration(seconds)} to {info.toName}</span></div>}
      </div>
    </Floating>
  );
}
