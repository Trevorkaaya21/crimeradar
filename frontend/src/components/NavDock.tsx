// The main navigation: the tabs of the panel. On a computer they stick out of its right edge like the index tabs of a notebook,
// and the open one is joined to the panel; on a phone they are a bar under the sheet. They are the only place that switches
// screens; the panel shows the content of the screen you are on. Each tab is a real link (#/screen), so the address always matches.

import type { CSSProperties, MouseEvent } from 'react';
import type { View } from '../lib/nav';
import { Floating, Icon } from './ui';

export interface WalkNav {
  practice: boolean;
  /** Time to the next check-in, like 4:32. Empty while the "Are you OK?" prompt is open. */
  left: string | null;
}

interface Props {
  view: View;
  onView: (v: View) => void;
  alertCount: number;
  /** A walk is on: the Walk with me item shows a live dot and the time to the next check-in. */
  walk: WalkNav | null;
  /** A call with Juno is on (it keeps going on other screens): the Walk with me item becomes "On call". */
  call: boolean;
  /** Trip guidance and survival mode own the screen. */
  hidden: boolean;
}

/** `short` is the word under the icon on a phone, where seven tabs share the width of the screen. */
const ITEMS: { view: View; icon: string; label: string; short: string }[] = [
  { view: 'explore', icon: 'map', label: 'Crime map', short: 'Map' },
  { view: 'directions', icon: 'route', label: 'Go somewhere', short: 'Route' },
  { view: 'parking', icon: 'car', label: 'Parking', short: 'Park' },
  { view: 'assistant', icon: 'message', label: 'Ask', short: 'Ask' },
  { view: 'walk', icon: 'walk', label: 'Walk with me', short: 'Walk' },
  { view: 'places', icon: 'shield', label: 'Safe places', short: 'Safe' },
  { view: 'alerts', icon: 'bell', label: 'Alerts', short: 'Alerts' },
];

export default function NavDock({ view, onView, alertCount, walk, call, hidden }: Props) {
  if (hidden) return null;
  // A plain click switches screens in the app. Ctrl, Cmd or middle click still opens the link in a new tab.
  const go = (v: View) => (e: MouseEvent) => {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    onView(v);
  };
  return (
    <Floating>
      <nav className="nav-dock" aria-label="Main">
        {ITEMS.map((it, i) => {
          const isWalk = it.view === 'walk';
          const isAlerts = it.view === 'alerts';
          const calling = isWalk && call;
          const label = calling && view !== 'walk' ? 'On call' : it.label;
          const short = calling && view !== 'walk' ? 'Call' : it.short;
          const name = isWalk && (walk || call)
            ? `Walk with me.${walk ? ` ${walk.practice ? 'Practice walk' : 'Walk'} is on${walk.left ? `, next check-in in ${walk.left}` : ''}.` : ''}${call ? ' On a call with Juno.' : ''}`
            : isAlerts && alertCount > 0 ? `Alerts, ${alertCount} active` : undefined;
          return (
            <a key={it.view} className={`nav-item${isWalk && walk?.left ? ' has-time' : ''}${calling ? ' is-calling' : ''}`} href={`#/${it.view}`} title={label}
              style={{ '--i': i } as CSSProperties}
              aria-label={name ?? label} aria-current={view === it.view ? 'page' : undefined} onClick={go(it.view)}>
              <span className="nav-ico">
                <Icon name={calling ? 'phone' : it.icon} />
                {isWalk && (walk || call) && <i className={`nav-live${calling ? ' is-call' : ''}`} aria-hidden="true" />}
                {isAlerts && alertCount > 0 && <b className="nav-badge" aria-hidden="true">{alertCount}</b>}
              </span>
              <span className="nav-label"><span className="nav-long">{label}</span><span className="nav-short">{short}</span></span>
              {isWalk && walk?.left && <span className="nav-time" aria-hidden="true">{walk.left}</span>}
            </a>
          );
        })}
      </nav>
    </Floating>
  );
}
