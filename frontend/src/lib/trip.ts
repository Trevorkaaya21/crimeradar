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
