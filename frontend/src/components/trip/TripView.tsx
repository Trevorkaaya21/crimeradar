// Trip in progress: progress, the level of the stretch you are on, danger alerts on the way, and turn-by-turn guidance,
// with the direction chip on the map.

import { useEffect, useRef, useState } from 'react';
import { formatDistance, formatDuration, fmt } from '../../lib/format';
import { useTripRunner, type TripPlan, type TripProgress } from '../../hooks/useTripRunner';
import type { DangerAlerts } from '../../lib/danger';
import { useApp } from '../../context';
import { Icon, LevelBadge, MODE_ICON } from '../ui';
import { kokoroStatus } from '../../lib/kokoro';
import { speak, type Speaking } from '../../lib/speech';
import type { RouteStep } from '../../lib/osrm';
import NavChip from './NavChip';
import { Floating } from '../ui';

/** Spoken directions, like a navigation app: early ("In 150 meters, turn left onto Pine Street") and at the turn. */
const EARLY_M = 150;
const NOW_M = 25;
const MUTE_KEY = 'crimeradar.trip.muted';
const said = (step: RouteStep, toName: string) => (step.type === 'arrive' ? `arrive at ${toName}` : step.instruction.replace(/^./, (c) => c.toLowerCase()));

function useSpokenDirections(plan: TripPlan, progress: TripProgress | null, muted: boolean) {
  const done = useRef(new Set<string>());
  // Only the trip's own line is stopped (never Juno's), and only when her voice is already there: directions never
  // start the voice download (up to 326 MB, which could run out a phone's memory or its data).
  const line = useRef<Speaking | null>(null);
  const say = (text: string) => { if (kokoroStatus() === 'ready') line.current = speak(text, { onEnd: () => { line.current = null; }, load: false }); };
  useEffect(() => { done.current = new Set(); }, [plan]);
  useEffect(() => () => { line.current?.cancel(); }, []);
  useEffect(() => { if (muted) line.current?.cancel(); }, [muted]);
  useEffect(() => {
    if (muted || !progress || progress.arrived || progress.waiting) return;
    const step = progress.nextStep;
    if (!step || step.type === 'depart') return;
    const id = `${step.at}`;
    const d = progress.distToNext;
    // A simulated trip runs fast: only the call at the turn, so the voice keeps up.
    if (!plan.simulate && d <= EARLY_M && d > NOW_M + 40 && !done.current.has(`${id}:early`)) {
      done.current.add(`${id}:early`);
      say(`In ${Math.round(d / 10) * 10} meters, ${said(step, plan.to.name)}.`);
    } else if (d <= NOW_M && !done.current.has(`${id}:now`)) {
      done.current.add(`${id}:now`);
      const text = said(step, plan.to.name);
      say(`${text.charAt(0).toUpperCase()}${text.slice(1)}.`);
    }
  }, [plan, progress, muted]);
  useEffect(() => {
    if (progress?.arrived && !done.current.has('arrived') && !muted) {
      done.current.add('arrived');
      say(`You have arrived at ${plan.to.name}.`);
    }
  }, [plan, progress?.arrived, muted]);
}

/** "10:42 PM": when you get there. */
const arrival = (secondsLeft: number) => new Date(Date.now() + secondsLeft * 1000).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });

const MODE_LABEL = { walk: 'Walk', bike: 'Bike', car: 'Drive' } as const;

export function TurnList({ plan, progress, limit = 6 }: { plan: TripPlan; progress: TripProgress | null; limit?: number }) {
  const d = progress?.d ?? 0;
  const upcoming = plan.steps.filter((s) => s.at > d + 8 && s.type !== 'depart').slice(0, limit);
  if (!upcoming.length) return null;
  return (
    <ol className="turns" aria-label="Next turns">
      {upcoming.map((s, i) => (
        <li key={`${s.at}-${i}`} className={i === 0 ? 'is-next' : ''}>
          <span>{s.instruction}</span>
          <small>{formatDistance(Math.max(0, s.at - d))}</small>
        </li>
      ))}
    </ol>
  );
}

export default function TripView({ plan, danger, onExit }: { plan: TripPlan; danger: DangerAlerts; onExit: () => void }) {
  const { ctrl } = useApp();
  const progress = useTripRunner(plan, danger);
  const [muted, setMuted] = useState(() => { try { return localStorage.getItem(MUTE_KEY) === '1'; } catch { return false; } });
  const toggleMute = () => {
    const m = !muted;
    setMuted(m);
    try { localStorage.setItem(MUTE_KEY, m ? '1' : '0'); } catch { /* private window */ }
  };
  useSpokenDirections(plan, progress, muted);
  const f = progress?.f ?? 0;
  useEffect(() => {
    // The route in the blue of a navigation app; survival guidance keeps its own green.
    // A thick line with no route labels (guide mode), as a navigation app draws the way.
    ctrl.drawRoutes([{ coords: plan.coords, role: 'best', duration: plan.duration }], 0, null, { guide: true, color: plan.survival ? undefined : '#0a84ff' });
    ctrl.setEndpoints(plan.from, plan.to, Boolean(plan.to.safe));
    return () => { ctrl.clearRoutes(); ctrl.setEndpoints(null, null); };
  }, [ctrl, plan]);
  const arrived = progress?.arrived ?? false;
  const next = progress?.nextStep ?? null;
  const thenStep = next ? plan.steps.find((s) => s.at > next.at + 1 && s.type !== 'depart') ?? null : null;
  const left = progress?.remainingS ?? plan.duration;
  return (
    <section aria-label="Trip in progress">
      {progress && (
        <NavChip muted={muted} onMute={toggleMute} info={{
          heading: progress.heading, remainingM: progress.remainingM, remainingS: progress.remainingS, toName: plan.to.name,
          nextStep: progress.nextStep, thenStep, distToNext: progress.distToNext, arrived, offRoute: progress.offRoute, safe: plan.to.safe,
        }} />
      )}
      {progress && !progress.following && !arrived && (
        <Floating>
          <button type="button" className="recenter-btn" onClick={() => ctrl.recenter()}><Icon name="locate" className="icon-sm" />Re-center</button>
        </Floating>
      )}

      {/* The trip card: arrival time, time and distance left, and End, like a navigation app. */}
      <div className="eta-card">
        <div className="eta-stats" aria-live="off">
          <div><b>{arrived ? 'Arrived' : arrival(left)}</b><small>{arrived ? plan.to.name : 'arrival'}</small></div>
          <div><b>{arrived ? '0' : Math.max(1, Math.round(left / 60))}</b><small>min</small></div>
          <div><b>{formatDistance(arrived ? 0 : progress?.remainingM ?? plan.distance)}</b><small>{plan.simulate ? 'simulated' : MODE_LABEL[plan.mode].toLowerCase()}</small></div>
        </div>
        {arrived
          ? <button className="eta-end is-done" type="button" onClick={onExit}><Icon name="check" className="icon-sm" />Done</button>
          : <button className="eta-end" type="button" onClick={onExit}>End</button>}
      </div>

      <div className="section">
        <div className="trip-card">
          <div>
            <div className="stat-label">{plan.simulate ? 'Simulated trip' : 'Trip in progress'}</div>
            <div className="trip-dest">To {plan.to.name}</div>
          </div>
          <div className="route-mid">
            <Icon name={MODE_ICON[plan.mode]} className="icon-sm" /> {MODE_LABEL[plan.mode]}
            <span>·</span>{formatDuration(plan.duration)}<span>·</span>{formatDistance(plan.distance)}
            {plan.level && plan.level !== 'unknown' && <LevelBadge level={plan.level} />}
          </div>
          <div className="progress" role="progressbar" aria-label="Trip progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(f * 100)}>
            <i style={{ width: `${Math.round(f * 100)}%` }} />
          </div>
          {progress && progress.level !== 'unknown' && (
            <div className="trip-now">
              <span>This stretch of the route</span>
              <LevelBadge level={progress.level} />
            </div>
          )}
          <span className="hint" style={{ margin: 0 }}>
            {arrived ? 'Arrived' : progress?.waiting ? 'Waiting for your location…' : `${formatDuration(left)} left · ${formatDistance(progress?.remainingM ?? plan.distance)}`}
          </span>
          <p className="hint" style={{ margin: 0 }}>
            {plan.simulate ? 'The trip plays at high speed so you can see where CrimeRadar warns you.'
              : 'CrimeRadar follows your location while you navigate and warns you before a high-risk block.'}
          </p>
        </div>
      </div>
      {!arrived && (
        <div className="section">
          <div className="section-title"><span>Turn by turn</span></div>
          <TurnList plan={plan} progress={progress} />
        </div>
      )}
      <div className="section">
        <div className="section-title"><span>Alerts on this trip</span></div>
        <ul className="trip-log" aria-live="polite">
          {!progress?.log.length ? (
            <li><Icon name="shield" className="icon-sm" />No alerts yet. You get a warning before a high-risk block.</li>
          ) : progress.log.map((a) => (
            <li key={a.id} className="is-alert"><Icon name="octagon" className="icon-sm" />
              <span><b>{a.area}</b> · {a.ahead ? 'warned before entering' : 'warned inside'} at {fmt.pct(a.progress)} of the trip</span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
