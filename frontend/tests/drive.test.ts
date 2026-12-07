// Tests for trips by car in lib/drive.ts: drives become the app's route and plan shapes, with no crime score. Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import { drivePlan, seattleTime } from '../src/lib/drive.ts';
import type { RawRoute } from '../src/lib/osrm.ts';

const raw = (duration: number, distance: number): RawRoute => ({
  coords: [[47.6094, -122.3414], [47.6195, -122.3205]], duration, distance,
  steps: [{ instruction: 'Head east on Pine Street', distanceM: 500, at: 0, type: 'depart', location: [47.6094, -122.3414] }],
});

test('a clock time is written the way the API writes it, in Seattle time', () => {
  // 03:11 UTC on Dec 2 is 7:11 pm on Dec 1 in Seattle (UTC-8).
  assert.equal(seattleTime(new Date('2026-12-02T03:11:00Z')), '7:11 pm');
  assert.equal(seattleTime(new Date('2026-12-01T17:05:00Z')), '9:05 am');
});

test('drives become routes D1 to D3: the quickest first, no score, one color, real minutes and arrival', () => {
  const date = new Date('2026-12-02T03:00:00Z');
  const plan = drivePlan([raw(600, 4200), raw(720, 3900)], { date, hour: 19, dayType: 'weekday' });
  assert.equal(plan.mode, 'car');
  assert.deepEqual(plan.routes.map((r) => r.id), ['D1', 'D2']);
  assert.deepEqual(plan.routes.map((r) => r.minutes), [10, 12]);
  assert.deepEqual(plan.routes.map((r) => r.extraMinutes), [0, 2]);
  assert.ok(plan.routes.every((r) => r.score === null && r.level === 'unknown' && r.role === 'best'));
  assert.equal(plan.routes[0].arriveAt, '7:10 pm');
  assert.equal(plan.routes[1].distanceKm, 3.9);
  assert.deepEqual(plan.routes[0].geometry.coordinates[0], [-122.3414, 47.6094]);
  assert.deepEqual(plan.routes[0].steps[0], { instruction: 'Head east on Pine Street', distanceM: 500, lat: 47.6094, lng: -122.3414 });
  assert.equal(plan.recommendedId, 'D1');
  assert.equal(plan.departure.label, '7:00 pm');
  assert.ok(plan.dataNotes.some((n) => n.includes('not scored for crime')));
});
