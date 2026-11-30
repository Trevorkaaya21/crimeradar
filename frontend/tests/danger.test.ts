// Tests for the danger alerts in lib/danger.ts: when the warning comes on a trip, and that the same place is not announced twice.
// Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import { DangerAlerts, WARN_AHEAD_M, type DangerNotice } from '../src/lib/danger.ts';

const high = [
  { from: 300, to: 420, level: 'high' as const },
  { from: 900, to: 1000, level: 'high' as const },
];
const every = { areaCooldown: Infinity, globalCooldown: 0 };

function make() {
  const shown: DangerNotice[] = [];
  const alerts = new DangerAlerts((n) => shown.push(n));
  alerts.sound = false;   // a test makes no sound
  return { alerts, shown };
}

test('no warning when the high stretch is farther than 120 m, a warning before it, and a different one inside it', () => {
  const { alerts, shown } = make();
  assert.equal(alerts.onRoute(300 - WARN_AHEAD_M - 1, high, 'walk', every), null);
  const ahead = alerts.onRoute(200, high, 'walk', every);
  assert.ok(ahead);
  assert.equal(ahead.ahead, true);
  assert.equal(ahead.title, 'High-score block ahead');
  assert.equal(ahead.area, 'High block 1');
  assert.match(ahead.text, /well-lit streets/);
  const inside = alerts.onRoute(950, high, 'bike', every);
  assert.ok(inside);
  assert.equal(inside.ahead, false);
  assert.equal(inside.title, 'You are in a high-score block');
  assert.equal(inside.area, 'High block 2');
  assert.match(inside.text, /lock your bike/);
  assert.deepEqual(shown.map((n) => n.id), [1, 2]);
});

test('a stretch is announced once, and again after a reset', () => {
  const { alerts } = make();
  assert.ok(alerts.onRoute(250, high, 'walk', every));
  assert.equal(alerts.onRoute(260, high, 'walk', every), null);
  assert.equal(alerts.onRoute(350, high, 'walk', every), null);
  alerts.reset();
  assert.ok(alerts.onRoute(350, high, 'walk', every));
});

test('after the last high stretch, and on a route with none, there is no warning', () => {
  const { alerts } = make();
  assert.equal(alerts.onRoute(1100, high, 'walk', every), null);
  assert.equal(alerts.onRoute(500, [], 'walk', every), null);
});

test('one warning at a time: the global wait holds the next one back', () => {
  const { alerts } = make();
  const slow = { areaCooldown: Infinity, globalCooldown: 60000 };
  assert.ok(alerts.onRoute(250, high, 'walk', slow));
  assert.equal(alerts.onRoute(950, high, 'walk', slow), null);   // a different stretch, but too soon
  assert.ok(alerts.onRoute(950, high, 'walk', every));
});

test('with no trip, the block under the person is announced once for a while', () => {
  const { alerts } = make();
  const first = alerts.here(1863, 'walk');
  assert.ok(first);
  assert.equal(first.area, 'This block');
  assert.equal(first.ahead, false);
  assert.equal(alerts.here(1863, 'walk'), null);                 // the same block: not again for 2 minutes
  assert.equal(alerts.here(1864, 'walk'), null);                 // another block, but the global wait (15 s) is on
  assert.ok(alerts.here(1864, 'walk', { globalCooldown: 0 }));
});
