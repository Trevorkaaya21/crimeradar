// The crime map: the time card (the keys and the Day Dial, with "Play the day"), the lens keys, a few highlights in plain words (closed
// until asked for), and "About the numbers". On the map: the block risk from GET /api/risk/heatmap for one lens (walk, park or home), weekday or weekend and hour,
// flat or as 3D columns, and pulsing blips on the highest-scoring blocks. The map layer and "show lower-score blocks" are in the Layers
// menu on the map (MapTools); they share their state with this view through lib/exploreStore.ts.

import { useEffect, useMemo, useRef, useState } from 'react';
import { errorMessage, type Heatmap, type Level } from '../../api';
import { useApp } from '../../context';
import { hourLabel, isDarkHour } from '../../lib/clock';
import { goNow, setExplore, useExplore } from '../../lib/exploreStore';
import { blockStats } from '../../lib/blocks';
import { loadHeatmap, prefetchHeatmap } from '../../lib/heatmap';
import { daysWord, makeInsights, type Insight } from '../../lib/insights';
import { fmtDate } from '../../lib/format';
import TimeCard from '../dial/TimeCard';
import Fold from '../Fold';
import More from '../More';
import AboutNumbers from './AboutNumbers';
import ExploreLegend from './ExploreLegend';
import Highlights from './Highlights';
import LensKeys from './LensKeys';

export default function ExploreView() {
  const { ctrl, meta, threeD, setThreeD } = useApp();
  const { lens, dayType, hour, layer, showLow, playing } = useExplore();
  const [data, setData] = useState<Heatmap | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [open, setOpen] = useState(false);
  const minLevel: Level = showLow ? 'low' : 'elevated';
  const lensMeta = meta?.lenses.find((l) => l.key === lens) ?? null;
  const peak = lensMeta?.peakHour[dayType] ?? null;
  const hourRef = useRef(hour);
  hourRef.current = hour;

  // "Play the day" stops when the crime map closes.
  useEffect(() => () => setExplore({ playing: false }), []);

  // Load the blocks (a short wait while the dial is dragged); the old map stays until the new one arrives.
  useEffect(() => {
    const c = new AbortController();
    const timer = window.setTimeout(() => {
      setLoading(true);
      setError(null);
      loadHeatmap(lens, dayType, hour, minLevel, c.signal)
        .then((fc) => { setData(fc); setLoading(false); })
        .catch((e) => { if (!c.signal.aborted) { setError(errorMessage(e, 'the risk map')); setLoading(false); } });
    }, playing ? 0 : 160);
    return () => { window.clearTimeout(timer); c.abort(); };
  }, [lens, dayType, hour, minLevel, playing, retry]);

  // Play the day: step through the hours, one every 1.2 seconds. The map follows, and so does the light of the map.
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => setExplore({ hour: (hourRef.current + 1) % 24 }), 1200);
    return () => window.clearInterval(timer);
  }, [playing]);
  // The next hour is asked for before it is needed, so each step is quick.
  useEffect(() => { if (playing) prefetchHeatmap(lens, dayType, hour + 1, minLevel); }, [playing, lens, dayType, hour, minLevel]);

  const stats = useMemo(() => blockStats(data), [data]);

  // Map: the light follows the hour, and the blocks, the radar blips and the hover text follow the choice.
  useEffect(() => {
    ctrl.setDark(isDarkHour(hour));
    ctrl.setRiskMode(layer);
  }, [ctrl, hour, layer]);
  // 3D columns need a tilted camera (also when the choice was kept from the last visit).
  useEffect(() => {
    if (layer !== '3d') return;
    if (!threeD) setThreeD(true);
    ctrl.tilt();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ctrl, layer]);
  useEffect(() => {
    ctrl.setRisk(data);
    ctrl.setBlips(stats.top);
  }, [ctrl, data, stats]);
  const say = useRef({ label: lensMeta?.label ?? '', dayType, hour });
  say.current = { label: lensMeta?.label ?? '', dayType, hour };
  useEffect(() => {
    ctrl.riskInfo = (p) => {
      const { label, dayType: d, hour: h } = say.current;
      const level = String(p.level) as Level;
      return {
        title: `Block score ${p.score} of 100`,
        lines: [
          `${{ low: 'Lower', elevated: 'Elevated', high: 'High' }[level] ?? level}${label ? ` for ${label.toLowerCase()}` : ''}`,
          `${d === 'weekend' ? 'Weekend' : 'Weekday'}, around ${hourLabel(h)}`,
          'Based on reports, not a safety rating',
        ],
      };
    };
  }, [ctrl]);

  // Leaving the crime map clears its map layers.
  useEffect(() => () => {
    ctrl.riskInfo = null;
    ctrl.closeTip();
    ctrl.closePopup();
    ctrl.setBlips([]);
    ctrl.setRisk(null);
    ctrl.setRiskMode('none');
  }, [ctrl]);

  const insights = useMemo(
    () => (meta ? makeInsights({ meta, lens, dayType, hour, blocks: data ? { high: stats.high, elevated: stats.elevated } : null }) : []),
    [meta, lens, dayType, hour, data, stats],
  );
  const act = (i: Insight) => {
    const a = i.action;
    if (a.kind === 'hour') setExplore({ playing: false, hour: a.hour });
    else if (a.kind === 'lens') setExplore({ lens: a.lens });
    else setOpen(true);
  };

  return (
    <section aria-label="Crime map">
      <div className="section">
        <TimeCard hour={hour} dayType={dayType} peak={peak} playing={playing}
          onHour={(h) => setExplore({ playing: false, hour: h })} onDayType={(d) => setExplore({ dayType: d })} onNow={goNow}
          onPlaying={(on) => setExplore({ playing: on })} />
      </div>

      <div className="section">
        <LensKeys lens={lens} onLens={(l) => setExplore({ lens: l })} dayType={dayType} meta={meta} />
        <div className="explore-status" aria-live="polite">
          {error ? (
            <div className="inline-error" role="alert">
              <b>Could not load the risk map</b><span>{error}</span>
              <button className="btn btn-secondary btn-sm" type="button" onClick={() => setRetry((n) => n + 1)}>Try again</button>
            </div>
          ) : !data ? (
            <div className="skeleton skeleton-sm" aria-hidden="true" />
          ) : loading ? <p className="hint">Updating the map…</p> : null}
        </div>
      </div>

      {/* What stands out at this hour, in plain words: closed until asked for, so the dial and the map lead. */}
      <div className="section">
        <More label={`Highlights${insights.length ? ` (${insights.length})` : ''}`}>
          <Highlights insights={insights} onAct={act} />
        </More>
      </div>

      <div className="folds">
        <Fold icon="info" title="About the numbers" open={open} onToggle={() => setOpen((o) => !o)}
          summary={meta ? `${meta.history.years} years of reports · data as of ${fmtDate(meta.dataAsOf)}` : 'What the score means and what it cannot show'}>
          <AboutNumbers meta={meta} lens={lens} />
        </Fold>
      </div>

      <ExploreLegend hour={hour} dayType={dayType} lensLabel={lensMeta?.label ?? 'Crime reports'} />
      <p className="sr-only" aria-live="polite">{lensMeta ? `${lensMeta.label}, ${daysWord(dayType)} around ${hourLabel(hour)}.` : ''}</p>
    </section>
  );
}
