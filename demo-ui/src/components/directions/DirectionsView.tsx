// Directions: From and To with place search, walk or bike, leave now or at a time, and a preference.
// POST /api/routes returns up to 3 routes scored for the time you travel; they are drawn green / orange /
// red with R1-R3 pills and level stripes, with route cards, the recommendation's reason, a better time to
// leave, data notes and the leave-at timeline (POST /api/routes/timeline).

import { useEffect, useRef, useState } from 'react';
import { api, errorMessage, type Mode, type Preference, type TripPlan } from '../../api';
import { useApp } from '../../context';
import { isDarkHour, leaveAtIso, nextQuarter, timeOfIso } from '../../lib/clock';
import { isAbort, isPhone } from '../../lib/format';
import { distM, inSeattle, type LatLng } from '../../lib/geo';
import { ROLE_COLOR, SEGMENT_COLOR } from '../../lib/map/style';
import type { Place } from '../../lib/places';
import { loadHeatmap } from '../explore/ExploreView';
import { Floating, Icon, MODE_ICON } from '../ui';
import LeaveTimeline from './LeaveTimeline';
import PlaceBox, { type Section } from './PlaceBox';
import RouteCard from './RouteCard';

export interface DirState { from: Place | null; to: Place | null; mode: Mode; when: { now: boolean; time: string }; preference: Preference }
export const initialDir = (): DirState => ({ from: null, to: null, mode: 'walk', when: { now: true, time: nextQuarter() }, preference: 'balanced' });

const MODE_VERB: Record<Mode, string> = { walk: 'walking', bike: 'cycling' };
const PREFS: { key: Preference; label: string; hint: string }[] = [
  { key: 'fastest', label: 'Fastest', hint: 'no detours' },
  { key: 'balanced', label: 'Balanced', hint: 'small detours' },
  { key: 'safer', label: 'Safer', hint: 'longer detours' },
];

type Phase = { kind: 'empty' } | { kind: 'loading' } | { kind: 'same' } | { kind: 'outside' } | { kind: 'error'; message: string } | { kind: 'ready'; plan: TripPlan };

interface Props {
  dir: DirState;
  setDir: (fn: (d: DirState) => DirState) => void;
  focusTo: number;
}

/** "Popular places" and the two actions, shared by every place box. */
export function useSuggestions() {
  const { landmarks, location } = useApp();
  return (q: string, forFrom: boolean): Section[] => {
    const ql = q.toLowerCase();
    const marks: Place[] = landmarks.map((l) => ({ name: l.name, detail: l.category ?? 'Landmark', lat: l.lat, lng: l.lng, kind: 'landmark' }));
    if (!q) {
      return [
        { title: null, items: [
          { name: 'My location', detail: location ? 'Your set location' : 'Use this device’s location', lat: 0, lng: 0, kind: 'gps' },
          { name: 'Pick on the map', detail: forFrom ? 'Tap where you start' : 'Tap where you go', lat: 0, lng: 0, kind: 'pin' },
        ] },
        { title: 'Popular places', items: marks.slice(0, 6) },
      ];
    }
    const found = marks.filter((x) => x.name.toLowerCase().includes(ql) || String(x.detail ?? '').toLowerCase().includes(ql)).slice(0, 5);
    return found.length ? [{ title: 'Suggestions', items: found }] : [];
  };
}

export default function DirectionsView({ dir, setDir, focusTo }: Props) {
  const app = useApp();
  const { ctrl, toast, location } = app;
  const { from, to, mode, when, preference } = dir;
  const [phase, setPhase] = useState<Phase>({ kind: 'empty' });
  const [selected, setSelected] = useState(0);
  const [fromPending, setFromPending] = useState<string | undefined>();
  const [retry, setRetry] = useState(0);
  const toInput = useRef<HTMLInputElement>(null);
  const resultsRef = useRef<HTMLSpanElement>(null);
  const triedGps = useRef(false);
  const suggestions = useSuggestions();
  const set = (patch: Partial<DirState>) => setDir((d) => ({ ...d, ...patch }));
  const plan = phase.kind === 'ready' ? phase.plan : null;
  const routes = plan?.routes ?? [];
  const leaveAt = when.now ? 'now' : leaveAtIso(when.time);

  useEffect(() => { if (focusTo) window.setTimeout(() => toInput.current?.focus(), 60); }, [focusTo]);

  // Start from the user's set location when there is no start yet (never a surprise GPS prompt).
  useEffect(() => {
    if (from || triedGps.current) return;
    triedGps.current = true;
    if (location) set({ from: { name: 'My location', detail: 'Your set location', lat: location.lat, lng: location.lng, kind: 'gps' } });
  }, []);

  // Ask the API for routes when the trip changes.
  useEffect(() => {
    if (!from || !to) { setPhase({ kind: 'empty' }); if (from && !to) ctrl.flyTo(from.lat, from.lng, 14); return; }
    if (distM(from, to) < 40) { setPhase({ kind: 'same' }); return; }
    if (!inSeattle(from.lat, from.lng) || !inSeattle(to.lat, to.lng)) { setPhase({ kind: 'outside' }); ctrl.fit([[from.lat, from.lng], [to.lat, to.lng]]); return; }
    const c = new AbortController();
    setPhase({ kind: 'loading' });
    api.routes({ from, to, mode, lens: 'walk', leaveAt, preference }, c.signal)
      .then((p) => {
        setSelected(0);
        setPhase({ kind: 'ready', plan: p });
        // On phones, bring the route cards into view (the map above already shows the routes).
        if (isPhone()) window.setTimeout(() => resultsRef.current?.scrollIntoView({ block: 'start', behavior: 'smooth' }), 120);
        const pts = p.routes.flatMap((r) => {
          const cs = r.geometry.coordinates;
          return [cs[0], cs[Math.floor(cs.length / 2)], cs[cs.length - 1]].map(([lng, lat]) => [lat, lng] as [number, number]);
        });
        ctrl.fit(pts);
      })
      .catch((e) => {
        if (isAbort(e) || c.signal.aborted) return;
        setPhase({ kind: 'error', message: errorMessage(e, 'routes') });
        ctrl.fit([[from.lat, from.lng], [to.lat, to.lng]]);
      });
    return () => c.abort();
  }, [from, to, mode, leaveAt, preference, retry]);

  // Map: palette for the departure hour, faint block risk at that hour for context, endpoints and routes.
  const depHour = plan?.departure.hour ?? null;
  const depDay = plan?.departure.dayType ?? null;
  useEffect(() => {
    if (depHour === null || depDay === null) { ctrl.setRisk(null); return; }
    ctrl.setDark(isDarkHour(depHour));
    ctrl.setRiskMode('flat', { faint: true });
    const c = new AbortController();
    loadHeatmap('walk', depDay, depHour, 'elevated', c.signal).then((fc) => ctrl.setRisk(fc)).catch(() => ctrl.setRisk(null));
    return () => c.abort();
  }, [ctrl, depHour, depDay]);

  useEffect(() => { ctrl.setEndpoints(from, to, to?.kind === 'safe'); }, [ctrl, from, to]);

  useEffect(() => {
    if (!routes.length) { ctrl.clearRoutes(); return; }
    ctrl.drawRoutes(routes.map((r) => ({
      coords: r.geometry.coordinates.map(([lng, lat]) => [lat, lng] as [number, number]), role: r.role, duration: r.durationS,
      label: r.id, hotspots: r.hotspots, segments: r.segments,
    })), Math.min(selected, routes.length - 1), setSelected);
  }, [ctrl, routes, selected]);

  useEffect(() => () => { ctrl.clearRoutes(); ctrl.setEndpoints(null, null); ctrl.setRisk(null); ctrl.setRiskMode('none'); }, [ctrl]);

  // ---------- inputs ----------
  const myLocation = async (field: 'from' | 'to') => {
    const apply = (l: LatLng) => {
      const p: Place = { name: 'My location', detail: 'Your location', lat: l.lat, lng: l.lng, kind: 'gps' };
      set(field === 'from' ? { from: p } : { to: p });
    };
    if (location) { apply(location); return; }
    if (field === 'from') setFromPending('Finding your location…');
    try {
      const l = await app.locate();
      if (!inSeattle(l.lat, l.lng)) {
        toast('You are outside Seattle, and CrimeRadar covers Seattle only. Search for a start or tap the map instead.');
      } else apply(l);
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not get your location.', { actionLabel: 'Pick on map', onAction: () => pickOnMap(field) });
    } finally {
      setFromPending(undefined);
    }
  };

  const pickOnMap = (field: 'from' | 'to') => {
    app.startPick(field === 'from' ? 'Tap the map where you start' : 'Tap the map where you want to go', (p) => {
      const place: Place = { name: field === 'from' ? 'Pinned start' : 'Pinned point', detail: `${p.lat.toFixed(4)}, ${p.lng.toFixed(4)}`, lat: p.lat, lng: p.lng, kind: 'pin' };
      set(field === 'from' ? { from: place } : { to: place });
    });
  };

  const onPick = (field: 'from' | 'to') => (p: Place) => {
    if (p.kind === 'gps' && p.lat === 0) { void myLocation(field); return; }
    if (p.kind === 'pin' && p.lat === 0) { pickOnMap(field); return; }
    set(field === 'from' ? { from: p } : { to: p });
  };

  const fieldActions = (field: 'from' | 'to') => (
    <>
      <button className="icon-btn" type="button" title="Use my location" aria-label={`${field === 'from' ? 'Start' : 'Go'} from my location`} onClick={() => void myLocation(field)}><Icon name="locate" /></button>
      <button className="icon-btn" type="button" title="Pick on the map" aria-label={`Pick the ${field === 'from' ? 'start' : 'destination'} on the map`} onClick={() => pickOnMap(field)}><Icon name="crosshair" /></button>
    </>
  );

  const tryExample = () => set({
    from: { name: 'Pike Place Market', detail: 'Example start', lat: 47.6094, lng: -122.34141, kind: 'landmark' },
    to: { name: 'Capitol Hill Station', detail: 'Example destination', lat: 47.61948, lng: -122.32047, kind: 'landmark' },
  });

  const setLeaveAt = (iso: string) => set({ when: { now: false, time: timeOfIso(iso) } });

  return (
    <section aria-label="Directions">
      <div className="section">
        <div className="trip-form">
          <PlaceBox label="From" placeholder="Choose start" markerClass="marker-from" value={from} pendingText={fromPending}
            local={(q) => suggestions(q, true)} onPick={onPick('from')} actions={fieldActions('from')} />
          <PlaceBox label="To" placeholder="Where to?" markerClass="marker-to" value={to} inputRef={toInput}
            local={(q) => suggestions(q, false)} onPick={onPick('to')} actions={fieldActions('to')} />
          <button className="icon-btn swap-btn" type="button" title="Swap start and destination" aria-label="Swap start and destination"
            onClick={() => (from || to) && set({ from: to, to: from })}><Icon name="swap" /></button>
        </div>
      </div>

      <div className="options-row">
        <div className="seg" role="radiogroup" aria-label="Travel mode">
          {(['walk', 'bike'] as const).map((m) => (
            <label key={m}>
              <input type="radio" name="mode" value={m} checked={mode === m} onChange={() => set({ mode: m })} />
              <span><Icon name={MODE_ICON[m]} className="icon-sm" />{m === 'walk' ? 'Walk' : 'Bike'}</span>
            </label>
          ))}
        </div>
        <div className="seg" role="radiogroup" aria-label="Preference">
          {PREFS.map((p) => (
            <label key={p.key} title={p.hint}>
              <input type="radio" name="pref" value={p.key} checked={preference === p.key} onChange={() => set({ preference: p.key })} />
              <span>{p.label}<small>{p.hint}</small></span>
            </label>
          ))}
        </div>
        <div className="time-row">
          <div className="seg" role="radiogroup" aria-label="Departure time">
            <label><input type="radio" name="when" checked={when.now} onChange={() => set({ when: { ...when, now: true } })} /><span>Leave now</span></label>
            <label><input type="radio" name="when" checked={!when.now} onChange={() => set({ when: { ...when, now: false } })} /><span>Leave at…</span></label>
          </div>
          {!when.now && (
            <>
              <label className="sr-only" htmlFor="depart-time">Departure time</label>
              <input className="time-input" id="depart-time" type="time" step={900} value={when.time} onChange={(e) => e.target.value && set({ when: { now: false, time: e.target.value } })} />
            </>
          )}
        </div>
      </div>

      <div className="routes" aria-live="polite">
        {phase.kind === 'empty' && (
          <div className="empty"><Icon name="route" /><b>Compare routes for your time</b>Choose where you start and where you go. CrimeRadar compares up to 3 routes
            for the moment you pass each block and recommends the safest reasonable one.
            <button className="btn btn-secondary btn-sm" type="button" onClick={tryExample}>Try Pike Place → Capitol Hill</button>
          </div>
        )}
        {phase.kind === 'same' && <div className="empty"><Icon name="info" /><b>Start and destination are the same place.</b>Pick a different destination.</div>}
        {phase.kind === 'outside' && <div className="empty"><Icon name="info" /><b>CrimeRadar covers Seattle only.</b>Both places must be inside the city.</div>}
        {phase.kind === 'loading' && (<><p className="hint">Scoring routes for the time you travel…</p>{[0, 1, 2].map((i) => <div key={i} className="skeleton" aria-hidden="true" />)}</>)}
        {phase.kind === 'error' && (
          <div className="inline-error" role="alert">
            <b>Could not get routes</b><span>{phase.message}</span>
            <button className="btn btn-secondary btn-sm" type="button" onClick={() => setRetry((n) => n + 1)}>Try again</button>
          </div>
        )}
        {plan && routes.length > 0 && (
          <>
            <span ref={resultsRef} aria-hidden="true" />
            <p className="hint" style={{ margin: '0 0 2px' }}>
              {routes.length} route{routes.length > 1 ? 's' : ''} for {MODE_VERB[plan.mode]}, leaving {when.now ? 'now' : 'at'} {plan.departure.label} ({plan.departure.dayType}),
              {' '}{plan.preference} preference{plan.maximumAllowedMinutes != null ? `, time limit ${plan.maximumAllowedMinutes} min` : ''}.
            </p>
            <p className="route-why" role="status"><b>Why {plan.recommendedId}? </b>{plan.explanation}</p>
            {plan.betterTime && (
              <div className="better-time">
                <Icon name="clock" className="icon-sm" />
                <span>Leaving at <b>{plan.betterTime.label}</b> would cut crime exposure on this route by <b>{plan.betterTime.exposureDropPercent}%</b>.</span>
                <button className="btn btn-secondary btn-sm" type="button" onClick={() => setLeaveAt(plan.betterTime!.leaveAt)}>Leave then</button>
              </div>
            )}
            {routes.map((r, i) => (
              <RouteCard key={r.id} route={r} plan={plan} selected={i === selected} onSelect={() => setSelected(i)} />
            ))}
            <LeaveTimeline trip={{ from: from!, to: to!, mode, leaveAt, preference }} selectedMinutes={routes[selected]?.minutes ?? null}
              currentLeaveAt={plan.departure.at} onPick={setLeaveAt} />
            <DataNotes notes={plan.dataNotes} />
          </>
        )}
      </div>

      <Floating>
        <div className="time-badge" aria-live="polite">
          <Icon name={depHour !== null && isDarkHour(depHour) ? 'moon' : 'sun'} />
          <span>{plan ? <>Leaving {plan.departure.label} <small>{plan.departure.dayType} · walk lens</small></> : when.now ? 'Leaving now' : `Leaving at ${when.time}`}</span>
        </div>
        <div className="legend legend-compact">
          <div className="legend-levels" title="Line colors compare the routes with each other. The inner stripe on the selected route shows the level of each stretch when you pass it.">
            <b>Routes</b>
            <div><span className="swatch swatch-line" style={{ background: ROLE_COLOR.best }} /><span>Recommended</span></div>
            <div><span className="swatch swatch-line" style={{ background: ROLE_COLOR.mid }} /><span>Moderate</span></div>
            <div><span className="swatch swatch-line" style={{ background: ROLE_COLOR.worst }} /><span>Most exposed</span></div>
            <div><span className="swatch swatch-line" style={{ background: SEGMENT_COLOR.high }} /><span>High stretch</span></div>
            <div><span className="swatch-dot" /><span>High block</span></div>
          </div>
        </div>
      </Floating>
    </section>
  );
}

export function DataNotes({ notes, attribution }: { notes: string[]; attribution?: string | null }) {
  if (!notes.length && !attribution) return null;
  return (
    <details className="data-notes">
      <summary><Icon name="info" className="icon-sm" />About this data</summary>
      <ul>{notes.map((n) => <li key={n}>{n}</li>)}</ul>
      {attribution && <p className="hint">{attribution}</p>}
    </details>
  );
}
