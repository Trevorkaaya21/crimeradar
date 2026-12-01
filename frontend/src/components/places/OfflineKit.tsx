// The offline survival kit card on Safe places: save the nearest safe places for every emergency around you, then open
// them with no signal, with what to do, the distance and the direction from where you are, and the numbers to call.

import { useEffect, useState } from 'react';
import { api } from '../../api';
import { useApp } from '../../context';
import { formatDistance, walkTime } from '../../lib/format';
import { distM } from '../../lib/geo';
import { EMERGENCY_NUMBERS, guidanceFor } from '../../lib/guidance';
import { kindColor } from '../../lib/hazards';
import { buildKit, kitIsFar, kitStops, loadKit, saveKit, type Kit } from '../../lib/offlineKit';
import { Icon } from '../ui';

export function useOnline(): boolean {
  const [online, setOnline] = useState(() => (typeof navigator === 'undefined' ? true : navigator.onLine));
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener('online', on);
    window.addEventListener('offline', off);
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', off); };
  }, []);
  return online;
}

const tel = (n: string) => `tel:${n.replace(/[^\d+]/g, '')}`;
const savedWhen = (t: number) => new Date(t).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

/** `unreachable`: the live safe places could not load (no signal, or the server is down), so the kit opens by itself. */
export default function OfflineKit({ hazard, unreachable }: { hazard: string; unreachable: boolean }) {
  const { location, hazards, toast } = useApp();
  const online = useOnline();
  const [kit, setKit] = useState<Kit | null>(loadKit);
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const needed = !online || unreachable;
  const shown = open || (needed && !!kit);

  const save = async () => {
    if (!location) { toast('Set your location first, then save the kit for that place.'); return; }
    setSaving(true);
    try {
      const keys = hazards.map((h) => h.key);
      const made = await buildKit(location, keys, (h) => api.nearestSafePlaces(location.lat, location.lng, h, 3).then((d) => d.places));
      if (!saveKit(made)) throw new Error('This browser would not store the kit (private mode or full storage).');
      setKit(made);
      setOpen(true);
      toast(`Saved: ${Object.keys(made.places).length} safe places for ${Object.keys(made.byHazard).length} kinds of emergency. They open with no signal.`);
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Could not save the kit.');
    } finally {
      setSaving(false);
    }
  };

  const g = guidanceFor(hazard);
  const stops = kit ? kitStops(kit, hazard, location) : [];
  return (
    <div className={`section offline-kit${needed ? ' is-needed' : ''}`}>
      <div className="section-title">
        <span><Icon name="lifebuoy" className="icon-sm" /> Offline survival kit</span>
        {kit && <small>saved {savedWhen(kit.savedAt)}</small>}
      </div>
      {needed && <p className="ok-banner" role="status">{kit ? 'No connection to the live safe places: showing your saved kit.' : 'No connection, and no kit saved on this device yet. Call 911 in an emergency.'}</p>}
      {!kit && !needed && <p className="hint">Save the nearest safe places for every kind of emergency, with what to do, so they still work with no signal.</p>}
      {kit && location && kitIsFar(kit, location) && <p className="hint">This kit was made about {formatDistance(distM(kit.at, location))} from here. Update it where you are now.</p>}
      <div className="btn-row">
        {kit && !needed && (
          <button className="btn btn-secondary btn-sm" type="button" aria-expanded={shown} onClick={() => setOpen(!open)}>
            <Icon name={shown ? 'x' : 'shield'} className="icon-sm" />{shown ? 'Close kit' : 'Open kit'}
          </button>
        )}
        {online && (
          <button className="btn btn-secondary btn-sm" type="button" disabled={saving || !location} onClick={() => void save()}>
            <Icon name="check" className="icon-sm" />{saving ? 'Saving…' : kit ? 'Update for here' : 'Save for offline'}
          </button>
        )}
      </div>

      {kit && shown && (
        <div className="kit-body">
          <p className="route-why"><b>Now: </b>{g.now}</p>
          <ol className="kit-steps">{g.steps.slice(0, 4).map((s) => <li key={s}>{s}</li>)}</ol>
          <ul className="safe-list">
            {stops.map((p) => (
              <li key={p.id}>
                <span className="place-sum">
                  <span className="place-name">{p.name || p.kindLabel}</span>
                  <span className="place-meta">
                    <span className="kind-dot" style={{ background: kindColor(p.kind) }} aria-hidden="true" />
                    {p.kindLabel} · {formatDistance(p.distanceM)} {p.direction} · ~{walkTime(p.distanceM)} walk
                  </span>
                  {p.address && <span className="place-extra">{p.address}</span>}
                </span>
                {p.phone && <a className="btn btn-secondary btn-sm" href={tel(p.phone)}><Icon name="phone" className="icon-sm" />Call</a>}
              </li>
            ))}
          </ul>
          {!stops.length && <p className="hint">No saved places for this emergency. Follow official instructions.</p>}
          <p className="hint">Straight-line distance and direction from {location ? 'where you are' : 'where the kit was saved'}.</p>
          <div className="kit-numbers">
            {EMERGENCY_NUMBERS.map((n) => <a key={n.number} className="quick-btn" href={tel(n.number)}><Icon name="phone" className="icon-sm" />{n.label}: {n.number}</a>)}
          </div>
        </div>
      )}
    </div>
  );
}
