// Tests for the Day Dial maths in lib/dial.ts. Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import { bandOfHour, type Band } from '../src/lib/clock.ts';
import {
  BAND_HOURS, BAND_LABEL, BAND_PICK_HOUR, DIAL_ORDER, angleOfHour, bandAtAngle, bandMidAngle, bandStartAngle, hourAtAngle, polar, turnTo, wedgePath,
} from '../src/lib/dial.ts';

const near = (a: number, b: number, eps = 1e-6) => assert.ok(Math.abs(a - b) < eps, `${a} is not near ${b}`);

test('noon is at the top, 6 PM at the right, midnight at the bottom and 6 AM at the left', () => {
  assert.equal(angleOfHour(12), 0);
  assert.equal(angleOfHour(18), 90);
  assert.equal(angleOfHour(0), 180);
  assert.equal(angleOfHour(24), 180);
  assert.equal(angleOfHour(6), 270);
  near(angleOfHour(21 + 41 / 60), 145.25);
});

test('every hour of the day is on the dial, and the dial agrees with the time bands in clock.ts', () => {
  for (let hour = 0; hour < 24; hour++) {
    const mid = angleOfHour(hour + 0.5);
    assert.equal(bandAtAngle(mid), bandOfHour(hour), `hour ${hour}`);
    assert.equal(hourAtAngle(mid), hour, `hour ${hour}`);
  }
});

test('the hour under an angle: the first edge of an hour belongs to that hour, and turns of more than 360 degrees wrap', () => {
  assert.equal(hourAtAngle(0), 12);
  assert.equal(hourAtAngle(90), 18);
  assert.equal(hourAtAngle(180), 0);
  assert.equal(hourAtAngle(270), 6);
  assert.equal(hourAtAngle(14.99), 12);
  assert.equal(hourAtAngle(15), 13);
  assert.equal(hourAtAngle(-1), 11);
  assert.equal(hourAtAngle(359.9), 11);
  assert.equal(hourAtAngle(720), 12);
});

test('the four times of day sit in this order: morning, afternoon, evening, night', () => {
  assert.deepEqual([...DIAL_ORDER], [1, 2, 3, 0]);
  assert.deepEqual(DIAL_ORDER.map(bandStartAngle), [270, 0, 90, 180]);
  assert.deepEqual(DIAL_ORDER.map(bandMidAngle), [315, 45, 135, 225]);
  for (const b of DIAL_ORDER) assert.equal(bandAtAngle(bandMidAngle(b)), b);
});

test('each key has a name, its hours, and an hour of its own part of the day to choose', () => {
  assert.deepEqual(DIAL_ORDER.map((b) => BAND_LABEL[b]), ['Morning', 'Afternoon', 'Evening', 'Night']);
  for (const b of DIAL_ORDER) {
    assert.equal(bandOfHour(BAND_PICK_HOUR[b]), b);
    assert.match(BAND_HOURS[b], /^\d+ [AP]M–\d+ [AP]M$/);
  }
});

test('the time of day under an angle: the edges, a negative angle and more than a full turn', () => {
  assert.equal(bandAtAngle(0), 2);
  assert.equal(bandAtAngle(89.9), 2);
  assert.equal(bandAtAngle(90), 3);
  assert.equal(bandAtAngle(180), 0);
  assert.equal(bandAtAngle(270), 1);
  assert.equal(bandAtAngle(359.9), 1);
  assert.equal(bandAtAngle(-10), 1);
  assert.equal(bandAtAngle(450), 3);
});

test('points on a circle: 0 degrees is up and the angle grows clockwise', () => {
  const [x0, y0] = polar(100, 100, 50, 0);
  near(x0, 100); near(y0, 50);
  const [x1, y1] = polar(100, 100, 50, 90);
  near(x1, 150); near(y1, 100);
  const [x2, y2] = polar(100, 100, 50, 180);
  near(x2, 100); near(y2, 150);
  const [x3, y3] = polar(100, 100, 50, 270);
  near(x3, 50); near(y3, 100);
});

test('a wedge is a closed ring segment: two arcs and two lines', () => {
  const d = wedgePath(100, 100, 30, 80, 0, 90);
  assert.ok(d.startsWith('M 100 20 A 80 80 0 0 1 180 100 L 130 100 A 30 30 0 0 0 100 70'), d);
  assert.ok(d.endsWith('Z'));
  assert.equal(d.split('A').length - 1, 2);
  assert.match(wedgePath(100, 100, 30, 80, 0, 200), /A 80 80 0 1 1/);
});

/** Every point where a path command ends (M, L and the last two numbers of A), as [distance from the middle, angle clockwise from the top]. */
function endpoints(d: string, cx: number, cy: number): [number, number][] {
  const out: [number, number][] = [];
  for (const m of d.matchAll(/([MLA])([^MLAZ]*)/g)) {
    const n = m[2].trim().split(/\s+/).map(Number);
    const [x, y] = [n[n.length - 2], n[n.length - 1]];
    out.push([Math.hypot(x - cx, y - cy), (((Math.atan2(x - cx, cy - y) * 180) / Math.PI) + 360) % 360]);
  }
  return out;
}

test('a wedge with rounded corners: two long arcs, four corner arcs and two straight edges, all inside the ring and the sector', () => {
  const d = wedgePath(100, 100, 30, 80, 0, 90, 6);
  assert.ok(d.startsWith('M ') && d.endsWith('Z'), d);
  assert.equal(d.split('A').length - 1, 6);
  assert.equal(d.split('L').length - 1, 2);
  const pts = endpoints(d, 100, 100);
  assert.equal(pts.length, 9);
  near(pts[0][0], 80, 0.02);   // it starts on the outer circle
  for (const [r, a] of pts) {
    assert.ok(r >= 30 - 0.05 && r <= 80 + 0.05, `distance ${r}`);
    assert.ok(a >= -0.05 && a <= 90.05, `angle ${a}`);
  }
  // A corner that is too big for the ring is made smaller, so the path stays valid.
  assert.ok(endpoints(wedgePath(100, 100, 30, 40, 0, 90, 50), 100, 100).every(([r]) => r >= 29.9 && r <= 40.1));
  // No rounding gives the plain path of the first version.
  assert.equal(wedgePath(100, 100, 30, 80, 0, 90, 0), wedgePath(100, 100, 30, 80, 0, 90));
});

test('the pointer takes the short way round', () => {
  assert.equal(turnTo(350, 10), 370);
  assert.equal(turnTo(10, 350), -10);
  assert.equal(turnTo(90, 135), 135);
  assert.equal(turnTo(370, 190), 190);
  near(turnTo(0, 0), 0);
});

// A band can be typed as a Band: the keys of the card use them as numbers.
const _bands: Band[] = [0, 1, 2, 3];
void _bands;
