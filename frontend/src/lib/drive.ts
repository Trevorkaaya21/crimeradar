// Trips by car. The CrimeRadar API scores walking and cycling routes (crimes against people on foot), so a drive gets no crime score.
// The drives come from the free OSRM car server (lib/osrm.ts, fetchDriveRoutes); this file turns them into the app's own route and
// plan shapes, so the route card, Go and turn-by-turn guidance work the same for a car. The risk for a car is where it is parked:
// the route card offers Parking near the destination. Pure functions, so `npm test` can test them (tests/drive.test.ts).

import type { DayType, RouteOption, TripPlan } from '../api';
import type { RawRoute } from './osrm';

const SEATTLE_TIME = new Intl.DateTimeFormat('en-US', { timeZone: 'America/Los_Angeles', hour: 'numeric', minute: '2-digit' });
/** A clock time in Seattle, the way the API writes it: "8:11 pm". */
export const seattleTime = (d: Date) => SEATTLE_TIME.format(d).replace(/\s?([AP])M$/, (_, x: string) => ` ${x.toLowerCase()}m`);

export const DRIVE_NOTES = [
  'Driving routes are not scored for crime: the scores count crimes against people on foot.',
  'For a car, the risk is where you park. Parking ranks the lots near your destination by car break-ins during your stay.',
  'Driving routes from OpenStreetMap (OSRM, FOSSGIS). Times do not include traffic.',
];

interface Now { date: Date; hour: number; dayType: DayType }

/** The drives as a plan: D1 is the quickest; no route is called safer or riskier than another (no score, one color). */
export function drivePlan(raws: RawRoute[], now: Now): TripPlan {
  const fastest = Math.min(...raws.map((r) => r.duration));
  const routes: RouteOption[] = raws.map((r, i) => {
    const minutes = Math.max(1, Math.round(r.duration / 60));
    return {
      id: `D${i + 1}`, role: 'best', tags: [i === 0 ? 'Quickest drive' : 'Other way'], source: 'osrm-car',
      minutes, durationS: r.duration, distanceKm: r.distance / 1000, extraMinutes: Math.max(0, Math.round((r.duration - fastest) / 60)),
      arriveAt: seattleTime(new Date(now.date.getTime() + r.duration * 1000)), withinLimit: true,
      exposure: null, exposureVsFastestPercent: null, score: null, level: 'unknown', matched: 0, evidence: null, hotspots: [], segments: [],
      steps: r.steps.map((s) => ({ instruction: s.instruction, distanceM: s.distanceM, lat: s.location[0], lng: s.location[1] })),
      geometry: { type: 'LineString', coordinates: r.coords.map(([lat, lng]) => [lng, lat]) },
    };
  });
  return {
    mode: 'car', lens: 'park', preference: 'fastest',
    departure: { at: now.date.toISOString(), label: seattleTime(now.date), dayType: now.dayType, hour: now.hour },
    recommendedId: 'D1', fastestId: 'D1', lowestExposureId: null, maximumAllowedMinutes: null,
    explanation: 'The quickest drive comes first. Driving routes have no crime score; the risk for a car is where you park.',
    routes, betterTime: null, dataNotes: DRIVE_NOTES, model: { version: 'osrm-car', dataAsOf: null }, liveNote: null,
  };
}
