// Routes from the public OSRM servers run by FOSSGIS (routing.openstreetmap.de): free, no API key.
// The walking route is for survival guidance, which only needs the quickest way to a safe place. The driving routes are for
// trips by car (the CrimeRadar API scores walking and cycling only; lib/drive.ts turns drives into the app's route shape).
// Everyday walking and cycling trips use POST /api/routes, which scores routes for crime.

import { cumulative, type LatLng, type Pt } from './geo';
import { fetchWithTimeout } from './format';

export interface RouteStep {
  instruction: string;
  /** Length of the step (m). */
  distanceM: number;
  /** Distance along the whole route where the step's maneuver happens (m). */
  at: number;
  type: string;
  modifier?: string;
  location: Pt;
}

export interface RawRoute { coords: Pt[]; duration: number; distance: number; steps: RouteStep[] }

const OSRM_FOOT = 'https://routing.openstreetmap.de/routed-foot';
const OSRM_CAR = 'https://routing.openstreetmap.de/routed-car';

interface OsrmManeuver { type: string; modifier?: string; bearing_after?: number; exit?: number; location: [number, number] }
interface OsrmStep { distance: number; name: string; ref?: string; maneuver: OsrmManeuver }
interface OsrmRoute { distance: number; duration: number; geometry: { coordinates: [number, number][] }; legs: { steps: OsrmStep[] }[] }
interface OsrmResponse { code: string; message?: string; routes?: OsrmRoute[] }

const COMPASS = ['north', 'northeast', 'east', 'southeast', 'south', 'southwest', 'west', 'northwest'];
const compass = (b = 0) => COMPASS[Math.round(b / 45) % 8];

/** Plain-English instruction for one OSRM step. */
export function describeStep(step: OsrmStep): string {
  const { type, modifier, bearing_after: bearingAfter, exit } = step.maneuver;
  const road = step.name || step.ref || '';
  const onto = road ? ` onto ${road}` : '';
  const on = road ? ` on ${road}` : '';
  const turn = modifier === 'straight' ? 'Go straight' : modifier === 'uturn' ? 'Make a U-turn' : `Turn ${modifier ?? ''}`.trim();
  switch (type) {
    case 'depart': return `Head ${compass(bearingAfter)}${on}`;
    case 'arrive': return modifier && modifier !== 'straight' ? `Arrive at the destination, on the ${modifier}` : 'Arrive at the destination';
    case 'turn': return `${turn}${onto}`;
    case 'new name': case 'continue': return `Continue${onto || ' straight'}`;
    case 'end of road': return `At the end of the road, ${turn.toLowerCase()}${onto}`;
    case 'fork': return `At the fork, keep ${modifier?.replace('slight ', '') ?? 'straight'}${onto}`;
    case 'merge': return `Merge${onto}`;
    case 'on ramp': case 'off ramp': return `Take the ramp${onto}`;
    case 'roundabout': case 'rotary': case 'exit roundabout': case 'exit rotary':
      return exit ? `At the roundabout, take exit ${exit}${onto}` : `Go through the roundabout${onto}`;
    case 'roundabout turn': return `At the roundabout, ${turn.toLowerCase()}${onto}`;
    default: return `${turn}${onto}`;
  }
}

function toRoute(rt: OsrmRoute): RawRoute {
  const coords = rt.geometry.coordinates.map(([lng, lat]) => [lat, lng] as Pt);
  const steps: RouteStep[] = [];
  let at = 0;
  for (const leg of rt.legs ?? []) {
    for (const s of leg.steps ?? []) {
      steps.push({
        instruction: describeStep(s), distanceM: s.distance, at, type: s.maneuver.type, modifier: s.maneuver.modifier,
        location: [s.maneuver.location[1], s.maneuver.location[0]],
      });
      at += s.distance;
    }
  }
  // Re-base step positions on the geometry length (OSRM step lengths are rounded).
  const total = cumulative(coords).at(-1) ?? rt.distance;
  const k = at > 0 ? total / at : 1;
  for (const s of steps) s.at *= k;
  return { coords, duration: rt.duration, distance: rt.distance, steps };
}

/** The quickest walking route between two points. */
export async function fetchWalkRoute(from: LatLng, to: LatLng, signal?: AbortSignal): Promise<RawRoute> {
  const coords = [from, to].map((p) => `${p.lng.toFixed(6)},${p.lat.toFixed(6)}`).join(';');
  const url = `${OSRM_FOOT}/route/v1/driving/${coords}?overview=full&geometries=geojson&steps=true&alternatives=false`;
  const r = await fetchWithTimeout(url, { signal }, 15000);
  if (!r.ok) throw new Error(r.status === 429 ? 'the routing service is busy, try again in a moment' : `the routing service failed (HTTP ${r.status})`);
  const j = (await r.json()) as OsrmResponse;
  if (j.code !== 'Ok' || !j.routes?.length) throw new Error('no route was found between these places');
  return toRoute(j.routes[0]);
}

/** Up to three driving routes between two points, the quickest first. */
export async function fetchDriveRoutes(from: LatLng, to: LatLng, signal?: AbortSignal): Promise<RawRoute[]> {
  const coords = [from, to].map((p) => `${p.lng.toFixed(6)},${p.lat.toFixed(6)}`).join(';');
  const url = `${OSRM_CAR}/route/v1/driving/${coords}?overview=full&geometries=geojson&steps=true&alternatives=2`;
  const r = await fetchWithTimeout(url, { signal }, 15000);
  if (!r.ok) throw new Error(r.status === 429 ? 'the routing service is busy, try again in a moment' : `the routing service failed (HTTP ${r.status})`);
  const j = (await r.json()) as OsrmResponse;
  if (j.code !== 'Ok' || !j.routes?.length) throw new Error('no driving route was found between these places');
  return j.routes.slice(0, 3).map(toRoute).sort((a, b) => a.duration - b.duration);
}

/** Link that opens the same walking route on openstreetmap.org. */
export function osmDirectionsUrl(from: LatLng, to: LatLng): string {
  const route = `${from.lat.toFixed(5)},${from.lng.toFixed(5)};${to.lat.toFixed(5)},${to.lng.toFixed(5)}`;
  return `https://www.openstreetmap.org/directions?engine=fossgis_osrm_foot&route=${encodeURIComponent(route)}`;
}
