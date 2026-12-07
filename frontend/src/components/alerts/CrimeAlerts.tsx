// Crime alerts, at the top of the Alerts screen: crimes reported by CrimeRadar users (unverified, kept a day),
// "scenes of violence" from Seattle Fire's live 911 dispatches, and Seattle Police 911 crime calls (published a
// few days late). Each says where it came from and how old it is.

import { useState } from 'react';
import { apiUrl } from '../../api';
import { useApp } from '../../context';
import type { Live } from '../../hooks/useLive';
import { formatDistance } from '../../lib/format';
import { distM } from '../../lib/geo';
import { agoText, type CrimeAlert } from '../../lib/reports';
import More from '../More';
import { Icon } from '../ui';

const SOURCE: Record<CrimeAlert['source'], string> = {
  report: 'Reported by a CrimeRadar user · unverified',
  fire: 'Seattle Fire 911 dispatch · live',
  police: 'Seattle Police 911 call',
};
const RECENT_H = 24;

interface Props {
  live: Live;
  onShow: (a: CrimeAlert) => void;
  onReport: () => void;
}

export default function CrimeAlerts({ live, onShow, onReport }: Props) {
  const { location, toast } = useApp();
  const [showPolice, setShowPolice] = useState(false);
  const [notify, setNotify] = useState(() => (typeof Notification === 'undefined' ? 'unsupported' : Notification.permission));
  const now = Date.now();
  const recent = live.crimes.filter((a) => a.source !== 'police' && now - Date.parse(a.time) < RECENT_H * 3600_000);
  const police = live.crimes.filter((a) => a.source === 'police');
  const sorted = location ? [...recent].sort((a, b) => {
    // Newest first, but anything within 1 km of you comes before the rest of the city.
    const near = (x: CrimeAlert) => (distM(location, x) <= 1000 ? 0 : 1);
    return near(a) - near(b) || Date.parse(b.time) - Date.parse(a.time);
  }) : recent;

  const askNotify = async () => {
    try { setNotify(await Notification.requestPermission()); } catch { setNotify('denied'); }
  };
  const act = (fn: () => Promise<void>, done: string) => () => {
    fn().then(() => toast(done)).catch((e: Error) => toast(e.message || 'That did not work. Try again.'));
  };

  return (
    <div className="section crime-alerts">
      <div className="section-title"><span>Crime alerts</span>{recent.length > 0 && <small>{recent.length} in the last day</small>}</div>
      <div className="btn-row crime-actions">
        <button className="btn btn-danger btn-sm" type="button" onClick={onReport}><Icon name="flag" className="icon-sm" />Report a crime</button>
        {notify === 'default' && <button className="btn btn-secondary btn-sm" type="button" onClick={() => void askNotify()}><Icon name="bell" className="icon-sm" />Alert me in the background</button>}
      </div>
      {live.localOnly && (
        <p className="hint stale">The reports server is not reachable right now, so new reports stay on this device and live 911 dispatches can't load.</p>
      )}
      {live.loading && !live.feed && !live.localOnly && <div className="skeleton skeleton-sm" aria-hidden="true" />}
      {live.feed && sorted.length === 0 && (
        <p className="ok-note"><Icon name="shield" className="icon-sm" />No crimes reported by users or 911 in the last day.</p>
      )}
      <ul className="crime-list">
        {sorted.map((a) => <CrimeCard key={a.id} alert={a} now={now} onShow={onShow}
          mine={live.mine.has(a.id)} onFlag={act(() => live.flag(a.id), 'Marked as not accurate. Thank you.')}
          onRemove={act(() => live.remove(a.id), 'Your report was removed.')} />)}
      </ul>
      {police.length > 0 && (
        <details className="police-calls" open={showPolice} onToggle={(e) => setShowPolice((e.target as HTMLDetailsElement).open)}>
          <summary>{police.length} Seattle Police 911 crime calls from the last week</summary>
          <p className="hint">The city publishes police calls a few days late. Calls about homes and people in crisis are left out.</p>
          {showPolice && (
            <ul className="crime-list compact">
              {police.slice(0, 60).map((a) => <CrimeCard key={a.id} alert={a} now={now} onShow={onShow} mine={false} />)}
            </ul>
          )}
        </details>
      )}
      <p className="hint">User reports are unverified. In danger? Call 911.</p>
      <More label="About crime alerts">
        <p className="hint fresh-line">
          {live.feed ? <>Checked {agoText(live.feed.updatedAt)}, every 30 seconds. </> : null}
          User reports are kept for 24 hours.
        </p>
      </More>
    </div>
  );
}

function CrimeCard({ alert: a, now, onShow, mine, onFlag, onRemove }: {
  alert: CrimeAlert; now: number; onShow: (a: CrimeAlert) => void; mine: boolean; onFlag?: () => void; onRemove?: () => void;
}) {
  const { location } = useApp();
  const r = a.report;
  const fresh = now - Date.parse(a.time) < 30 * 60_000;
  return (
    <li className={`crime-card src-${a.source}${fresh ? ' is-fresh' : ''}`}>
      <div className="crime-top">
        <span className="crime-dot" aria-hidden="true" />
        <div className="crime-main">
          <b>{a.title}</b>
          <span className="crime-meta">{agoText(a.time, now)}{location ? ` · ${formatDistance(distM(location, a))} away` : ''}{a.detail ? ` · ${a.detail}` : ''}</span>
        </div>
        {a.avoid && <span className="tag tag-warn">Avoid</span>}
      </div>
      {r?.photoUrl && <img className="crime-photo" src={r.photoUrl.startsWith('data:') ? r.photoUrl : apiUrl(r.photoUrl)} alt={`Photo from the report: ${a.title}`} loading="lazy" />}
      {r?.story && <p className="crime-story">{r.story}</p>}
      <div className="crime-foot">
        <span className="crime-src">{r?.localOnly ? 'Only on this device' : SOURCE[a.source]}{r ? ` · ${r.reporter}` : ''}</span>
        <span className="crime-btns">
          <button className="link" type="button" onClick={() => onShow(a)}>Show on map</button>
          {r && !mine && !r.localOnly && onFlag && <button className="link" type="button" onClick={onFlag}>Not accurate</button>}
          {r && mine && onRemove && <button className="link" type="button" onClick={onRemove}>Remove</button>}
        </span>
      </div>
    </li>
  );
}
