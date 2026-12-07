// Home: Go somewhere. CrimeRadar is a navigation app first, so the app opens on the map with one From and To bar at the top.
// Choose where you go, and the safest reasonable route is drawn on the map at once, with a short card: the minutes, the level and Go.
// A person in a hurry needs nothing else. Everything else is one tap away and closed until asked for: the walk, bike, time and detour
// choices ("Options"), the other routes (a chip each), and "Details" (why this route, the reports along it, the turns, a better time
// to leave and the notes about the data). POST /api/routes returns up to 3 routes scored for the time you travel; they are drawn
// green / orange / red with R1-R3 pills and level stripes. The bar and the card are placed by styles/simple.css.

import { useEffect, useMemo, useRef, useState } from 'react';
import { api, DEMO_FORCED, errorMessage, useServerState, type Mode, type Preference, type RouteOption, type TripPlan } from '../../api';
import { useApp } from '../../context';
import { isDarkHour, leaveAtIso, nextQuarter, seattleClock, timeOfIso } from '../../lib/clock';
import { drivePlan } from '../../lib/drive';
import { formatDistance, isAbort } from '../../lib/format';
import { fetchDriveRoutes } from '../../lib/osrm';
import { DEMO_START, distM, inSeattle, type LatLng } from '../../lib/geo';
import { loadHeatmap } from '../../lib/heatmap';
import { ROLE_COLOR, SEGMENT_COLOR } from '../../lib/map/style';
import type { Place } from '../../lib/places';
import { upsertPlace, type SavedKind } from '../../lib/storage';
import { routeCoords } from '../../lib/trip';
import { Floating, Icon, KIND_ICON, MODE_ICON } from '../ui';
import LeaveTimeline from './LeaveTimeline';
import PlaceBox from './PlaceBox';
import RouteCard, { RouteLevelBadge } from './RouteCard';
import RoutePreview from './RoutePreview';
import { asPlace, useRecentPlaces, useSuggestions } from './useSuggestions';

export interface DirState { from: Place | null; to: Place | null; mode: Mode; when: { now: boolean; time: string } }
export const initialDir = (mode: Mode): DirState => ({ from: null, to: null, mode, when: { now: true, time: nextQuarter() } });

export interface StartTrip { route: RouteOption; plan: TripPlan; simulate: boolean; dir: DirState }

const MODE_VERB: Record<Mode, string> = { walk: 'walking', bike: 'cycling', car: 'driving' };
const MODE_LABEL: Record<Mode, string> = { walk: 'Walk', bike: 'Bike', car: 'Car' };
const MODES: Mode[] = ['walk', 'bike', 'car'];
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
  /** By car: open Parking near the destination (the risk for a car is where it is parked). */
  onPark: (near: Place) => void;
}

export default function DirectionsView({ dir, setDir, onStart, hazard, onPark }: Props) {
  const app = useApp();
  const { ctrl, toast, location, places, prefs, setPrefs } = app;
  const { from, to, mode, when } = dir;
  const preference = prefs.preference;
  const { state: serverState } = useServerState();
  const [phase, setPhase] = useState<Phase>({ kind: 'empty' });
  const [selected, setSelected] = useState(0);
  const [fromPending, setFromPending] = useState<string | undefined>();
  const [saveRow, setSaveRow] = useState(false);
  const [retry, setRetry] = useState(0);
  const [findingSafe, setFindingSafe] = useState(false);
  const [preview, setPreview] = useState(false);
  /** "Details" under the route card: closed at first, so a person in a hurry sees only the minutes, the level and Go. */
  const [details, setDetails] = useState(false);
  /** Go on a plan for a later time: the routes are scored again for now, and the trip starts when they arrive. */
  const goWhenReady = useRef(false);
  // Where the From and To bar ends on the screen: on a phone the map tools (layers, 3D, my location) sit just below it.
  const tripCol = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = tripCol.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const root = document.documentElement;
    const put = () => root.style.setProperty('--trip-col-bottom', `${Math.round(el.getBoundingClientRect().bottom)}px`);
    const ro = new ResizeObserver(put);
    ro.observe(el);
    put();
    window.addEventListener('resize', put);
    return () => { ro.disconnect(); window.removeEventListener('resize', put); root.style.removeProperty('--trip-col-bottom'); };
  }, []);
  const toInput = useRef<HTMLInputElement>(null);
  const optsRef = useRef<HTMLDetailsElement>(null);
  const triedGps = useRef(false);

  // The trip options close with a tap anywhere else, or with Escape.
  useEffect(() => {
    const close = (e: Event) => {
      const d = optsRef.current;
      if (!d?.open) return;
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !d.contains(e.target as Node)) d.open = false;
    };
    document.addEventListener('pointerdown', close);
    document.addEventListener('keydown', close);
    return () => { document.removeEventListener('pointerdown', close); document.removeEventListener('keydown', close); };
  }, []);
  const suggestions = useSuggestions();
  const recent = useRecentPlaces();
  const set = (patch: Partial<DirState>) => setDir((d) => ({ ...d, ...patch }));
  const plan = phase.kind === 'ready' ? phase.plan : null;
  const routes = plan?.routes ?? [];
  // The date is fixed when the person picks the time: worked out on every render, a time that had just passed jumped
  // to tomorrow (and the routes reloaded) when they tapped a card a minute later.
  const leaveAt = useMemo(() => (when.now ? 'now' : leaveAtIso(when.time)), [when.now, when.time]);

  // Opening the app with no destination yet puts the cursor in "Where to?", on a computer (on a phone it would open the keyboard).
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
    // By car the drives come from the free OSRM car server (the CrimeRadar API scores walking and cycling only); they leave now.
    const ask = mode === 'car'
      ? fetchDriveRoutes(from, to, c.signal).then((raws) => {
        const { hour, weekend } = seattleClock();
        return drivePlan(raws, { date: new Date(), hour, dayType: weekend ? 'weekend' : 'weekday' });
      })
      : api.routes({ from, to, mode, lens: 'walk', leaveAt, preference }, c.signal);
    ask
      .then((p) => {
        setSelected(0);
        setPreview(false);
        setPhase({ kind: 'ready', plan: p });
        if (goWhenReady.current && leaveAt === 'now') {
          goWhenReady.current = false;
          const best = p.routes.find((r) => r.id === p.recommendedId) ?? p.routes[0];
          if (best) { onStart({ route: best, plan: p, simulate: false, dir }); return; }
        }
        // The routes go on the map at once. The fit waits a moment, so that the route card has its size and the map leaves room for it.
        const pts = p.routes.flatMap((r) => {
          const cs = routeCoords(r);
          return [cs[0], cs[Math.floor(cs.length / 2)], cs[cs.length - 1]];
        });
        window.setTimeout(() => { if (!c.signal.aborted) ctrl.fit(pts); }, 80);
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
  // By car the faint blocks are car break-ins (the park lens): where it is risky to leave the car.
  const depHour = plan?.departure.hour ?? null;
  const depDay = plan?.departure.dayType ?? null;
  const riskLens = plan?.mode === 'car' ? 'park' : 'walk';
  useEffect(() => {
    if (depHour === null || depDay === null) { ctrl.setRisk(null); return; }
    ctrl.setDark(isDarkHour(depHour));
    ctrl.setRiskMode('flat', { faint: true });
    const c = new AbortController();
    loadHeatmap(riskLens, depDay, depHour, 'elevated', c.signal).then((fc) => ctrl.setRisk(fc)).catch(() => ctrl.setRisk(null));
    return () => c.abort();
  }, [ctrl, depHour, depDay, riskLens]);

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

  // "My location" and "Pick on the map" are the first suggestions of each box (useSuggestions).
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
  // The saved answers of the demo cover the scripted trip only, so the demo offers it.
  const demo = DEMO_FORCED || serverState === 'demo';

  const tryExample = () => set({
    from: { name: 'Pike Place Market', detail: 'Example start', lat: 47.6094, lng: -122.34141, kind: 'landmark' },
    to: { name: 'Capitol Hill Station', detail: 'Example destination', lat: 47.61948, lng: -122.32047, kind: 'landmark' },
  });
  const setLeaveAt = (iso: string) => set({ when: { now: false, time: timeOfIso(iso) } });
  const chosen = routes[Math.min(selected, routes.length - 1)] ?? null;
  /** Go: navigate now. A plan made for a later time is scored for now first (its risk was for another hour). */
  const go = () => {
    if (!plan || !chosen) return;
    if (!when.now && plan.mode !== 'car') {
      goWhenReady.current = true;
      toast(`Going now: the routes are scored again for the time you leave now (this plan was for ${plan.departure.label}).`);
      set({ when: { ...when, now: true } });
      return;
    }
    onStart({ route: chosen, plan, simulate: false, dir });
  };
  // A crime reported near the chosen route in the last hours is safety news: it shows on the card, not in Details.
  const liveNear = chosen ? [...(chosen.live ?? [])].sort((a, b) => Number(a.atEnd) - Number(b.atEnd)) : [];
  const optionsLine = `${when.now || mode === 'car' ? 'Leave now' : `Leave at ${when.time}`}${mode === 'car' ? '' : ` · ${PREFS.find((p) => p.key === preference)?.label ?? 'Balanced'}`}`;

  return (
    <section aria-label="Go somewhere" className="dir-home">
      <p className="hint dir-home-note">Choose where you go in the bar at the top of the map.</p>
      <Floating>
        <div className="trip-col" ref={tripCol}>
          <div className="route-search" role="search" aria-label="Where do you want to go?">
            <div className="rs-fields">
              <PlaceBox label="From" placeholder="From: my location or a place" markerClass="marker-from" value={from} pendingText={fromPending}
                local={(q) => suggestions(q, true)} onPick={onPick('from')} actions={null} />
              <PlaceBox label="To" placeholder="Where to?" markerClass="marker-to" value={to} inputRef={toInput}
                local={(q) => suggestions(q, false)} onPick={onPick('to')}
                actions={canSave ? (
                  <button className="icon-btn" type="button" title="Save this place" aria-label="Save this place" aria-expanded={saveRow} onClick={() => setSaveRow(!saveRow)}>
                    <Icon name="star" />
                  </button>
                ) : null} />
              <button className="icon-btn swap-btn" type="button" title="Swap start and destination" aria-label="Swap start and destination"
                onClick={() => (from || to) && set({ from: to, to: from })}><Icon name="swap" /></button>
            </div>
            <div className="rs-tools">
              {/* Walk, bike or car: always in view, in a calm mint green. */}
              <div className="rs-modes" role="radiogroup" aria-label="Travel mode">
                {MODES.map((m) => (
                  <label key={m} className="rs-mode" title={MODE_LABEL[m]}>
                    <input type="radio" name="mode" value={m} checked={mode === m} onChange={() => { set({ mode: m }); setPrefs({ ...prefs, mode: m }); }} />
                    <span><Icon name={MODE_ICON[m]} className="icon-sm" /><b>{MODE_LABEL[m]}</b></span>
                  </label>
                ))}
              </div>
              {/* The time and the detour choice: one small chip, closed until the person wants to change them. A tap outside closes it. */}
              <details className="rs-options" ref={optsRef}>
                <summary aria-label={`Trip options: ${optionsLine}`}>
                  <Icon name="clock" className="icon-sm" />
                  <span className="rs-opt-full">{optionsLine}</span>
                  <span className="rs-opt-short">{when.now || mode === 'car' ? 'Now' : when.time}</span>
                  <Icon name="chevron" className="icon-sm rs-chev" />
                </summary>
                <div className="rs-options-in">
                  {mode !== 'car' ? (
                    <>
                      <div className="seg" role="radiogroup" aria-label="How much of a detour">
                        {PREFS.map((p) => (
                          <label key={p.key} title={p.hint}>
                            <input type="radio" name="pref" value={p.key} checked={preference === p.key} onChange={() => setPrefs({ ...prefs, preference: p.key })} />
                            <span>{p.label}</span>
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
                    </>
                  ) : (
                    <p className="hint">By car the drive leaves now. For a car the risk is where you park: tap “Park safely” on the route card.</p>
                  )}
                </div>
              </details>
            </div>
          </div>

          {saveRow && to && (
            <div className="rs-quick" role="group" aria-label="Save destination as">
              <span className="hint">Save as:</span>
              {(['home', 'work', 'saved'] as const).map((k) => (
                <button key={k} className="quick-btn" type="button" onClick={() => save(k)}><Icon name={KIND_ICON[k]} className="icon-sm" />{k === 'saved' ? 'Favorite' : k === 'home' ? 'Home' : 'Work'}</button>
              ))}
              <button className="quick-btn" type="button" onClick={() => setSaveRow(false)}>Cancel</button>
            </div>
          )}

          {/* Before a destination: a few one-tap destinations. */}
          {phase.kind === 'empty' && !saveRow && (
            <div className="rs-quick" aria-label="Quick destinations">
              {home && <button className="quick-btn" type="button" title={home.address} onClick={() => set({ to: asPlace(home) })}><Icon name="home" className="icon-sm" />Home</button>}
              {work && <button className="quick-btn" type="button" title={work.address} onClick={() => set({ to: asPlace(work) })}><Icon name="work" className="icon-sm" />Work</button>}
              <button className="quick-btn quick-safe" type="button" disabled={findingSafe} onClick={() => void nearestSafe()}>
                <Icon name="shield" className="icon-sm" />{findingSafe ? 'Finding…' : 'Nearest safe place'}
              </button>
              {recent.slice(0, 2).map((r) => (
                <button key={`${r.name}${r.lat}`} className="quick-btn" type="button" title="Recent trip" onClick={() => set({ to: r })}><Icon name="history" className="icon-sm" />{r.name}</button>
              ))}
              {(demo || (!home && !recent.length)) && (
                <button className="quick-btn" type="button" onClick={tryExample}><Icon name="route" className="icon-sm" />Try Pike Place → Capitol Hill</button>
              )}
            </div>
          )}

          {phase.kind !== 'empty' && (
            <div className="route-result" aria-live="polite">
              {phase.kind === 'loading' && <p className="rr-status"><span className="spinner" aria-hidden="true" />Finding the safest way…</p>}
              {phase.kind === 'same' && <p className="rr-status"><Icon name="info" className="icon-sm" />Start and destination are the same place.</p>}
              {phase.kind === 'outside' && <p className="rr-status"><Icon name="info" className="icon-sm" />CrimeRadar covers Seattle only. Both places must be in the city.</p>}
              {phase.kind === 'error' && (
                <div className="rr-status is-error" role="alert">
                  <span><b>Could not get routes.</b> {phase.message}</span>
                  <button className="btn btn-secondary btn-sm" type="button" onClick={() => setRetry((n) => n + 1)}>Try again</button>
                </div>
              )}
              {plan && chosen && (
                <>
                  {/* The answer in one line: the minutes, the level and Go. */}
                  <div className="rr-main">
                    <span className="rr-dot" style={{ background: ROLE_COLOR[chosen.role] }} aria-hidden="true" />
                    <div className="rr-sum">
                      <b>{chosen.minutes} min</b>
                      <span>{formatDistance(chosen.distanceKm * 1000)} · {when.now || plan.mode === 'car' ? `arrive ${chosen.arriveAt}` : `leave ${plan.departure.label}`}</span>
                    </div>
                    {plan.mode === 'car'
                      ? <button className="rr-park" type="button" title="The safest places to park near your destination" onClick={() => to && onPark(to)}><Icon name="car" className="icon-sm" />Park safely</button>
                      : <RouteLevelBadge level={chosen.level} />}
                    <button className="btn btn-primary rr-go" type="button" onClick={go}>
                      <Icon name="nav" className="icon-sm" />{when.now || plan.mode === 'car' ? 'Go' : 'Go now'}
                    </button>
                  </div>
                  {liveNear.length > 0 && (
                    <p className="route-live" role="note">
                      <Icon name="alert" className="icon-sm" />
                      <span><b>{liveNear[0].label}</b> {liveNear[0].source === 'report' ? 'reported' : 'on a 911 call'} {liveNear[0].minutesAgo < 2 ? 'just now' : `${liveNear[0].minutesAgo} min ago`}, {liveNear[0].atEnd ? 'near where you start or arrive' : `${liveNear[0].distanceM} m from this route`}.</span>
                    </p>
                  )}
                  <div className="rr-row">
                    {routes.length > 1 && (
                      <div className="rr-routes" role="radiogroup" aria-label="Routes">
                        {routes.map((r, i) => (
                          <button key={r.id} type="button" role="radio" aria-checked={i === selected} className="rr-chip"
                            style={{ '--route-color': ROLE_COLOR[r.role] } as React.CSSProperties} onClick={() => setSelected(i)}
                            title={`${r.id}: ${r.tags[0] ?? ''}`}>
                            <i aria-hidden="true" />{r.id} · {r.minutes} min
                          </button>
                        ))}
                      </div>
                    )}
                    <span className="rr-gap" />
                    <button className="rr-link" type="button" aria-expanded={details} onClick={() => setDetails(!details)}>
                      Details<Icon name="chevron" className="icon-sm rr-chev" />
                    </button>
                  </div>
                  {details && (
                    <div className="rr-details">
                      <p className="route-why"><b>Why {plan.recommendedId}? </b>{plan.explanation}</p>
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
                      {plan.mode === 'car' ? (
                        <div className="better-time">
                          <Icon name="car" className="icon-sm" />
                          <span>Car break-ins are the risk for a car. See the safest places to park near <b>{to?.name}</b>.</span>
                          <button className="btn btn-secondary btn-sm" type="button" onClick={() => to && onPark(to)}>Park safely</button>
                        </div>
                      ) : <RouteCard route={chosen} plan={plan} selected onSelect={() => undefined} />}
                      <div className="btn-row rr-more-btns">
                        <button className="btn btn-secondary btn-sm" type="button" aria-pressed={preview} onClick={() => setPreview(!preview)}>
                          <Icon name="route" className="icon-sm" />{preview ? 'Hide the turns' : 'Show the turns'}
                        </button>
                        <button className="btn btn-secondary btn-sm" type="button" title="Play the trip on the map to see the danger alerts"
                          onClick={() => onStart({ route: chosen, plan, simulate: true, dir })}>
                          <Icon name="play" className="icon-sm" />Simulate the trip
                        </button>
                      </div>
                      {preview && <RoutePreview route={chosen} onClose={() => setPreview(false)} />}
                      {plan.mode !== 'car' && (
                        <>
                          <LeaveTimeline trip={{ from: from!, to: to!, mode, leaveAt, preference }} selectedMinutes={chosen.minutes} selectedId={chosen.id}
                            currentLeaveAt={plan.departure.at} onPick={setLeaveAt} />
                          <div className="rr-legend" aria-label="Line colors">
                            <span><i style={{ background: ROLE_COLOR.best }} />Recommended</span>
                            <span><i style={{ background: ROLE_COLOR.mid }} />Moderate</span>
                            <span><i style={{ background: ROLE_COLOR.worst }} />Most exposed</span>
                            <span><i style={{ background: SEGMENT_COLOR.high }} />High stretch</span>
                          </div>
                        </>
                      )}
                      <p className="hint">
                        {routes.length} route{routes.length > 1 ? 's' : ''} for {MODE_VERB[plan.mode]}, leaving {when.now ? 'now' : 'at'} {plan.departure.label} ({plan.departure.dayType})
                        {plan.mode === 'car' ? '.' : <>, {plan.preference} choice{plan.maximumAllowedMinutes != null ? `, time limit ${plan.maximumAllowedMinutes} min` : ''}.</>}
                      </p>
                      <DataNotes notes={plan.dataNotes} />
                    </div>
                  )}
                </>
              )}
            </div>
          )}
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
