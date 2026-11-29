// The frosted panel: a left column on desktop, a bottom sheet on phones. Brand, server status, the top
// alert, the simulator link, the view tabs, the view, and the demo footer.

import { useEffect, useRef, type ReactNode } from 'react';
import { useServerState, type Alert } from '../api';
import { useSheet } from '../hooks/useSheet';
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
  const panelRef = useRef<HTMLElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const tabsRef = useRef<HTMLDivElement>(null);
  const { phone, size, setSize, toggle, grabProps } = useSheet(panelRef, bodyRef, 'peek');
  const now = seattleClock();
  const topAlert = alerts[0];
  const simHref = `${import.meta.env.BASE_URL}simulator.html`;

  // Keep the chosen tab in view in the scrolling tab row, and start each view at the top.
  useEffect(() => {
    tabsRef.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest', inline: 'center' });
    bodyRef.current?.scrollTo({ top: 0 });
  }, [view]);

  const pick = (v: View) => {
    onView(v);
    if (phone && size === 'min') setSize('peek');
  };
  // Typing on a phone: open the sheet fully so the field and its suggestions stay above the keyboard.
  const onFocus = (e: React.FocusEvent) => {
    if (phone && size !== 'full' && e.target instanceof HTMLElement && e.target.matches('input:not([type="range"]):not([type="checkbox"]):not([type="radio"]), textarea')) {
      setSize('full');
    }
  };

  return (
    <aside ref={panelRef} className={`panel size-${size}`} aria-label="CrimeRadar demo" onFocus={onFocus}>
      <div className="sheet-grab" {...grabProps} onClick={phone ? toggle : undefined}>
        <button className="sheet-handle" type="button" aria-label={size === 'full' ? 'Make the panel smaller' : 'Make the panel bigger'}
          aria-expanded={size === 'full'} />
        <header className="panel-head">
          <div className="brand"><Logo /> CrimeRadar <span className="brand-sub">demo</span></div>
          <span className="head-pills">
            <a className="sim-pill" href={simHref} title="Simulator: drop a simulated calamity on Seattle" aria-label="Open the simulator">
              <Icon name="test" className="icon-sm" />
            </a>
            <ServerPill />
          </span>
        </header>
      </div>
      {topAlert ? (
        <button className="alert-banner" type="button" style={{ '--sev': severityColor(topAlert.severity) } as React.CSSProperties} onClick={() => pick('alerts')}>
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
      <a className="test-cta" href={simHref}>
        <span className="test-ico" aria-hidden="true"><Icon name="test" className="icon-sm" /></span>
        <span><b>Test it: simulator</b> drop a simulated calamity on Seattle</span>
        <Icon name="chevron" className="icon-sm chev" />
      </a>
      <div className="tabs" role="tablist" aria-label="Views" ref={tabsRef}>
        {TABS.map((t) => (
          <button key={t.key} className="tab" role="tab" type="button" aria-selected={view === t.key} tabIndex={view === t.key ? 0 : -1}
            onClick={() => pick(t.key)}>
            {t.label}{t.key === 'alerts' && alerts.length > 0 && <span className="count">{alerts.length}</span>}
          </button>
        ))}
      </div>
      <div className="panel-body" ref={bodyRef}>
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
