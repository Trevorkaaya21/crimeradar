// Tests for the trip helpers in lib/trip.ts: the turns of an API route as guidance steps, and the stretches of the route by level.
// Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import type { RouteOption } from '../src/api.ts';
import { cumulative, type Pt } from '../src/lib/geo.ts';
import { guidanceSteps, highSpans, levelAt, levelSpans, previewSteps, riskiestStep, routeCoords, stretchTotals } from '../src/lib/trip.ts';

// A route going north along one meridian: 0.009 degrees of latitude, about 1,002 m.
const LNG = -122.33;
const lat = (m: number) => 47.6 + m / 111320;
const geometry = { type: 'LineString' as const, coordinates: [0, 250, 500, 750, 1000].map((m) => [LNG, lat(m)] as [number, number]) };
const coords = routeCoords({ geometry });

const near = (a: number, b: number, eps: number) => assert.ok(Math.abs(a - b) <= eps, `${a} is not within ${eps} of ${b}`);

test('the geometry of an API route becomes [lat, lng] points', () => {
  assert.equal(coords.length, 5);
  assert.deepEqual(coords[0], [lat(0), LNG]);
  assert.deepEqual(coords[4], [lat(1000), LNG]);
});

test('the turns are placed along the route by the sum of the steps before them, stretched to the length of the geometry', () => {
  const total = cumulative(coords).at(-1) as number;
  const steps: RouteOption['steps'] = [
    { instruction: 'Head north', distanceM: 400, lat: lat(0), lng: LNG },
    { instruction: 'Turn right onto Pine Street', distanceM: 500, lat: lat(400), lng: LNG },
    { instruction: 'Turn left', distanceM: 100, lat: lat(900), lng: LNG },
    { instruction: 'Arrive at the destination', distanceM: 0, lat: lat(1000), lng: LNG },
  ];
  const out = guidanceSteps(steps, coords);
  assert.deepEqual(out.map((s) => s.type), ['depart', 'turn', 'turn', 'arrive']);
  assert.deepEqual(out.map((s) => s.instruction), steps.map((s) => s.instruction));
  const k = total / 1000;
  near(out[0].at, 0, 1e-9);
  near(out[1].at, 400 * k, 1e-6);
  near(out[2].at, 900 * k, 1e-6);
  near(out[3].at, 1000 * k, 1e-6);
  assert.deepEqual(out[1].location, [lat(400), LNG]);
  assert.deepEqual(out[1].distanceM, 500);
});

test('a route with no steps has no guidance, and a route of zero length keeps the steps where they are', () => {
  assert.deepEqual(guidanceSteps([], coords), []);
  const one = guidanceSteps([{ instruction: 'Head north', distanceM: 0, lat: lat(0), lng: LNG }], coords);
  assert.equal(one.length, 1);
  assert.equal(one[0].at, 0);
});

test('the stretches of the route lie between the places where they begin and end', () => {
  const segments: RouteOption['segments'] = [
    { level: 'low', coordinates: [[LNG, lat(0)], [LNG, lat(300)]] },
    { level: 'high', coordinates: [[LNG, lat(300)], [LNG, lat(450)], [LNG, lat(600)]] },
    { level: 'elevated', coordinates: [[LNG, lat(600)], [LNG, lat(1000)]] },
  ];
  const spans = levelSpans(coords, segments);
  assert.deepEqual(spans.map((s) => s.level), ['low', 'high', 'elevated']);
  near(spans[0].from, 0, 1); near(spans[0].to, 300, 2);
  near(spans[1].from, 300, 2); near(spans[1].to, 600, 2);
  near(spans[2].to, 1000, 3);
  assert.equal(levelAt(spans, 100), 'low');
  assert.equal(levelAt(spans, 450), 'high');
  assert.equal(levelAt(spans, 900), 'elevated');
  assert.equal(levelAt(spans, 5000), 'unknown');
  assert.deepEqual(highSpans(spans), [spans[1]]);
  assert.deepEqual(levelSpans(coords, []), []);
  assert.deepEqual(levelSpans([[47.6, LNG] as Pt], segments), []);
});

test('a place that no stretch covers has the level "unknown"', () => {
  assert.equal(levelAt([], 10), 'unknown');
  assert.equal(levelAt([{ from: 100, to: 200, level: 'high' }], 50), 'unknown');
  assert.deepEqual(highSpans([]), []);
});

test('the preview rates each turn by the worst stretch it leads onto, and finds the riskiest one', () => {
  const seg = (a: number, b: number, level: RouteOption['segments'][number]['level']) =>
    ({ level, coordinates: [[LNG, lat(a)], [LNG, lat(b)]] as [number, number][] });
  const route = {
    geometry,
    steps: [
      { instruction: 'Head north', distanceM: 410, lat: lat(0), lng: LNG },
      { instruction: 'Turn right onto Pine Street', distanceM: 590, lat: lat(410), lng: LNG },
      { instruction: 'Arrive', distanceM: 0, lat: lat(1000), lng: LNG },
    ],
    segments: [seg(0, 380, 'low'), seg(420, 700, 'high'), seg(700, 1000, 'elevated')],
  };
  const steps = previewSteps(route);
  assert.deepEqual(steps.map((s) => s.level), ['low', 'high', 'elevated']);
  assert.equal(riskiestStep(steps), 1);
  const totals = stretchTotals(route);
  near(totals.high, 280, 3);
  near(totals.elevated, 300, 3);
  assert.equal(riskiestStep(steps.map((s) => ({ ...s, level: 'low' as const, highM: 0, elevatedM: 0 }))), -1);
  // The longest high stretch wins, not the first one.
  assert.equal(riskiestStep([{ ...steps[0], highM: 20, elevatedM: 0 }, { ...steps[1], highM: 300, elevatedM: 0 }, { ...steps[2], highM: 300, elevatedM: 50 }]), 2);
});
