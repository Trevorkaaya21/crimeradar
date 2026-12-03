// "You" menu (kept in this browser): usual travel mode, safety vs speed, danger alerts, saved places, trip history and data info.

import { useEffect, useRef } from 'react';
import type { Session } from '../lib/session';
import { useApp } from '../context';
import { DEMO_FORCED, useServerState } from '../api';
import { formatDistance, fmtDate, relativeTime } from '../lib/format';
import { useReturnFocus } from '../lib/layerStore';
import { SATELLITE_AVAILABLE } from '../lib/map/style';
import { Icon, KIND_ICON, LevelBadge, MODE_ICON } from './ui';

const MODES = ['walk', 'bike'] as const;
const MODE_LABEL = { walk: 'Walk', bike: 'Bike' } as const;

export default function AccountMenu({ open, onClose, onTrip, session, onSignOut }: {
  open: boolean; onClose: () => void; onTrip: (to: { lat: number; lng: number; name: string }) => void;
  session: Session | null; onSignOut: () => void;
}) {
  const { prefs, setPrefs, places, setPlaces, trips, meta, toast, easy, setEasy, satellite, setSatellite } = useApp();
  const { state } = useServerState();
  const ref = useRef<HTMLDivElement>(null);
  useReturnFocus(open);

  useEffect(() => {
    if (!open) return;
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    const down = (e: PointerEvent) => {
      const t = e.target as Node;
      if (ref.current?.contains(t) || (t as Element).closest?.('.avatar')) return;
      onClose();
    };
    document.addEventListener('keydown', key);
    document.addEventListener('pointerdown', down, true);
    ref.current?.querySelector<HTMLElement>('input, button')?.focus();
    return () => { document.removeEventListener('keydown', key); document.removeEventListener('pointerdown', down, true); };
  }, [open, onClose]);

  if (!open) return null;
  const order = { home: 0, work: 1, saved: 2 };
  const remove = (id: string) => {
    const gone = places.find((p) => p.id === id);
    setPlaces(places.filter((p) => p.id !== id));
    if (gone) toast(`Removed ${gone.label}.`, { actionLabel: 'Undo', onAction: () => setPlaces([...places]) });
  };

  return (
    <div className="account-menu" role="dialog" aria-label="Your settings" ref={ref}>
      <div className="account-head">
        <span className="avatar-lg" aria-hidden="true"><Icon name="user" /></span>
        <div style={{ flex: 1, minWidth: 0 }}><b>{session ? `Signed in as ${session.name}` : 'Your places and settings'}</b><span>Places and settings stay in this browser</span></div>
        <button className="icon-btn" type="button" aria-label="Close" onClick={onClose}><Icon name="x" /></button>
      </div>
      <div>
        <div className="section-title"><span>How I usually travel</span></div>
        <div className="seg" role="radiogroup" aria-label="Usual travel mode">
          {MODES.map((m) => (
            <label key={m}>
              <input type="radio" name="pref-mode" checked={prefs.mode === m} onChange={() => setPrefs({ ...prefs, mode: m })} />
              <span><Icon name={MODE_ICON[m]} className="icon-sm" />{MODE_LABEL[m]}</span>
            </label>
          ))}
        </div>
      </div>
      <div className="menu-section switch-row">
        <div><b>Easy mode</b><p className="hint" style={{ margin: '2px 0 0' }}>A short Home screen and simple words. Turn it off for the detailed view.</p></div>
        <label className="toggle"><input type="checkbox" checked={easy} aria-label="Easy mode" onChange={(e) => setEasy(e.target.checked)} /><span /></label>
      </div>
      {SATELLITE_AVAILABLE && (
        <div className="menu-section switch-row">
          <div><b>Satellite view</b><p className="hint" style={{ margin: '2px 0 0' }}>Real pictures from above, with 3D buildings on top.</p></div>
          <label className="toggle"><input type="checkbox" checked={satellite} aria-label="Satellite view" onChange={(e) => setSatellite(e.target.checked)} /><span /></label>
        </div>
      )}
      <div className="menu-section switch-row">
        <div><b>Danger alerts</b><p className="hint" style={{ margin: '2px 0 0' }}>Warn me before I enter a high-risk block. Uses my location in Seattle, only if I already allowed it.</p></div>
        <label className="toggle"><input type="checkbox" checked={prefs.alerts} aria-label="Danger alerts" onChange={(e) => setPrefs({ ...prefs, alerts: e.target.checked })} /><span /></label>
      </div>
      <div className="menu-section">
        <div className="section-title"><span>Saved places</span></div>
        <ul className="place-list">
          {!places.length && <li style={{ display: 'block' }}><span className="hint">No saved places yet. Tap the star next to a destination to save it.</span></li>}
          {[...places].sort((a, b) => order[a.kind] - order[b.kind]).map((p) => (
            <li key={p.id}>
              <span className="s-icon"><Icon name={KIND_ICON[p.kind] ?? 'star'} className="icon-sm" /></span>
              <span style={{ minWidth: 0 }}><div className="p-name">{p.label}</div><div className="p-addr">{p.address}</div></span>
              <button className="icon-btn" type="button" aria-label={`Remove ${p.label}`} onClick={() => remove(p.id)}><Icon name="trash" className="icon-sm" /></button>
            </li>
          ))}
        </ul>
      </div>
      <div className="menu-section">
        <div className="section-title"><span>Trip history</span></div>
        <ul className="place-list">
          {!trips.length && <li style={{ display: 'block' }}><span className="hint">Trips you start or simulate appear here.</span></li>}
          {trips.slice(0, 8).map((t) => (
            <li key={t.id}>
              <span className="s-icon"><Icon name={MODE_ICON[t.mode]} className="icon-sm" /></span>
              <button className="trip-row" type="button" onClick={() => onTrip({ lat: t.toLat, lng: t.toLng, name: t.toLabel })}>
                <div className="p-name">{t.toLabel}</div>
                <div className="p-addr">from {t.fromLabel} · {formatDistance(t.distanceMeters)} · {relativeTime(t.createdAt)}</div>
              </button>
              {t.riskLevel === 'unknown' || t.riskScore == null
                ? <span className="hint" style={{ margin: 0 }}>Not scored</span>
                : <LevelBadge level={t.riskLevel} text={String(t.riskScore)} />}
            </li>
          ))}
        </ul>
      </div>
      <div className="menu-section">
        <div className="section-title"><span>About the data</span></div>
        <p className="hint" style={{ margin: 0 }}>
          {DEMO_FORCED || state === 'demo' ? 'Saved demo answers from the CrimeRadar API (no live data)' : state === 'down' ? 'The CrimeRadar API is not answering' : 'Live: the CrimeRadar API'}.
          {meta ? ` Seattle Police reports from ${fmtDate(meta.history.from)} to ${fmtDate(meta.history.to)}, data as of ${fmtDate(meta.dataAsOf)}. Risk model: ${meta.model}.` : ''}
          {' '}Reported crime only, not a guarantee of safety.
        </p>
      </div>
      <div className="menu-section">
        <button className="btn btn-secondary btn-sm" type="button" onClick={() => { onClose(); onSignOut(); }}><Icon name="user" className="icon-sm" />Sign out</button>
      </div>
    </div>
  );
}
