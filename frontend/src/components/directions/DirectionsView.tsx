// Go somewhere: From and To with search, "My location" and pick-on-map; walk or bike; leave now or at a time; fastest, balanced or safer.
// POST /api/routes returns up to 3 routes scored for the time you travel. They are drawn green / orange / red with R1-R3 pills and level
// stripes, with the route cards and one Go bar for the route you chose (Go, Preview the turns, Simulate), the reason for the recommendation, a better time to leave,
// the leave-at timeline (POST /api/routes/timeline) and the notes about the data.

import { useEffect, useMemo, useRef, useState } from 'react';
import { api, errorMessage, type Mode, type Preference, type RouteOption, type TripPlan } from '../../api';
import { useApp } from '../../context';
import { isDarkHour, leaveAtIso, nextQuarter, timeOfIso } from '../../lib/clock';
import { isAbort, isPhone } from '../../lib/format';
import { DEMO_START, distM, inSeattle, type LatLng } from '../../lib/geo';
import { loadHeatmap } from '../../lib/heatmap';
import { ROLE_COLOR, SEGMENT_COLOR } from '../../lib/map/style';
import type { Place } from '../../lib/places';
import { upsertPlace, type SavedKind } from '../../lib/storage';
import { routeCoords } from '../../lib/trip';
import { Floating, Icon, KIND_ICON, MODE_ICON } from '../ui';
import LeaveTimeline from './LeaveTimeline';
import PlaceBox from './PlaceBox';
import RouteCard from './RouteCard';
import RoutePreview from './RoutePreview';
import { asPlace, useRecentPlaces, useSuggestions } from './useSuggestions';

export interface DirState { from: Place | null; to: Place | null; mode: Mode; when: { now: boolean; time: string } }
export const initialDir = (mode: Mode): DirState => ({ from: null, to: null, mode, when: { now: true, time: nextQuarter() } });

export interface StartTrip { route: RouteOption; plan: TripPlan; simulate: boolean; dir: DirState }

const MODE_VERB: Record<Mode, string> = { walk: 'walking', bike: 'cycling' };
const MODE_LABEL: Record<Mode, string> = { walk: 'Walk', bike: 'Bike' };
const PREFS: { key: Preference; label: string; hint: string }[] = [
  { key: 'fastest', label: 'Fastest', hint: 'no detours' },
  { key: 'balanced', label: 'Balanced', hint: 'small detours' },
  { key: 'safer', label: 'Safer', hint: 'longer detours' },
];

type Phase = { kind: 'empty' } | { kind: 'loading' } | { kind: 'same' } | { kind: 'outside' } | { kind: 'error'; message: string } | { kind: 'ready'; plan: TripPlan };

interface Props {
  dir: DirState;
  setDir: (fn: (d: DirState) => DirState) => void;
  onStart: (t: StartTrip) => void;
  /** The hazard for "Nearest safe place". */
  hazard: string;
}

export default function DirectionsView({ dir, setDir, onStart, hazard }: Props) {
  const app = useApp();
  const { ctrl, toast, location, places, prefs, setPrefs } = app;
  const { from, to, mode, when } = dir;
  const preference = prefs.preference;
  const [phase, setPhase] = useState<Phase>({ kind: 'empty' });
  const [selected, setSelected] = useState(0);
  const [fromPending, setFromPending] = useState<string | undefined>();
  const [saveRow, setSaveRow] = useState(false);
  const [retry, setRetry] = useState(0);
  const [findingSafe, setFindingSafe] = useState(false);
  const [preview, setPreview] = useState(false);
  /** Go on a plan for a later time: the routes are scored again for now, and the trip starts when they arrive. */
  const goWhenReady = useRef(false);
  const toInput = useRef<HTMLInputElement>(null);
  const resultsRef = useRef<HTMLSpanElement>(null);
  const triedGps = useRef(false);
  const suggestions = useSuggestions();
  const recent = useRecentPlaces();
  const set = (patch: Partial<DirState>) => setDir((d) => ({ ...d, ...patch }));
  const plan = phase.kind === 'ready' ? phase.plan : null;
  const routes = plan?.routes ?? [];
  // The date is fixed when the person picks the time: worked out on every render, a time that had just passed jumped
  // to tomorrow (and the routes reloaded) when they tapped a card a minute later.
  const leaveAt = useMemo(() => (when.now ? 'now' : leaveAtIso(when.time)), [when.now, when.time]);

  // Opening Go somewhere with no destination yet puts the cursor in the To field, on a computer (on a phone it would open the keyboard).
  useEffect(() => {
    if (!dir.to && window.matchMedia('(hover: hover) and (pointer: fine)').matches) window.setTimeout(() => toInput.current?.focus(), 60);
  }, []);

  // Start from the user's location when there is no start yet (a set location, never a surprise GPS prompt).
  useEffect(() => {
    if (from || triedGps.current) return;
    triedGps.current = true;
    if (location) set({ from: { name: 'My location', detail: 'Your location', lat: location.lat, lng: location.lng, kind: 'gps' } });
  }, []);

  // Ask the API for routes when the trip changes.
  useEffect(() => {
    setSaveRow(false);
    if (!from || !to) { setPhase({ kind: 'empty' }); if (from && !to) ctrl.flyTo(from.lat, from.lng, 14); return; }
    if (distM(from, to) < 40) { setPhase({ kind: 'same' }); return; }
    if (!inSeattle(from.lat, from.lng) || !inSeattle(to.lat, to.lng)) { setPhase({ kind: 'outside' }); ctrl.fit([[from.lat, from.lng], [to.lat, to.lng]]); return; }
    const c = new AbortController();
    setPhase({ kind: 'loading' });
    api.routes({ from, to, mode, lens: 'walk', leaveAt, preference }, c.signal)
      .then((p) => {
        setSelected(0);
        setPreview(false);
        setPhase({ kind: 'ready', plan: p });
        if (goWhenReady.current && leaveAt === 'now') {
          goWhenReady.current = false;
          const best = p.routes.find((r) => r.id === p.recommendedId) ?? p.routes[0];
          if (best) { onStart({ route: best, plan: p, simulate: false, dir }); return; }
        }
        // On phones, bring the route cards into view (the map above already shows the routes).
        if (isPhone()) window.setTimeout(() => resultsRef.current?.scrollIntoView({ block: 'start', behavior: 'smooth' }), 120);
        ctrl.fit(p.routes.flatMap((r) => {
          const cs = routeCoords(r);
          return [cs[0], cs[Math.floor(cs.length / 2)], cs[cs.length - 1]];
        }));
      })
      .catch((e) => {
        if (isAbort(e) || c.signal.aborted) return;
        goWhenReady.current = false;
        setPhase({ kind: 'error', message: errorMessage(e, 'routes') });
        ctrl.fit([[from.lat, from.lng], [to.lat, to.lng]]);
      });
    return () => c.abort();
  }, [from, to, mode, leaveAt, preference, retry]);

  // Map: the light of the departure hour, the block risk of that hour (faint, for context), the endpoints and the routes.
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
      coords: routeCoords(r), role: r.role, duration: r.durationS, label: r.id, hotspots: r.hotspots, segments: r.segments,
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
        if (field === 'from') set({ from: { ...DEMO_START, kind: 'demo' } });
        toast('You are outside Seattle, so trips start at Pike Place Market. Tap the map to choose a start instead.');
      } else apply(l);
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not get your location.', { actionLabel: 'Pick on map', onAction: () => pickOnMap(field) });
    } finally {
      setFromPending(undefined);
    }
  };

  const pickOnMap = (field: 'from' | 'to') => {
    app.startPick(field === 'from' ? 'Tap the map where you start' : 'Tap the map where you want to go', (p) => {
      if (field === 'from') {
        // A picked start is where you are: alerts and safe places use it too.
        app.setLocation({ ...p, source: 'map' });
        set({ from: { name: 'My location (pinned)', detail: 'Point on the map', lat: p.lat, lng: p.lng, kind: 'gps' } });
      } else {
        set({ to: { name: 'Pinned point', detail: `${p.lat.toFixed(4)}, ${p.lng.toFixed(4)}`, lat: p.lat, lng: p.lng, kind: 'pin' } });
      }
    });
  };

  const onPick = (field: 'from' | 'to') => (p: Place) => {
    if (p.kind === 'gps' && p.lat === 0) { void myLocation(field); return; }
    if (p.kind === 'pin' && p.lat === 0) { pickOnMap(field); return; }
    set(field === 'from' ? { from: p } : { to: p });
  };

  const nearestSafe = async () => {
    const start = from ?? location;
    if (!start) { toast('Set your start first: My location, a search, or a tap on the map.'); return; }
    setFindingSafe(true);
    try {
      const d = await api.nearestSafePlaces(start.lat, start.lng, hazard, 1);
      const p = d.places[0];
      if (!p) { toast('No suitable safe place found nearby.'); return; }
      if (!from) set({ from: { name: 'My location', detail: 'Your location', lat: start.lat, lng: start.lng, kind: 'gps' } });
      set({ to: { name: p.name || p.kindLabel, detail: `${p.kindLabel} · safe place`, lat: p.lat, lng: p.lng, kind: 'safe', safeKind: p.kind } });
    } catch (e) {
      toast(errorMessage(e, 'safe places'));
    } finally {
      setFindingSafe(false);
    }
  };

  const save = (kind: SavedKind) => {
    if (!to) return;
    const label = kind === 'home' ? 'Home' : kind === 'work' ? 'Work' : to.name.slice(0, 100);
    app.setPlaces(upsertPlace(places, { kind, label, address: [to.name, to.detail].filter(Boolean).join(', ').slice(0, 255), lat: to.lat, lng: to.lng }));
    set({ to: { ...to, kind } });
    setSaveRow(false);
    toast(kind === 'saved' ? `Saved “${label}” in this browser.` : `Saved as your ${label} in this browser.`);
  };

  const home = places.find((p) => p.kind === 'home');
  const work = places.find((p) => p.kind === 'work');
  const canSave = to && !['home', 'work', 'saved'].includes(to.kind)
    && !places.some((p) => Math.abs(p.lat - to.lat) < 1e-4 && Math.abs(p.lng - to.lng) < 1e-4);
  const askToSave = (kind: string) => {
    toast(`Search for your ${kind} address in “Where to?”, then tap the star to save it.`);
    toInput.current?.focus();
  };

  const fieldActions = (field: 'from' | 'to') => (
    <>
      <button className="icon-btn" type="button" title="Use my location" aria-label={`${field === 'from' ? 'Start' : 'Go'} from my location`} onClick={() => void myLocation(field)}><Icon name="locate" /></button>
      <button className="icon-btn" type="button" title="Pick on the map" aria-label={`Pick the ${field === 'from' ? 'start' : 'destination'} on the map`} onClick={() => pickOnMap(field)}><Icon name="crosshair" /></button>
      {field === 'to' && canSave && (
        <button className="icon-btn" type="button" title="Save this place" aria-label="Save this place" aria-expanded={saveRow} onClick={() => setSaveRow(!saveRow)}><Icon name="star" /></button>
      )}
    </>
  );

  const tryExample = () => set({
    from: { name: 'Pike Place Market', detail: 'Example start', lat: 47.6094, lng: -122.34141, kind: 'landmark' },
    to: { name: 'Capitol Hill Station', detail: 'Example destination', lat: 47.61948, lng: -122.32047, kind: 'landmark' },
  });
  const setLeaveAt = (iso: string) => set({ when: { now: false, time: timeOfIso(iso) } });
  const chosen = routes[Math.min(selected, routes.length - 1)] ?? null;
  /** Go: navigate now. A plan made for a later time is scored for now first (its risk was for another hour). */
  const go = () => {
    if (!plan || !chosen) return;
    if (!when.now) {
      goWhenReady.current = true;
      toast(`Going now: the routes are scored again for the time you leave now (this plan was for ${plan.departure.label}).`);
      set({ when: { ...when, now: true } });
      return;
    }
    onStart({ route: chosen, plan, simulate: false, dir });
  };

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
        <div className="quick" aria-label="Saved places">
          {home ? <button className="quick-btn" type="button" title={home.address} onClick={() => set({ to: asPlace(home) })}><Icon name="home" className="icon-sm" />Home</button>
            : <button className="quick-btn" type="button" onClick={() => askToSave('home')}><Icon name="home" className="icon-sm" />Set Home</button>}
          {work ? <button className="quick-btn" type="button" title={work.address} onClick={() => set({ to: asPlace(work) })}><Icon name="work" className="icon-sm" />Work</button>
            : <button className="quick-btn" type="button" onClick={() => askToSave('work')}><Icon name="work" className="icon-sm" />Set Work</button>}
          <button className="quick-btn quick-safe" type="button" disabled={findingSafe} onClick={() => void nearestSafe()}>
            <Icon name="shield" className="icon-sm" />{findingSafe ? 'Finding…' : 'Nearest safe place'}
          </button>
          {places.filter((x) => x.kind === 'saved').slice(0, 6).map((p) => (
            <button key={p.id} className="quick-btn" type="button" title={p.address} onClick={() => set({ to: asPlace(p) })}><Icon name="star" className="icon-sm" />{p.label}</button>
          ))}
          {recent.slice(0, 2).map((r) => (
            <button key={`${r.name}${r.lat}`} className="quick-btn" type="button" title="Recent trip" onClick={() => set({ to: r })}><Icon name="history" className="icon-sm" />{r.name}</button>
          ))}
        </div>
        {saveRow && to && (
          <div className="quick" role="group" aria-label="Save destination as">
            <span className="hint" style={{ alignSelf: 'center', margin: 0 }}>Save as:</span>
            {(['home', 'work', 'saved'] as const).map((k) => (
              <button key={k} className="quick-btn" type="button" onClick={() => save(k)}><Icon name={KIND_ICON[k]} className="icon-sm" />{k === 'saved' ? 'Favorite' : k === 'home' ? 'Home' : 'Work'}</button>
            ))}
            <button className="quick-btn" type="button" onClick={() => setSaveRow(false)}>Cancel</button>
          </div>
        )}
      </div>

      <div className="options-row">
        <div className="seg" role="radiogroup" aria-label="Travel mode">
          {(['walk', 'bike'] as const).map((m) => (
            <label key={m}>
              <input type="radio" name="mode" value={m} checked={mode === m} onChange={() => { set({ mode: m }); setPrefs({ ...prefs, mode: m }); }} />
              <span><Icon name={MODE_ICON[m]} className="icon-sm" />{MODE_LABEL[m]}</span>
            </label>
          ))}
        </div>
        <div className="seg" role="radiogroup" aria-label="How much of a detour">
          {PREFS.map((p) => (
            <label key={p.key} title={p.hint}>
              <input type="radio" name="pref" value={p.key} checked={preference === p.key} onChange={() => setPrefs({ ...prefs, preference: p.key })} />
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
          <div className="empty"><Icon name="route" /><b>Plan a safer trip</b>Choose where you start and where you go. CrimeRadar compares up to 3 routes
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
              {' '}{plan.preference} choice{plan.maximumAllowedMinutes != null ? `, time limit ${plan.maximumAllowedMinutes} min` : ''}.
            </p>
            <p className="route-why" role="status"><b>Why {plan.recommendedId}? </b>{plan.explanation}</p>
            {plan.liveNote && plan.liveNote !== plan.explanation && (
              <p className="route-live" role="note"><Icon name="alert" className="icon-sm" /><span>{plan.liveNote}</span></p>
            )}
            {plan.betterTime && (
              <div className="better-time">
                <Icon name="clock" className="icon-sm" />
                <span>Leaving at <b>{plan.betterTime.label}</b> would cut crime exposure on this route by <b>{plan.betterTime.exposureDropPercent}%</b>.</span>
                <button className="btn btn-secondary btn-sm" type="button" onClick={() => setLeaveAt(plan.betterTime!.leaveAt)}>Leave then</button>
              </div>
            )}
            {routes.map((r, i) => (
              <RouteCard key={r.id} route={r} plan={plan} selected={i === selected} onSelect={() => { setSelected(i); }} />
            ))}
            {preview && chosen && <RoutePreview route={chosen} onClose={() => setPreview(false)} />}
            {chosen && (
              <div className="go-bar" role="group" aria-label={`Start route ${chosen.id}`}>
                <div className="go-sum"><b>{chosen.id} · {chosen.minutes} min</b><small>{when.now ? `arrive ${chosen.arriveAt}` : `plan for ${plan.departure.label}`}</small></div>
                <button className="btn btn-secondary btn-sm" type="button" aria-pressed={preview} onClick={() => setPreview(!preview)}>
                  <Icon name="route" className="icon-sm" />Preview
                </button>
                <button className="btn btn-secondary btn-sm" type="button" title="Play the trip on the map to see the danger alerts"
                  onClick={() => onStart({ route: chosen, plan, simulate: true, dir })}>
                  <Icon name="play" className="icon-sm" />Simulate
                </button>
                <button className="btn btn-primary go-btn" type="button" onClick={go}>
                  <Icon name="nav" className="icon-sm" />{when.now ? 'Go' : 'Go now'}
                </button>
              </div>
            )}
            <LeaveTimeline trip={{ from: from!, to: to!, mode, leaveAt, preference }} selectedMinutes={routes[selected]?.minutes ?? null} selectedId={routes[selected]?.id ?? null}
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

/** The notes about the data (what the scores cannot show), and the credit, under a result. */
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
