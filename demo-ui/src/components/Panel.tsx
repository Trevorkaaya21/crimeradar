// The frosted panel: a left column on desktop, a bottom sheet on phones. Brand, server status, the top
// alert, the simulator link, the view tabs, the view, and the demo footer.

import { useState, type ReactNode } from 'react';
import { useServerState, type Alert } from '../api';
import { clockLabel, greeting, seattleClock } from '../lib/clock';
import { severityColor } from '../lib/format';
import { Icon, Logo } from './ui';

export type View = 'explore' | 'directions' | 'parking' | 'assistant' | 'alerts' | 'places';
export const TABS: { key: View; label: string }[] = [
  { key: 'explore', label: 'Explore' },
  { key: 'directions', label: 'Directions' },
  { key: 'parking', label: 'Parking' },
  { key: 'assistant', label: 'Assistant' },
  { key: 'alerts', label: 'Alerts' },
  { key: 'places', label: 'Safe places' },
];

interface Props {
  view: View;
  onView: (v: View) => void;
  alerts: Alert[];
  children: ReactNode;
}

export function ServerPill() {
  const { state } = useServerState();
  const label = state === 'awake' ? 'Live API' : state === 'waking' ? 'Waking up' : state === 'down' ? 'API offline'
    : state === 'demo' ? 'Saved answers' : 'Connecting';
  const title = state === 'awake' ? 'Connected to the CrimeRadar API.'
    : state === 'waking' ? 'The free server sleeps when idle and takes about a minute to wake up.'
      : state === 'down' ? 'The CrimeRadar API did not answer. Requests will try again.'
        : state === 'demo' ? 'Offline demo mode: answers saved from the live API.' : 'Connecting to the CrimeRadar API…';
  return (
    <span className="mode-pill" title={title}>
      <span className={state === 'awake' ? 'live-dot' : 'live-dot is-offline'} aria-hidden="true" />{label}
    </span>
  );
}

export default function Panel({ view, onView, alerts, children }: Props) {
  const [expanded, setExpanded] = useState(false);
  const now = seattleClock();
  const topAlert = alerts[0];

  return (
    <aside className={`panel${expanded ? ' is-expanded' : ''}`} aria-label="CrimeRadar demo">
      <button className="sheet-handle" type="button" aria-label={expanded ? 'Collapse panel' : 'Expand panel'} aria-expanded={expanded} onClick={() => setExpanded(!expanded)} />
      <header className="panel-head">
        <div className="brand"><Logo /> CrimeRadar <span className="brand-sub">demo</span></div>
        <span className="head-pills"><ServerPill /></span>
      </header>
      {topAlert ? (
        <button className="alert-banner" type="button" style={{ '--sev': severityColor(topAlert.severity) } as React.CSSProperties} onClick={() => onView('alerts')}>
          <Icon name="alert" className="icon-sm" />
          <span className="banner-text">
            {topAlert.demo && <b className="demo-tag">DEMO</b>}
            {topAlert.headline || topAlert.event}
            {alerts.length > 1 && <small> +{alerts.length - 1} more</small>}
          </span>
        </button>
      ) : (
        <p className="greeting">
          {greeting(now.hour)}. It is {clockLabel(now.hour, now.minute)} on a {now.weekend ? 'weekend' : 'weekday'} in Seattle.
          CrimeRadar filters crime reports for what you are doing and when.
        </p>
      )}
      <a className="test-cta" href={`${import.meta.env.BASE_URL}simulator.html`}>
        <span className="test-ico" aria-hidden="true"><Icon name="test" className="icon-sm" /></span>
        <span><b>Test it: simulator</b> drop a simulated calamity on Seattle</span>
        <Icon name="chevron" className="icon-sm chev" />
      </a>
      <div className="tabs" role="tablist" aria-label="Views">
        {TABS.map((t) => (
          <button key={t.key} className="tab" role="tab" type="button" aria-selected={view === t.key} tabIndex={view === t.key ? 0 : -1}
            onClick={() => { onView(t.key); }}>
            {t.label}{t.key === 'alerts' && alerts.length > 0 && <span className="count">{alerts.length}</span>}
          </button>
        ))}
      </div>
      <div className="panel-body">
        {children}
        <footer className="panel-foot demo-foot">
          <span className="demo-label">Demo version</span>
          <p>Temporary demo UI for the CrimeRadar API. The team app lives in frontend/.</p>
          <p><b>Not a replacement for 911 or official alerts.</b> Scores describe reported crime at a place and time, not
            how safe a place or its people are.</p>
          <p>Map data © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap contributors</a>,
            tiles by <a href="https://openfreemap.org" target="_blank" rel="noreferrer">OpenFreeMap</a>, terrain: AWS Terrain Tiles.
            Crime data: Seattle Police Department open data.</p>
        </footer>
      </div>
    </aside>
  );
}
