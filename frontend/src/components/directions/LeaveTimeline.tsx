// Leave-at timeline: how crime exposure on each route changes if you leave later, from
// POST /api/routes/timeline (every 30 minutes over the next 6 hours). A small chart plus a slider; the
// chosen time can be applied as the departure.

import { useEffect, useMemo, useState } from 'react';
import { api, errorMessage, type Mode, type Preference, type Timeline } from '../../api';
import { isAbort } from '../../lib/format';
import type { LatLng } from '../../lib/geo';
import { Icon } from '../ui';

interface Props {
  trip: { from: LatLng; to: LatLng; mode: Mode; leaveAt: string; preference: Preference };
  /** Minutes of the selected route card, to highlight the matching line. */
  selectedMinutes: number | null;
  /** The id of the selected route card (R1, R2…): the timeline returns the same routes and ids. */
  selectedId?: string | null;
  currentLeaveAt: string;
  onPick: (iso: string) => void;
}

const W = 320;
const H = 120;
const PAD = { l: 8, r: 8, t: 10, b: 22 };

export default function LeaveTimeline({ trip, selectedMinutes, selectedId, currentLeaveAt, onPick }: Props) {
  const [data, setData] = useState<Timeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [idx, setIdx] = useState(0);
  // The preference changes which routes are offered, so it is part of the key (the chart went stale without it).
  const key = `${trip.from.lat},${trip.from.lng}|${trip.to.lat},${trip.to.lng}|${trip.mode}|${trip.leaveAt}|${trip.preference}`;

  useEffect(() => {
    const c = new AbortController();
    setLoading(true);
    setError(null);
    api.timeline({ ...trip, lens: 'walk', hours: 6, stepMinutes: 30 }, c.signal)
      .then((t) => { setData(t); setIdx(0); setLoading(false); })
      .catch((e) => { if (!isAbort(e) && !c.signal.aborted) { setError(errorMessage(e, 'the leave-at timeline')); setLoading(false); } });
    return () => c.abort();
  }, [key]);

  // The timeline returns the same routes with the same ids as the cards: match by id. Minutes only as a fallback
  // (two routes with the same minutes used to light up the wrong line).
  const main = useMemo(() => {
    if (!data?.routes.length) return -1;
    const byId = selectedId ? data.routes.findIndex((r) => r.id === selectedId) : -1;
    if (byId >= 0) return byId;
    if (selectedMinutes == null) return 0;
    let best = 0;
    data.routes.forEach((r, i) => { if (Math.abs(r.minutes - selectedMinutes) < Math.abs(data.routes[best].minutes - selectedMinutes)) best = i; });
    return best;
  }, [data, selectedMinutes, selectedId]);

  if (error) return <p className="form-error">{error}</p>;
  if (!data || main < 0) return loading ? <div className="skeleton skeleton-sm" aria-hidden="true" /> : null;

  const points = data.routes[main].points;
  const all = data.routes.flatMap((r) => r.points.map((p) => p.exposure ?? 0));
  const top = Math.max(1e-6, ...all);
  const bottom = Math.min(...all);
  const pad = (top - bottom) * 0.12 || top * 0.1;
  const max = top + pad;
  const min = Math.max(0, bottom - pad);
  const n = points.length;
  const x = (i: number) => PAD.l + (i * (W - PAD.l - PAD.r)) / Math.max(1, n - 1);
  const y = (v: number) => PAD.t + (1 - (v - min) / (max - min || 1)) * (H - PAD.t - PAD.b);
  const path = (pts: Timeline['routes'][number]['points']) => pts.map((p, i) => (p.exposure == null ? null : `${x(i).toFixed(1)},${y(p.exposure).toFixed(1)}`))
    .filter(Boolean).join(' ');
  const pick = points[Math.min(idx, n - 1)];
  const first = points[0]?.exposure;
  const delta = pick.exposure != null && first ? Math.round(100 * (pick.exposure - first) / first) : null;
  const quietest = points.reduce((b, p, i) => (p.exposure != null && (points[b].exposure == null || p.exposure < points[b].exposure!) ? i : b), 0);

  return (
    <div className="leave-timeline">
      <div className="section-title"><span>Leave later?</span><small>exposure by departure time{loading ? ' · updating…' : ''}</small></div>
      <svg viewBox={`0 0 ${W} ${H}`} className="tl-chart" role="img"
        aria-label={`Crime exposure for departures from ${points[0]?.label} to ${points[n - 1]?.label}. Quietest: ${points[quietest]?.label}.`}>
        <line x1={PAD.l} x2={W - PAD.r} y1={H - PAD.b} y2={H - PAD.b} className="tl-axis" />
        {data.routes.map((r, i) => i !== main && <polyline key={r.index} points={path(r.points)} className="tl-line tl-other" />)}
        <polyline points={path(points)} className="tl-line tl-main" />
        {points.map((p, i) => p.exposure != null && (
          <circle key={p.leaveAt} cx={x(i)} cy={y(p.exposure)} r={i === idx ? 5 : 3} className={`tl-dot${i === idx ? ' is-on' : ''}${i === quietest ? ' is-quiet' : ''}`}
            onClick={() => setIdx(i)}><title>{`${p.label}: exposure ${p.exposure.toFixed(1)}`}</title></circle>
        ))}
        {[0, Math.floor((n - 1) / 2), n - 1].map((i) => points[i] && (
          <text key={i} x={x(i)} y={H - 6} className="tl-label" textAnchor={i === 0 ? 'start' : i === n - 1 ? 'end' : 'middle'}>{points[i].label}</text>
        ))}
      </svg>
      <input type="range" min={0} max={n - 1} step={1} value={idx} onChange={(e) => setIdx(Number(e.target.value))}
        aria-label="Departure time" aria-valuetext={pick.label} />
      <div className="tl-pick">
        <span>
          Leave at <b>{pick.label}</b>: {pick.exposure == null ? 'not scored' : <>exposure {pick.exposure.toFixed(1)}{delta != null && idx > 0 ? ` (${delta > 0 ? '+' : ''}${delta}% vs ${points[0].label})` : ''}</>}
          {idx === quietest && ' · quietest in the next 6 h'}
        </span>
        {idx > 0 && pick.leaveAt !== currentLeaveAt && (
          <button className="btn btn-secondary btn-sm" type="button" onClick={() => onPick(pick.leaveAt)}><Icon name="clock" className="icon-sm" />Use this time</button>
        )}
      </div>
      <p className="hint">Bold line: the route option closest to {data.routes[main].minutes} min. Faint lines: other options the router found. Lower is better.</p>
    </div>
  );
}
