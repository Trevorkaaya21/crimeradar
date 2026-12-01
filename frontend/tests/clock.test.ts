// Tests for the clock helpers in lib/clock.ts. Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import {
  bandOfHour, clockLabel, greeting, hourLabel, isDarkHour, leaveAtIso, nextQuarter, seattleClock, seattleDate, timeOfIso, type Band,
} from '../src/lib/clock.ts';

test('the greeting changes at the same hours as the time-of-day bands', () => {
  const word: Record<Band, string> = { 0: 'Hello', 1: 'Good morning', 2: 'Good afternoon', 3: 'Good evening' };
  for (let hour = 0; hour < 24; hour++) {
    assert.equal(greeting(hour), word[bandOfHour(hour)], `at ${hour}:00`);
  }
});

test('the bands start at midnight, 6 AM, noon and 6 PM', () => {
  assert.deepEqual([0, 5, 6, 11, 12, 17, 18, 23].map(bandOfHour), [0, 0, 1, 1, 2, 2, 3, 3]);
});

test('clock labels use a 12-hour clock', () => {
  assert.equal(clockLabel(0, 5), '12:05 AM');
  assert.equal(clockLabel(12, 0), '12:00 PM');
  assert.equal(clockLabel(21, 41), '9:41 PM');
  assert.equal(hourLabel(0), '12 AM');
  assert.equal(hourLabel(9), '9 AM');
  assert.equal(hourLabel(12), '12 PM');
  assert.equal(hourLabel(21), '9 PM');
});

test('the map takes the dusk light from 6 PM to 6 AM', () => {
  assert.deepEqual([0, 5, 6, 12, 17, 18, 23].map(isDarkHour), [true, true, false, false, false, true, true]);
});

test('Seattle time and the day type: Saturday and Sunday are the weekend', () => {
  // 2026-11-28 is a Saturday; 20:00 UTC is noon in Seattle (UTC-8 in November).
  assert.deepEqual(seattleClock(new Date('2026-11-28T20:00:00Z')), { hour: 12, minute: 0, weekend: true });
  assert.equal(seattleClock(new Date('2026-11-29T07:30:00Z')).weekend, true);     // Saturday 11:30 PM in Seattle, Sunday in UTC
  assert.equal(seattleClock(new Date('2026-11-29T09:00:00Z')).weekend, true);     // Sunday 1 AM in Seattle
  assert.deepEqual(seattleClock(new Date('2026-11-30T20:15:00Z')), { hour: 12, minute: 15, weekend: false });   // Monday
  assert.equal(seattleClock(new Date('2026-11-28T07:59:00Z')).weekend, false);    // Friday 11:59 PM in Seattle
});

test('a departure for the API is "now" or a local date-time of Seattle', () => {
  assert.equal(leaveAtIso(null), 'now');
  assert.match(leaveAtIso('09:30'), /^\d{4}-\d{2}-\d{2}T09:30$/);
  assert.match(seattleDate(), /^\d{4}-\d{2}-\d{2}$/);
  assert.match(nextQuarter(), /^([01]\d|2[0-3]):(00|15|30|45)$/);
  assert.equal(timeOfIso('2026-11-28T21:30'), '21:30');
});

test('tomorrow in Seattle counts calendar days, also on the night the clocks fall back', async () => {
  const { seattleDate } = await import('../src/lib/clock.ts');
  // 2026-11-01 is the fall-back night (01:59 PDT -> 01:00 PST). At 23:30 PST on Nov 1, tomorrow is Nov 2.
  assert.equal(seattleDate(1, new Date('2026-11-02T07:30:00Z')), '2026-11-02');
  assert.equal(seattleDate(0, new Date('2026-11-02T07:30:00Z')), '2026-11-01');
  assert.equal(seattleDate(1, new Date('2026-12-31T20:00:00Z')), '2027-01-01');
});
