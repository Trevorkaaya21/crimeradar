// Easy mode home: a greeting, the time (keys and the Day Dial), one plain sentence about the map at that hour, and big buttons for the
// things people come to do: plan a safe trip, find parking, ask in plain words, and see the crime map. Choose an hour: the map behind the
// panel takes the light of that hour and draws its blocks (the lens you chose on the crime map; walking at first). The screens are the
// tabs on the edge of the panel, so Home only has the buttons that start a task.

import { useEffect, useMemo, useState } from 'react';
import { errorMessage, type Heatmap } from '../../api';
import { useApp } from '../../context';
import { greeting, hourLabel, isDarkHour, seattleClock } from '../../lib/clock';
import { goNow, setExplore, useExplore } from '../../lib/exploreStore';
import { blockStats } from '../../lib/blocks';
import { loadHeatmap } from '../../lib/heatmap';
import { daysWord } from '../../lib/insights';
import type { View } from '../../lib/nav';
import TimeCard from '../dial/TimeCard';
import ExploreLegend from '../explore/ExploreLegend';
import { Icon } from '../ui';

const TILES: { view: View; icon: string; title: string; sub: string }[] = [
  { view: 'directions', icon: 'route', title: 'Plan a trip', sub: 'Compare routes for your time' },
  { view: 'parking', icon: 'car', title: 'Find parking', sub: 'Where a car is safest' },
  { view: 'assistant', icon: 'message', title: 'Ask in words', sub: 'Is it safe to walk there?' },
];

export default function EasyHome({ onGo, onDemo }: { onGo: (v: View) => void; onDemo?: (hazard: string) => void }) {
  const { ctrl, meta } = useApp();
  const { lens, dayType, hour } = useExplore();
  const [data, setData] = useState<Heatmap | null>(null);
  const [error, setError] = useState<string | null>(null);
  const lensMeta = meta?.lenses.find((l) => l.key === lens) ?? null;
  const peak = lensMeta?.peakHour[dayType] ?? null;

  // The blocks of the lens at this hour (the answers are kept and shared with the crime map).
  useEffect(() => {
    const c = new AbortController();
    const timer = window.setTimeout(() => {
      setError(null);
      loadHeatmap(lens, dayType, hour, 'elevated', c.signal)
        .then(setData)
        .catch((e) => { if (!c.signal.aborted) setError(errorMessage(e, 'the risk map')); });
    }, 160);
    return () => { window.clearTimeout(timer); c.abort(); };
  }, [lens, dayType, hour]);
  const stats = useMemo(() => blockStats(data), [data]);

  // The map follows the choice: the light of the hour (a day map in the morning, dusk in the evening) and the blocks of that hour.
  useEffect(() => {
    ctrl.setDark(isDarkHour(hour));
    ctrl.setRiskMode('flat');
  }, [ctrl, hour]);
  useEffect(() => { ctrl.setRisk(data); }, [ctrl, data]);
  useEffect(() => () => { ctrl.setRisk(null); ctrl.setRiskMode('none'); }, [ctrl]);

  const label = lensMeta?.label.toLowerCase() ?? 'crime reports';
  return (
    <div className="ez-home">
      <h1 className="ez-hello">{greeting(seattleClock().hour)}, <em>Seattle.</em></h1>
      <TimeCard hour={hour} dayType={dayType} peak={peak}
        onHour={(h) => setExplore({ hour: h })} onDayType={(d) => setExplore({ dayType: d })} onNow={goNow} />

      <p className="ez-now" aria-live="polite">
        {error
          ? <span className="ez-now-error">{error}</span>
          : data
            ? <><b>{stats.high} high-score {stats.high === 1 ? 'block' : 'blocks'}</b> for {label}, around {hourLabel(hour)} on {daysWord(dayType)}.
              {peak !== null && peak !== hour ? ` The busiest hour is ${hourLabel(peak)}.` : ''}</>
            : 'Loading the map for this hour…'}
        <small>A low score means fewer reports, not that a place is safe.</small>
      </p>

      <div className="ez-tiles">
        {TILES.map((t) => (
          <button key={t.view} type="button" className="ez-tile" onClick={() => onGo(t.view)}>
            <span className="ez-tile-ico" aria-hidden="true"><Icon name={t.icon} /></span>
            <b>{t.title}</b>
            <span>{t.sub}</span>
          </button>
        ))}
      </div>
      <button type="button" className="btn btn-secondary btn-block" onClick={() => onGo('explore')}>
        <Icon name="map" className="icon-sm" />See {hourLabel(hour)} on the crime map
      </button>

      {/* Practice an emergency: the survival walkthrough (what to do, where to go) with a DEMO alert, and the simulator. */}
      <section className="ez-drill" aria-label="Practice an emergency">
        <span className="ez-drill-ico" aria-hidden="true"><Icon name="alert" /></span>
        <div>
          <b>Practice an emergency</b>
          <span>See what CrimeRadar tells you to do, step by step, and the way to safety. A DEMO alert, nothing real.</span>
          <div className="btn-row">
            {onDemo && <button type="button" className="btn btn-danger btn-sm" onClick={() => onDemo('earthquake')}>Earthquake demo</button>}
            <a className="btn btn-secondary btn-sm" href={`${import.meta.env.BASE_URL}simulator.html`}>Disaster simulator</a>
          </div>
        </div>
      </section>

      <ExploreLegend hour={hour} dayType={dayType} lensLabel={lensMeta?.label ?? 'Crime reports'} note="Choose a time in the panel. The colors follow it." />
    </div>
  );
}
