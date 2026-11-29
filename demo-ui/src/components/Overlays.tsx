// Floating pieces over the map: boot screen, server wake-up banner, toast, pick banner and the map buttons.

import { useEffect, useState } from 'react';
import { DEMO_FORCED, loadDemoIndex, useServerState } from '../api';
import { Floating, Icon, Logo } from './ui';

export function Boot({ error, onRetry }: { error: string | null; onRetry: () => void }) {
  return (
    <div className="boot" role="status" aria-live="polite">
      <div className="boot-inner">
        <div className="radar" aria-hidden="true" />
        <div className="brand brand-lg" style={{ color: '#fff' }}><Logo size={44} /> CrimeRadar <small className="brand-sub">demo</small></div>
        <div className={`boot-text${error ? ' boot-error' : ''}`}>{error ?? 'Loading the map of Seattle…'}</div>
        {error && <button className="btn btn-secondary" type="button" onClick={onRetry}>Try again</button>}
      </div>
    </div>
  );
}

export interface ToastState { id: number; message: string; actionLabel?: string; onAction?: () => void; duration: number }

export function Toast({ toast, onClose }: { toast: ToastState | null; onClose: () => void }) {
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(onClose, toast.duration);
    return () => window.clearTimeout(t);
  }, [toast, onClose]);
  if (!toast) return null;
  return (
    <Floating>
      <div className="toast" role="status" aria-live="polite" key={toast.id}>
        <span>{toast.message}</span>
        {toast.actionLabel && toast.onAction && (
          <button className="link" type="button" onClick={() => { onClose(); toast.onAction?.(); }}>{toast.actionLabel}</button>
        )}
      </div>
    </Floating>
  );
}

/** "Waking up the server…" while the free API host starts (requests retry by themselves). */
export function ServerBanner() {
  const { state, since } = useServerState();
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (state !== 'waking' && state !== 'down') return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [state]);
  const [recorded, setRecorded] = useState<string | null>(null);
  useEffect(() => {
    if (state === 'demo') void loadDemoIndex().then((i) => setRecorded(i ? i.recordedAt.slice(0, 10) : null));
  }, [state]);
  if (state === 'demo') {
    return (
      <div className="server-banner is-demo" role="status" aria-live="polite">
        <Icon name="alert" className="icon-sm" />
        <span><b>Offline demo mode:</b> showing answers saved from the live API{recorded ? ` on ${recorded}` : ''} for the
          scripted demo (Pike Place to Capitol Hill, parking at Lumen Field, the simulator presets).
          {DEMO_FORCED ? ' Open the page without ?demo=1 for live data.' : ' Live data comes back when the server answers.'}</span>
      </div>
    );
  }
  if (state !== 'waking' && state !== 'down') return null;
  const secs = Math.max(0, Math.round((now - since) / 1000));
  return (
    <div className={`server-banner${state === 'down' ? ' is-down' : ''}`} role="status" aria-live="polite">
      {state === 'waking' ? <span className="spinner" aria-hidden="true" /> : <Icon name="alert" className="icon-sm" />}
      <span>
        {state === 'waking'
          ? <><b>Waking up the server…</b> The free CrimeRadar API sleeps when idle and takes about a minute to start. Retrying ({secs} s).</>
          : <><b>The CrimeRadar API is not answering.</b> Check the connection; the next action will try again.</>}
      </span>
    </div>
  );
}

export function PickBanner({ label, onCancel }: { label: string | null; onCancel: () => void }) {
  if (!label) return null;
  return (
    <Floating>
      <div className="pick-banner" role="status">
        <Icon name="crosshair" className="icon-sm" /><span>{label}</span>
        <button className="link" type="button" onClick={onCancel}>Cancel</button>
      </div>
    </Floating>
  );
}

export function MapButtons({ threeD, onThreeD, onLocate, hidden3D }: { threeD: boolean; onThreeD: () => void; onLocate: () => void; hidden3D?: boolean }) {
  return (
    <Floating>
      <button className="map-btn" type="button" title="Show my location" aria-label="Show my location" onClick={onLocate}><Icon name="locate" /></button>
      {!hidden3D && (
        <button className="map-btn tilt-btn" type="button" title={threeD ? 'Back to 2D' : '3D view'} aria-label="3D view" aria-pressed={threeD} onClick={onThreeD}>3D</button>
      )}
    </Floating>
  );
}
