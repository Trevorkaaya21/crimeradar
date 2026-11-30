// Block risk from GET /api/risk/heatmap, for the crime map and for Home. The answers are kept, so the hour slider, the dial and
// "Play the day" stay quick (a free server can take a second to answer). The counting of blocks is in blocks.ts.

import { api, type DayType, type Heatmap, type Lens, type Level } from '../api';

const kept = new Map<string, Heatmap>();
const MAX_KEPT = 24;

/** Block risk for a lens, day type and hour. `minLevel` 'elevated' keeps the answer small; 'low' returns every block. */
export function loadHeatmap(lens: Lens, dayType: DayType, hour: number, minLevel: Level, signal?: AbortSignal): Promise<Heatmap> {
  const key = `${lens}|${dayType}|${hour}|${minLevel}`;
  const hit = kept.get(key);
  if (hit) return Promise.resolve(hit);
  return api.heatmap(lens, dayType, hour, minLevel, signal).then((fc) => {
    kept.set(key, fc);
    if (kept.size > MAX_KEPT) kept.delete(kept.keys().next().value as string);
    return fc;
  });
}

/** Ask for the next hour before it is needed (errors are ignored: the real request will show them). */
export function prefetchHeatmap(lens: Lens, dayType: DayType, hour: number, minLevel: Level) {
  void loadHeatmap(lens, dayType, ((hour % 24) + 24) % 24, minLevel).catch(() => undefined);
}
