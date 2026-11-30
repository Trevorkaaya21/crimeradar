// Floating pieces over the map: boot screen, toast, danger banner and pick banner.
// The controls (navigation, map tools, Help and You) are in NavDock, MapTools and TopBar.

import { useEffect } from 'react';
import { useRotating } from '../hooks/useRotating';
import type { DangerNotice } from '../lib/danger';
import { BRAND_LINE, LOADING_LINES } from '../lib/taglines';
import RadarScope from './art/RadarScope';
import { Floating, Icon } from './ui';

export function Boot({ error, onRetry }: { error: string | null; onRetry: () => void }) {
  const line = useRotating(LOADING_LINES.length, 1700);
  return (
    <div className="boot" role="status">
      <div className="boot-inner">
        <RadarScope className="boot-scope" />
        <div className="boot-word" aria-hidden="true">Crime<b>Radar</b></div>
        <span className="sr-only">CrimeRadar is loading.</span>
        {error
          ? <div className="boot-line boot-error" role="alert">{error}</div>
          : <div className="boot-line" key={line} aria-hidden="true">{LOADING_LINES[line]}</div>}
        {!error && <i className="boot-bar" aria-hidden="true" />}
        <p className="boot-tag" aria-hidden="true">{BRAND_LINE}</p>
        {error && <button className="btn btn-primary" type="button" onClick={onRetry}>Try again</button>}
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

export function DangerBanner({ notice, onClose }: { notice: DangerNotice | null; onClose: () => void }) {
  useEffect(() => {
    if (!notice) return;
    const t = window.setTimeout(onClose, 10000);
    return () => window.clearTimeout(t);
  }, [notice, onClose]);
  if (!notice) return null;
  return (
    <Floating>
      <div className="danger-banner" role="alert" key={notice.id}>
        <div className="d-icon"><Icon name="octagon" /></div>
        <div><b>{notice.title}</b><span>{notice.text}</span></div>
        <button className="btn btn-sm" type="button" onClick={onClose}>OK</button>
        <i className="banner-timer" aria-hidden="true" />
      </div>
    </Floating>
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
