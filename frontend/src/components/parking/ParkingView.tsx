// Parking: public lots near a destination ranked by car break-ins and thefts during your stay, plus the walk to the door
// (POST /api/parking). P1 to P3 pins on the map, the reason and the evidence for each, and the OpenStreetMap credit the API returns.

import { useEffect, useMemo, useState } from 'react';
import { api, errorMessage, type ParkingResult, type ParkingSpot } from '../../api';
import { useApp } from '../../context';
import { isDarkHour, leaveAtIso, nextQuarter, seattleClock } from '../../lib/clock';
import { isAbort } from '../../lib/format';
import { inSeattle } from '../../lib/geo';
import { LEVEL_COLOR } from '../../lib/map/style';
import type { Place } from '../../lib/places';
import { DataNotes } from '../directions/DirectionsView';
import PlaceBox from '../directions/PlaceBox';
import { EvidenceLine } from '../directions/RouteCard';
import { useSuggestions } from '../directions/useSuggestions';
import { Icon, LevelBadge, Ring } from '../ui';

const STAYS = [30, 60, 120, 180, 240, 480];
const stayLabel = (m: number) => (m < 60 ? `${m} min` : `${m / 60} h`);

export interface ParkState { near: Place | null; when: { now: boolean; time: string }; stay: number }
export const initialPark = (): ParkState => ({ near: null, when: { now: true, time: nextQuarter() }, stay: 120 });

type Phase = { kind: 'empty' } | { kind: 'loading' } | { kind: 'outside' } | { kind: 'error'; message: string } | { kind: 'ready'; data: ParkingResult };

export default function ParkingView({ park, setPark, onDirections }: {
  park: ParkState;
  setPark: (fn: (s: ParkState) => ParkState) => void;
  onDirections: (from: Place, to: Place) => void;
}) {
  const app = useApp();
  const { ctrl } = app;
  const { near, when, stay } = park;
  const [phase, setPhase] = useState<Phase>({ kind: 'empty' });
  const [selected, setSelected] = useState(0);
  const [retry, setRetry] = useState(0);
  const suggestions = useSuggestions();
  const set = (patch: Partial<ParkState>) => setPark((s) => ({ ...s, ...patch }));
  const arriveAt = useMemo(() => (when.now ? 'now' : leaveAtIso(when.time)), [when.now, when.time]); // fixed when picked
  const data = phase.kind === 'ready' ? phase.data : null;

  useEffect(() => {
    if (!near) { setPhase({ kind: 'empty' }); return; }
    if (!inSeattle(near.lat, near.lng)) { setPhase({ kind: 'outside' }); return; }
    const c = new AbortController();
    setPhase({ kind: 'loading' });
    api.parking({ near, arriveAt, stayMinutes: stay, limit: 3 }, c.signal)
      .then((d) => {
        setSelected(0);
        setPhase({ kind: 'ready', data: d });
        ctrl.fit([[near.lat, near.lng], ...d.spots.map((s) => [s.lat, s.lng] as [number, number])], 16.2);
      })
      .catch((e) => { if (!isAbort(e) && !c.signal.aborted) setPhase({ kind: 'error', message: errorMessage(e, 'parking') }); });
    return () => c.abort();
  }, [near, arriveAt, stay, retry]);

  // The map: the light of the arrival hour, the destination and the pins P1 to P3.
  useEffect(() => {
    const hour = when.now ? seattleClock().hour : Number(when.time.slice(0, 2));
    ctrl.setDark(isDarkHour(hour));
  }, [ctrl, when]);
  useEffect(() => { ctrl.setEndpoints(null, near); if (near && !data) ctrl.flyTo(near.lat, near.lng, 15.5); }, [ctrl, near]);
  useEffect(() => {
    ctrl.setParking((data?.spots ?? []).map((s) => ({ id: s.id, lat: s.lat, lng: s.lng, title: `${s.id}: ${s.name}` })), selected, setSelected);
  }, [ctrl, data, selected]);
  useEffect(() => () => { ctrl.setParking([]); ctrl.setEndpoints(null, null); }, [ctrl]);

  // Directions to a parking spot: from where the user is now, by car.
  const directions = (s: ParkingSpot) => {
    const to: Place = { name: `${s.id}: ${s.name}`, detail: 'Parking', lat: s.lat, lng: s.lng, kind: 'pin' };
    const go = (here: { lat: number; lng: number }) =>
      onDirections({ name: 'My location', detail: 'Your location', lat: here.lat, lng: here.lng, kind: 'gps' }, to);
    if (app.location) go(app.location);
    else app.locate().then(go).catch((e: Error) => app.toast(e.message));
  };

  const pick = () => app.startPick('Tap the map where you are going', (q) => set({ near: { name: 'Pinned point', detail: `${q.lat.toFixed(4)}, ${q.lng.toFixed(4)}`, lat: q.lat, lng: q.lng, kind: 'pin' } }));
  const onPick = (p: Place) => {
    if (p.kind === 'gps' && p.lat === 0) {
      if (app.location) set({ near: { name: 'My location', detail: 'Your location', lat: app.location.lat, lng: app.location.lng, kind: 'gps' } });
      else app.locate().then((l) => set({ near: { name: 'My location', detail: 'Your location', lat: l.lat, lng: l.lng, kind: 'gps' } })).catch((e: Error) => app.toast(e.message));
      return;
    }
    if (p.kind === 'pin' && p.lat === 0) { pick(); return; }
    set({ near: p });
  };

  return (
    <section aria-label="Parking">
      <div className="section">
        <div className="section-title"><span>Where to park</span><small>ranked by car break-ins during your stay</small></div>
        <div className="trip-form trip-form-single">
          <PlaceBox label="Destination" placeholder="Where are you going?" markerClass="marker-to" value={near}
            local={(q) => suggestions(q, false)} onPick={onPick}
            actions={<button className="icon-btn" type="button" title="Pick on the map" aria-label="Pick the destination on the map" onClick={pick}><Icon name="crosshair" /></button>} />
        </div>
      </div>
      <div className="options-row">
        <div className="time-row">
          <div className="seg" role="radiogroup" aria-label="Arrival time">
            <label><input type="radio" name="arrive" checked={when.now} onChange={() => set({ when: { ...when, now: true } })} /><span>Arrive now</span></label>
            <label><input type="radio" name="arrive" checked={!when.now} onChange={() => set({ when: { ...when, now: false } })} /><span>Arrive at…</span></label>
          </div>
          {!when.now && (
            <>
              <label className="sr-only" htmlFor="arrive-time">Arrival time</label>
              <input className="time-input" id="arrive-time" type="time" step={900} value={when.time} onChange={(e) => e.target.value && set({ when: { now: false, time: e.target.value } })} />
            </>
          )}
        </div>
        <label className="field field-inline">
          <span>Staying</span>
          <select className="input" value={stay} onChange={(e) => set({ stay: Number(e.target.value) })}>
            {STAYS.map((m) => <option key={m} value={m}>{stayLabel(m)}</option>)}
          </select>
        </label>
      </div>

      <div className="routes" aria-live="polite">
        {phase.kind === 'empty' && (
          <div className="empty"><Icon name="car" /><b>Park where cars are broken into less</b>Choose your destination. CrimeRadar ranks public lots within
            600 m by car break-ins and thefts during the hours you are parked, plus the walk to the door.
            <button className="btn btn-secondary btn-sm" type="button" onClick={() => set({ near: { name: 'Lumen Field', detail: 'Example destination', lat: 47.5952, lng: -122.3316, kind: 'landmark' } })}>Try Lumen Field</button>
          </div>
        )}
        {phase.kind === 'outside' && <div className="empty"><Icon name="info" /><b>CrimeRadar covers Seattle only.</b>Pick a destination inside the city.</div>}
        {phase.kind === 'loading' && (<><p className="hint">Ranking parking near {near?.name}…</p>{[0, 1, 2].map((i) => <div key={i} className="skeleton skeleton-sm" aria-hidden="true" />)}</>)}
        {phase.kind === 'error' && (
          <div className="inline-error" role="alert">
            <b>Could not rank parking</b><span>{phase.message}</span>
            <button className="btn btn-secondary btn-sm" type="button" onClick={() => setRetry((n) => n + 1)}>Try again</button>
          </div>
        )}
        {data && (
          <>
            <p className="hint" style={{ margin: '0 0 2px' }}>
              {data.spots.length} of {data.candidates} {data.source === 'osm-lots' ? 'mapped lots' : 'street blocks'} within {data.radiusM} m,
              parked {data.arriveLabel} to {data.leaveLabel}.
            </p>
            {data.spots.length === 0 && <p className="hint">No parking found near there.</p>}
            {data.spots.map((s, i) => (
              <div key={s.id} className="route-card park-card" role="button" tabIndex={0} aria-pressed={i === selected}
                style={{ '--route-color': LEVEL_COLOR[s.level] } as React.CSSProperties}
                onClick={() => { setSelected(i); ctrl.flyTo(s.lat, s.lng, 17); }}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSelected(i); ctrl.flyTo(s.lat, s.lng, 17); } }}>
                <div className="route-top">
                  <span className="park-badge">{s.id}</span>
                  <div className="route-head">
                    <div className="route-name"><span>{s.name}</span></div>
                    <div className="route-mid"><span className="tag tag-plain">{s.type}</span><LevelBadge level={s.level} /></div>
                  </div>
                  <div className="route-time"><b>{s.walkMinutes} min</b><span>walk · {s.walkMeters} m</span></div>
                </div>
                <div className="route-mid park-reason">
                  <Ring value={s.score} size={40} stroke={5} color={LEVEL_COLOR[s.level]} />
                  <span>{s.reason}.</span>
                </div>
                <EvidenceLine evidence={s.evidence} what="car break-ins and thefts" />
                {(s.fee || s.access || s.capacity || s.osmRef) && (
                  <p className="hint" style={{ margin: 0 }}>
                    {[s.fee && `Fee: ${s.fee}`, s.access && `Access: ${s.access}`, s.capacity && `Capacity: ${s.capacity}`].filter(Boolean).join(' · ')}
                    {s.osmRef && <> {' '}<a href={`https://www.openstreetmap.org/${s.osmRef}`} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>View on OpenStreetMap ↗</a></>}
                  </p>
                )}
                <button className="btn btn-primary btn-sm" type="button"
                  onClick={(e) => { e.stopPropagation(); directions(s); }}>
                  <Icon name="route" className="icon-sm" />Directions
                </button>
              </div>
            ))}
            {data.attribution && <p className="hint attribution">Parking data: {data.attribution}</p>}
            <DataNotes notes={data.dataNotes} />
          </>
        )}
      </div>
    </section>
  );
}
