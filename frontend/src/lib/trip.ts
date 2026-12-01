// What a trip needs from a route of POST /api/routes: the turns as guidance steps with their place along the route, and the stretches of
// the route by level, so the app knows what level the traveller is on and where the next high stretch begins. Pure functions, so they can
// be tested (tests/trip.test.ts).

import type { RouteLevel, RouteOption } from '../api';
import { cumulative, project, type Pt } from './geo.ts';
import type { RouteStep } from './osrm';

/** The geometry of an API route as [lat, lng] points (the API sends GeoJSON: [lng, lat]). */
export const routeCoords = (r: Pick<RouteOption, 'geometry'>): Pt[] => r.geometry.coordinates.map(([lng, lat]) => [lat, lng] as Pt);

/**
 * The steps of an API route as guidance steps. A turn is at the sum of the lengths of the steps before it (the first step is the
 * start, the last one the arrival). The sum is stretched to the length of the geometry, because step lengths are rounded.
 */
export function guidanceSteps(steps: RouteOption['steps'], coords: Pt[]): RouteStep[] {
  const total = cumulative(coords).at(-1) ?? 0;
  let at = 0;
  const out = steps.map((s, i): RouteStep => {
    const step: RouteStep = {
      instruction: s.instruction, distanceM: s.distanceM, at, type: i === 0 ? 'depart' : i === steps.length - 1 ? 'arrive' : 'turn', location: [s.lat, s.lng],
    };
    at += s.distanceM;
    return step;
  });
  const k = at > 0 && total > 0 ? total / at : 1;
  for (const s of out) s.at *= k;
  return out;
}

/** A stretch of the route: where it begins and ends (meters from the start of the route) and its level. */
export interface LevelSpan { from: number; to: number; level: RouteLevel }

/** Where each stretch (the API's `segments`) lies along the route. */
export function levelSpans(coords: Pt[], segments: RouteOption['segments']): LevelSpan[] {
  if (coords.length < 2) return [];
  const acc = cumulative(coords);
  return segments.filter((s) => s.coordinates.length > 0).map((s) => {
    const first = s.coordinates[0];
    const last = s.coordinates[s.coordinates.length - 1];
    const a = project(coords, acc, [first[1], first[0]]).along;
    const b = project(coords, acc, [last[1], last[0]]).along;
    return { from: Math.min(a, b), to: Math.max(a, b), level: s.level };
  });
}

/** The level of the route at a distance from its start ("unknown" where no stretch covers it). */
export function levelAt(spans: readonly LevelSpan[], d: number): RouteLevel {
  return spans.find((s) => d >= s.from && d <= s.to)?.level ?? 'unknown';
}

/** The high stretches only: the places where a danger alert is due. */
export const highSpans = (spans: readonly LevelSpan[]): LevelSpan[] => spans.filter((s) => s.level === 'high');

// ---------- Route preview (before you go) ----------

const LEVEL_RANK: Record<RouteLevel, number> = { unknown: 0, low: 1, elevated: 2, high: 3 };

/** One turn of the preview: what to do, how long the stretch after it is, where it is, the worst level on that stretch, and how
 *  many meters of it are high and elevated. */
export interface PreviewStep {
  instruction: string; distanceM: number; lat: number; lng: number; level: RouteLevel; highM: number; elevatedM: number;
}

/** The turns of a route, each with the worst level of the stretch it leads onto. */
export function previewSteps(r: Pick<RouteOption, 'steps' | 'segments' | 'geometry'>): PreviewStep[] {
  const coords = routeCoords(r);
  const spans = levelSpans(coords, r.segments);
  const guide = guidanceSteps(r.steps, coords);
  return r.steps.map((s, i) => {
    const from = guide[i].at;
    const to = i + 1 < guide.length ? Math.max(guide[i + 1].at, from + 1) : from + 1;
    let level: RouteLevel = 'unknown';
    let highM = 0;
    let elevatedM = 0;
    for (const sp of spans) {
      if (sp.to < from - 1 || sp.from > to) continue;
      if (LEVEL_RANK[sp.level] > LEVEL_RANK[level]) level = sp.level;
      const overlap = Math.max(0, Math.min(sp.to, to) - Math.max(sp.from, from));
      if (sp.level === 'high') highM += overlap;
      else if (sp.level === 'elevated') elevatedM += overlap;
    }
    return { instruction: s.instruction, distanceM: s.distanceM, lat: s.lat, lng: s.lng, level, highM: Math.round(highM), elevatedM: Math.round(elevatedM) };
  });
}

/** How many meters of the route are high and elevated. */
export function stretchTotals(r: Pick<RouteOption, 'segments' | 'geometry'>): { high: number; elevated: number } {
  const out = { high: 0, elevated: 0 };
  for (const sp of levelSpans(routeCoords(r), r.segments)) {
    if (sp.level === 'high' || sp.level === 'elevated') out[sp.level] += sp.to - sp.from;
  }
  return { high: Math.round(out.high), elevated: Math.round(out.elevated) };
}

/** The index of the turn onto the riskiest stretch: the longest high stretch, else the longest elevated one; -1 if none. */
export function riskiestStep(steps: readonly PreviewStep[]): number {
  let best = -1;
  for (let i = 0; i < steps.length; i++) {
    const s = steps[i];
    const b = best >= 0 ? steps[best] : null;
    if (s.highM + s.elevatedM <= 0) continue;
    if (!b || s.highM > b.highM || (s.highM === b.highM && s.elevatedM > b.elevatedM)) best = i;
  }
  return best;
}
