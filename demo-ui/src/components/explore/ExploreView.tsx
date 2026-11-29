// Explore: the block risk map from GET /api/risk/heatmap for one lens (Walk / Park / Home), day type and
// hour, flat or as 3D columns, with honest labels from GET /api/risk/meta.

import { useEffect, useMemo, useRef, useState } from 'react';
import { api, errorMessage, type DayType, type Heatmap, type Lens, type Level } from '../../api';
import { useApp } from '../../context';
import { hourLabel, isDarkHour, seattleClock } from '../../lib/clock';
import { fmt } from '../../lib/format';
import { LEVEL_COLOR, SCORE_DARK, SCORE_LIGHT } from '../../lib/map/style';
import { Floating, Icon, LevelBadge } from '../ui';

type LayerKey = 'flat' | '3d';
interface ExploreState { lens: Lens; dayType: DayType; hour: number; layer: LayerKey; showLow: boolean }

export const LENS_SHORT: Record<Lens, string> = { walk: 'Walk', park: 'Park', home: 'Home' };
const LENS_ICON: Record<Lens, string> = { walk: 'walk', park: 'car', home: 'home' };

const cache = new Map<string, Heatmap>();
const MAX_CACHE = 24;

/** Block risk for a lens, day type and hour; cached so the slider and "Play the day" stay quick. */
export function loadHeatmap(lens: Lens, dayType: DayType, hour: number, minLevel: Level, signal?: AbortSignal): Promise<Heatmap> {
  const key = `${lens}|${dayType}|${hour}|${minLevel}`;
  const hit = cache.get(key);
  if (hit) return Promise.resolve(hit);
  return api.heatmap(lens, dayType, hour, minLevel, signal).then((fc) => {
    cache.set(key, fc);
    if (cache.size > MAX_CACHE) cache.delete(cache.keys().next().value as string);
    return fc;
  });
}

function centroid(ring: number[][]): { lat: number; lng: number } {
  let lat = 0; let lng = 0;
  const n = Math.max(1, ring.length - 1);
  for (let i = 0; i < n; i++) { lng += ring[i][0]; lat += ring[i][1]; }
  return { lat: lat / n, lng: lng / n };
}

const fmtDate = (s: string | null | undefined) => (s ? new Date(`${s.slice(0, 10)}T12:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '?');

export default function ExploreView({ onWhereTo }: { onWhereTo: () => void }) {
  const { ctrl, meta, threeD, setThreeD, toast } = useApp();
  const now = seattleClock();
  const [state, setState] = useState<ExploreState>({ lens: 'walk', dayType: now.weekend ? 'weekend' : 'weekday', hour: now.hour, layer: 'flat', showLow: false });
  const [data, setData] = useState<Heatmap | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [playing, setPlaying] = useState(false);
  const { lens, dayType, hour, layer, showLow } = state;
  const set = (patch: Partial<ExploreState>) => setState((s) => ({ ...s, ...patch }));
  const lensMeta = meta?.lenses.find((l) => l.key === lens) ?? null;
  const lensLabel = lensMeta?.label ?? LENS_SHORT[lens];

  // Load the blocks (debounced for the slider); the old map stays until the new one arrives.
  useEffect(() => {
    const c = new AbortController();
    const timer = window.setTimeout(() => {
      setLoading(true);
      setError(null);
      loadHeatmap(lens, dayType, hour, showLow ? 'low' : 'elevated', c.signal)
        .then((fc) => { setData(fc); setLoading(false); })
        .catch((e) => { if (!c.signal.aborted) { setError(errorMessage(e, 'the risk map')); setLoading(false); } });
    }, playing ? 0 : 180);
    return () => { window.clearTimeout(timer); c.abort(); };
  }, [lens, dayType, hour, showLow, retry]);

  // Play the day: step through the hours; the map palette follows day and night.
  useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => setState((s) => ({ ...s, hour: (s.hour + 1) % 24 })), 1400);
    return () => window.clearInterval(timer);
  }, [playing]);

  // Prefetch the next hour while playing, so each step is instant.
  useEffect(() => {
    if (playing) void loadHeatmap(lens, dayType, (hour + 1) % 24, showLow ? 'low' : 'elevated').catch(() => undefined);
  }, [playing, lens, dayType, hour, showLow]);

  const stats = useMemo(() => {
    const out = { high: 0, elevated: 0, low: 0, top: [] as { lat: number; lng: number }[] };
    if (!data) return out;
    for (const f of data.features) out[f.properties.level] += 1;
    // Radar blips on the 6 highest-scoring blocks, at least ~600 m apart.
    const ranked = [...data.features].filter((f) => f.properties.level === 'high').sort((a, b) => b.properties.score - a.properties.score);
    for (const f of ranked) {
      if (out.top.length >= 6) break;
      const c = centroid(f.geometry.coordinates[0]);
      if (out.top.some((p) => Math.abs(p.lat - c.lat) < 0.0055 && Math.abs(p.lng - c.lng) < 0.008)) continue;
      out.top.push(c);
    }
    return out;
  }, [data]);

  // Map: palette, layer, blocks, blips and hover text follow the selection.
  useEffect(() => {
    ctrl.setDark(isDarkHour(hour));
    ctrl.setRiskMode(layer);
  }, [ctrl, hour, layer]);
  useEffect(() => {
    ctrl.setRisk(data);
    ctrl.setBlips(stats.top);
  }, [ctrl, data, stats]);
  const labelRef = useRef({ lensLabel, dayType, hour });
  labelRef.current = { lensLabel, dayType, hour };
  useEffect(() => {
    ctrl.riskInfo = (p) => {
      const { lensLabel: l, dayType: d, hour: h } = labelRef.current;
      const level = String(p.level) as Level;
      return {
        title: `Block score ${p.score} of 100`,
        lines: [`${{ low: 'Lower', elevated: 'Elevated', high: 'High' }[level] ?? level} for ${l.toLowerCase()}`, `${d === 'weekend' ? 'Weekend' : 'Weekday'}, around ${hourLabel(h)}`,
          'Based on reports, not a safety rating'],
      };
    };
  }, [ctrl]);

  // Leaving Explore clears its map layers.
  useEffect(() => () => {
    ctrl.riskInfo = null;
    ctrl.closeTip();
    ctrl.closePopup();
    ctrl.setBlips([]);
    ctrl.setRisk(null);
    ctrl.setRiskMode('none');
  }, [ctrl]);

  const pickLayer = (l: LayerKey) => {
    set({ layer: l });
    if (l === '3d') {
      if (!threeD) setThreeD(true);
      ctrl.tilt();
      toast('3D blocks: taller, brighter columns have higher scores. Drag with two fingers or right-click to tilt.');
    }
  };
  const goNow = () => { setPlaying(false); const n = seattleClock(); set({ hour: n.hour, dayType: n.weekend ? 'weekend' : 'weekday' }); };
  const peak = lensMeta?.peakHour[dayType];

  return (
    <section aria-label="Explore">
      <div className="section">
        <button className="search-btn" type="button" onClick={onWhereTo}>
          <Icon name="search" /><span>Where to? Compare routes for your time</span>
        </button>
      </div>

      <div className="section">
        <div className="section-title"><span>Lens</span><small>only the crimes that matter for what you are doing</small></div>
        <div className="seg" role="radiogroup" aria-label="Lens">
          {(['walk', 'park', 'home'] as const).map((k) => {
            const label = meta?.lenses.find((l) => l.key === k)?.label;
            return (
              <label key={k} title={label}>
                <input type="radio" name="lens" value={k} checked={lens === k} onChange={() => set({ lens: k })} aria-label={`${LENS_SHORT[k]}: ${label ?? ''}`} />
                <span><Icon name={LENS_ICON[k]} className="icon-sm" />{LENS_SHORT[k]}<small>{label ?? '…'}</small></span>
              </label>
            );
          })}
        </div>
      </div>

      <div className="section">
        <div className="row-between section-title">
          <span>Time</span>
          <span className="title-actions">
            <button className="play-btn" type="button" aria-pressed={playing} title="Step through all 24 hours" onClick={() => setPlaying(!playing)}>
              {playing ? 'Stop' : 'Play the day'}
            </button>
            <button className="link" type="button" onClick={goNow}>Now</button>
          </span>
        </div>
        <div className="seg" role="radiogroup" aria-label="Day type">
          {(['weekday', 'weekend'] as const).map((d) => (
            <label key={d}>
              <input type="radio" name="daytype" value={d} checked={dayType === d} onChange={() => set({ dayType: d })} />
              <span>{d === 'weekday' ? 'Weekday' : 'Weekend'}</span>
            </label>
          ))}
        </div>
        <label className="hour-slider">
          <span className="row-between"><span>Hour</span><b>{hourLabel(hour)}{peak === hour ? ' · peak hour' : ''}</b></span>
          <input type="range" min={0} max={23} step={1} value={hour} aria-valuetext={hourLabel(hour)}
            onChange={(e) => { setPlaying(false); set({ hour: Number(e.target.value) }); }} />
          <span className="hour-ticks" aria-hidden="true"><span>12 AM</span><span>6 AM</span><span>12 PM</span><span>6 PM</span><span>11 PM</span></span>
        </label>
      </div>

      <div className="section">
        <div className="section-title"><span>Map layer</span></div>
        <div className="seg" role="radiogroup" aria-label="Map layer">
          {([['flat', 'Blocks', 'colored by score'], ['3d', '3D columns', 'height = score']] as const).map(([k, t, s]) => (
            <label key={k}>
              <input type="radio" name="layer" value={k} checked={layer === k} onChange={() => pickLayer(k)} />
              <span>{t}<small>{s}</small></span>
            </label>
          ))}
        </div>
        <label className="switch-row toggle-line">
          <span>Show lower-score blocks too</span>
          <span className="toggle"><input type="checkbox" checked={showLow} onChange={(e) => set({ showLow: e.target.checked })} /><span /></span>
        </label>
      </div>

      <div className="section">
        <div className="explore-stats" aria-live="polite">
          {error ? (
            <div className="inline-error" role="alert">
              <b>Could not load the risk map</b><span>{error}</span>
              <button className="btn btn-secondary btn-sm" type="button" onClick={() => setRetry((n) => n + 1)}>Try again</button>
            </div>
          ) : !data ? (
            <div className="skeleton skeleton-sm" aria-hidden="true" />
          ) : (
            <>
              <div className="stat-row">
                <div className="stat"><b style={{ color: LEVEL_COLOR.high }}>{fmt.int(stats.high)}</b><span>high blocks</span></div>
                <div className="stat"><b style={{ color: LEVEL_COLOR.elevated }}>{fmt.int(stats.elevated)}</b><span>elevated blocks</span></div>
                <div className="stat"><b>{peak != null ? hourLabel(peak) : '–'}</b><span>{dayType} peak</span></div>
              </div>
              <p className="hint">{lensLabel}, {dayType}s around {hourLabel(hour)}. Blocks are about 220 m by 220 m.{loading ? ' Updating…' : ''}</p>
            </>
          )}
        </div>
      </div>

      <div className="section honest">
        <div className="section-title"><span>What the data can't tell you</span></div>
        <ul className="note-list">
          <li><b>A low score means fewer reports, not that a place is safe.</b></li>
          {meta && <li>Reports from {fmtDate(meta.history.from)} to {fmtDate(meta.history.to)} ({meta.history.years} years); the newest 14 days are still coming in and are left out.</li>}
          {lensMeta && lensMeta.redactedShare >= 0.05 && (
            <li>The city hides the location of {Math.round(lensMeta.redactedShare * 100)}% of these reports ({lensLabel.toLowerCase()}) to protect victims, so they are not on this map.</li>
          )}
          <li>Scores describe reported crime at a place and time. Never use them to label a neighborhood or the people who live there.</li>
        </ul>
        {meta?.dataAsOf && <p className="hint">Model {meta.model}, data as of {fmtDate(meta.dataAsOf)}.</p>}
      </div>

      <Floating>
        <div className="time-badge" aria-live="polite">
          <Icon name={isDarkHour(hour) ? 'moon' : 'sun'} />
          <span>{LENS_SHORT[lens]} lens · {dayType === 'weekend' ? 'Weekend' : 'Weekday'} {hourLabel(hour)}</span>
          {hour === now.hour && <small>· Seattle now</small>}
        </div>
        <ExploreLegend dark={isDarkHour(hour)} lensLabel={lensLabel} />
      </Floating>
    </section>
  );
}

function ExploreLegend({ dark, lensLabel }: { dark: boolean; lensLabel: string }) {
  const ramp = dark ? SCORE_DARK : SCORE_LIGHT;
  const stops = ramp.map(([v, c]) => `${c} ${v}%`).join(', ');
  return (
    <div className="legend">
      <div className="legend-title">Block score<small>{lensLabel}</small></div>
      <div className="legend-ramp" style={{ background: `linear-gradient(90deg, ${stops})` }} />
      <div className="legend-scale"><span>0 fewer reports</span><span>100 more</span></div>
      <div className="legend-levels legend-row">
        <LevelBadge level="elevated" text="Elevated" /><LevelBadge level="high" text="High" />
      </div>
      <div className="legend-note">Hover or tap a block for its score. Rings: highest-scoring blocks.</div>
    </div>
  );
}
