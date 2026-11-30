// Tests for the highlight cards of the crime map in lib/insights.ts. Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import type { RiskMeta } from '../src/api.ts';
import { daysWord, makeInsights, monthYear } from '../src/lib/insights.ts';

// The numbers of the real answer of GET /api/risk/meta (backend/deploy/examples/risk_meta.json).
const meta = {
  model: 'grid-lens-v1',
  dataAsOf: '2026-11-27T23:03:59',
  history: { from: '2024-11-13', to: '2026-11-13', years: 2 },
  lenses: [
    { key: 'walk', label: 'Crimes against people on foot', levels: { elevated: 1.181, high: 6.179 }, redactedShare: 0.421, peakHour: { weekday: 20, weekend: 1 } },
    { key: 'park', label: 'Crimes against parked cars', levels: { elevated: 3.17, high: 12.485 }, redactedShare: 0.002, peakHour: { weekday: 18, weekend: 22 } },
    { key: 'home', label: 'Burglary', levels: { elevated: 1.323, high: 5.799 }, redactedShare: 0.031, peakHour: { weekday: 3, weekend: 4 } },
  ],
} as RiskMeta;

const ids = (list: { id: string }[]) => list.map((i) => i.id);

test('walk, weekday, 9 PM, with the blocks loaded: peak, blocks, hidden, a note, another view and the data window', () => {
  const list = makeInsights({ meta, lens: 'walk', dayType: 'weekday', hour: 21, blocks: { high: 12, elevated: 40 } });
  assert.deepEqual(ids(list), ['peak', 'blocks', 'hidden', 'lowscore', 'lens-park', 'window']);
  const peak = list[0];
  assert.equal(peak.title, '8 PM is the busiest hour');
  assert.equal(peak.hint, 'Show 8 PM');
  assert.deepEqual(peak.action, { kind: 'hour', hour: 20 });
  assert.deepEqual(peak.icon, { kind: 'band', band: 3 });
  assert.match(peak.body, /on weekdays\.$/);
});

test('at the busiest hour the first card says so, and a weekend has its own busiest hour', () => {
  assert.equal(makeInsights({ meta, lens: 'walk', dayType: 'weekday', hour: 20, blocks: null })[0].hint, 'You are looking at it');
  const weekend = makeInsights({ meta, lens: 'walk', dayType: 'weekend', hour: 12, blocks: null })[0];
  assert.equal(weekend.title, '1 AM is the busiest hour');
  assert.match(weekend.body, /on weekends\.$/);
});

test('the card about the blocks waits for the map, counts one block in the singular and says so when there is none', () => {
  assert.ok(!ids(makeInsights({ meta, lens: 'walk', dayType: 'weekday', hour: 9, blocks: null })).includes('blocks'));
  const one = makeInsights({ meta, lens: 'walk', dayType: 'weekday', hour: 9, blocks: { high: 1, elevated: 1 } }).find((i) => i.id === 'blocks')!;
  assert.equal(one.title, '1 high-score block');
  assert.match(one.body, /^1 more block is elevated/);
  assert.deepEqual(one.visual, { kind: 'level', level: 'high' });
  const none = makeInsights({ meta, lens: 'walk', dayType: 'weekday', hour: 9, blocks: { high: 0, elevated: 5 } }).find((i) => i.id === 'blocks')!;
  assert.equal(none.title, 'No high-score blocks');
  assert.deepEqual(none.visual, { kind: 'level', level: 'low' });
});

test('the card about hidden reports shows only when the city hides at least 5 percent, with the share as a meter', () => {
  const walk = makeInsights({ meta, lens: 'walk', dayType: 'weekday', hour: 9, blocks: null }).find((i) => i.id === 'hidden')!;
  assert.equal(walk.title, '42% of these reports have no place');
  assert.deepEqual(walk.visual, { kind: 'meters', rows: [{ label: 'Hidden', value: 0.421, on: true }, { label: 'On the map', value: 1 - 0.421, on: false }] });
  for (const lens of ['park', 'home'] as const) {
    assert.ok(!ids(makeInsights({ meta, lens, dayType: 'weekday', hour: 9, blocks: null })).includes('hidden'), lens);
  }
});

test('"try another view" goes round the three lenses and switches the lens when it is tapped', () => {
  const other = (lens: 'walk' | 'park' | 'home') => makeInsights({ meta, lens, dayType: 'weekday', hour: 9, blocks: null }).find((i) => i.id.startsWith('lens-'))!;
  assert.equal(other('walk').id, 'lens-park');
  assert.equal(other('park').id, 'lens-home');
  assert.equal(other('home').id, 'lens-walk');
  assert.equal(other('walk').title, 'Park crimes peak at 6 PM');
  assert.deepEqual(other('walk').action, { kind: 'lens', lens: 'park' });
  assert.deepEqual(other('park').action, { kind: 'lens', lens: 'home' });
});

test('every card has a title, a body and a hint, and no card ranks or names a neighborhood', () => {
  for (const lens of ['walk', 'park', 'home'] as const) {
    for (const dayType of ['weekday', 'weekend'] as const) {
      for (const i of makeInsights({ meta, lens, dayType, hour: 14, blocks: { high: 3, elevated: 9 } })) {
        assert.ok(i.title && i.body && i.hint && i.kicker, `${lens} ${dayType} ${i.id}`);
        assert.doesNotMatch(`${i.title} ${i.body}`, /\b(downtown|belltown|capitol hill|ranked|ranking|most dangerous|safest area|worst area)\b/i, i.id);
      }
    }
  }
});

test('no lens in the answer, no cards (the crime map waits for the server)', () => {
  assert.deepEqual(makeInsights({ meta: { ...meta, lenses: [] }, lens: 'walk', dayType: 'weekday', hour: 9, blocks: null }), []);
});

test('words: the month and the year of a date, and weekdays or weekends in a sentence', () => {
  assert.equal(monthYear('2024-11-13'), 'Nov 2024');
  assert.equal(monthYear('2026-01-02T10:00'), 'Jan 2026');
  assert.equal(daysWord('weekday'), 'weekdays');
  assert.equal(daysWord('weekend'), 'weekends');
});
