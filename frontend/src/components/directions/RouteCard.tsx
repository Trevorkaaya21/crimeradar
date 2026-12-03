// One route option from POST /api/routes: the score ring, the level, the minutes and the extra minutes, the tags, the reports along it
// (`evidence`) and a "Why?" with the API's explanation and the route's own numbers. Go, Preview and Simulate are one bar under the cards.
// Only the route you chose is open: the other routes stay short (a ring, a time and a level).

import { useState } from 'react';
import type { RouteLevel, RouteOption, TripPlan } from '../../api';
import { formatDistance } from '../../lib/format';
import { LEVEL_COLOR, ROLE_COLOR, ROLE_LABEL } from '../../lib/map/style';
import { Icon, LEVEL_WORD, LevelBadge, Ring } from '../ui';

interface Props {
  route: RouteOption;
  plan: TripPlan;
  selected: boolean;
  onSelect: () => void;
}

const titleCase = (s: string) => s.toLowerCase().replace(/(^|\s)\S/g, (c) => c.toUpperCase());

/** The level of a route: a badge, or "Not scored" when most of the route is outside the data grid. */
export function RouteLevelBadge({ level }: { level: RouteLevel }) {
  return level === 'unknown' ? <span className="level level-none"><Icon name="info" className="icon-sm" />Not scored</span> : <LevelBadge level={level} />;
}

export function EvidenceLine({ evidence, what = 'walker crimes' }: { evidence: RouteOption['evidence']; what?: string }) {
  if (!evidence) return null;
  const top = evidence.topOffenses.map((o) => `${titleCase(o.offense)} ${o.count}`).join(', ');
  return (
    <p className="evidence">
      <Icon name="history" className="icon-sm" />
      <span>
        <b>{evidence.incidents}</b> {what} reported within {evidence.radiusM} m ({evidence.window}){top ? `: ${top}` : '.'}
      </span>
    </p>
  );
}

export default function RouteCard({ route: r, plan, selected, onSelect }: Props) {
  const [why, setWhy] = useState(false);
  const color = ROLE_COLOR[r.role];
  const vs = r.exposureVsFastestPercent;
  const vsText = r.id === plan.fastestId ? 'the fastest route'
    : vs === null ? 'exposure not compared'
      : vs < 0 ? `${-vs}% less crime exposure than the fastest`
        : vs > 0 ? `${vs}% more crime exposure than the fastest` : 'same crime exposure as the fastest';
  // Live reports near the route, the ones on the way first (one at the start or the destination cannot be avoided).
  const liveNear = [...(r.live ?? [])].sort((a, b) => Number(a.atEnd) - Number(b.atEnd));
  const levelWord = r.level === 'unknown' ? 'not scored' : `${LEVEL_WORD[r.level].toLowerCase()} risk`;
  return (
    <div className={`route-card role-${r.role}`} role="button" tabIndex={0} aria-pressed={selected}
      style={{ '--route-color': color } as React.CSSProperties}
      aria-label={`Route ${r.id}, ${ROLE_LABEL[r.role]}: ${r.minutes} minutes, ${levelWord}${r.score != null ? `, score ${r.score} of 100` : ''}`}
      onClick={onSelect}
      onKeyDown={(e) => { if ((e.key === 'Enter' || e.key === ' ') && e.target === e.currentTarget) { e.preventDefault(); onSelect(); } }}>
      {r.tags.length > 0 && (
        <div className="route-tags">
          {r.tags.map((t, i) => <span key={t} className={i === 0 ? `tag tag-role tag-${r.role}` : t === 'Over your time limit' || t === 'Live report on the way' ? 'tag tag-warn' : 'tag tag-plain'}>{t}</span>)}
        </div>
      )}
      <div className="route-top">
        {/* The ring shows the score, so it has the color of the level (the same as the badge). The role of the route is the stripe, the chip and the tag. */}
        <Ring value={r.score ?? 0} text={r.score == null ? '–' : undefined} size={56} stroke={6} color={r.level === 'unknown' ? 'var(--text-3)' : LEVEL_COLOR[r.level]} />
        <div className="route-head">
          <div className="route-name"><span className="route-id">{r.id}</span><span>{formatDistance(r.distanceKm * 1000)}</span></div>
          <div className="route-mid"><RouteLevelBadge level={r.level} /></div>
        </div>
        <div className="route-time">
          <b>{r.minutes} min</b>
          <span>{r.extraMinutes > 0 ? `+${r.extraMinutes} min · ` : ''}arrive {r.arriveAt}</span>
        </div>
      </div>
      {liveNear.length > 0 && (
        <p className="route-live" role="note">
          <Icon name="alert" className="icon-sm" />
          <span><b>{liveNear[0].label}</b> {liveNear[0].source === 'report' ? 'reported' : 'on a 911 call'} {liveNear[0].minutesAgo < 2 ? 'just now' : `${liveNear[0].minutesAgo} min ago`}, {liveNear[0].atEnd ? 'near where you start or arrive' : `${liveNear[0].distanceM} m from this route`}{liveNear.length > 1 ? ` (+${liveNear.length - 1} more)` : ''}.</span>
        </p>
      )}
      <div className="route-more" inert={!selected}>
        <div className="route-more-in">
          <div className="route-mid">
            <span>Score <span className="score">{r.score ?? '–'}</span>/100 · {vsText}</span>
          </div>
          <EvidenceLine evidence={r.evidence} />
          <div className="row-between">
            <button className="why-btn" type="button" aria-expanded={why} onClick={(e) => { e.stopPropagation(); setWhy(!why); }}>
              <Icon name="info" className="icon-sm" /><span>{why ? 'Hide' : 'Why?'}</span>
            </button>
            <span className="hint" style={{ margin: 0 }}>
              {r.hotspots.length ? `${r.hotspots.length >= 8 ? '8+' : r.hotspots.length} high block${r.hotspots.length > 1 ? 's' : ''} on the way` : 'No high blocks on the way'}
            </span>
          </div>
          {why && (
            <div className="why" onClick={(e) => e.stopPropagation()}>
              <div>
                <h4>The recommendation</h4>
                {plan.explanation}
              </div>
              <div>
                <h4>This route</h4>
                <ul className="why-list">
                  <li>{r.minutes} min, {r.extraMinutes > 0 ? `${r.extraMinutes} min more than the fastest` : 'no extra time'}{plan.maximumAllowedMinutes != null ? `; your time limit is ${plan.maximumAllowedMinutes} min` : ''}{r.withinLimit ? '.' : ' (over the limit).'}</li>
                  <li>Crime exposure {r.exposure != null ? r.exposure.toFixed(1) : 'not scored'}{r.exposure != null ? ', counted block by block at the time you reach each one' : ': most of the route is outside the data grid'}.</li>
                  {r.source === 'valhalla-safer' && <li>Built to avoid the riskiest blocks of the fastest route.</li>}
                  <li>{Math.round(r.matched * 100)}% of the route lies on the scored grid.</li>
                </ul>
              </div>
              {r.steps.length > 0 && (
                <details className="steps">
                  <summary>Turn by turn ({r.steps.length} steps)</summary>
                  <ol>{r.steps.map((s, i) => <li key={i}>{s.instruction}{s.distanceM ? <small> · {formatDistance(s.distanceM)}</small> : null}</li>)}</ol>
                </details>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
