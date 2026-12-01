import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildKit, clearKit, kitIsFar, kitStops, loadKit, saveKit } from '../src/lib/offlineKit.ts';

const here = { lat: 47.61, lng: -122.33 };
const place = (id: number, dLat: number, dLng: number, kind = 'shelter') => ({
  id, name: `Place ${id}`, kind, kindLabel: kind, lat: here.lat + dLat, lng: here.lng + dLng,
  address: null, phone: '206-555-0100', openingHours: null,
});

function memory() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); }, removeItem: (k: string) => { m.delete(k); } };
}

test('a kit keeps the nearest 3 places of each hazard, and skips a hazard that failed', async () => {
  const kit = await buildKit(here, ['earthquake', 'flood', 'other'], async (h) => {
    if (h === 'flood') throw new Error('down');
    return h === 'earthquake' ? [place(1, 0.01, 0), place(2, 0, 0.01), place(3, -0.01, 0), place(4, 0.02, 0)] : [place(1, 0.01, 0)];
  }, 5);
  assert.deepEqual(kit.byHazard, { earthquake: ['1', '2', '3'], other: ['1'] });
  assert.equal(Object.keys(kit.places).length, 3);
  assert.equal(kit.savedAt, 5);
});

test('no kit when every request fails', async () => {
  await assert.rejects(buildKit(here, ['flood'], async () => { throw new Error('offline'); }));
});

test('the places come back nearest first with a direction, and a hazard without places falls back to "other"', async () => {
  const kit = await buildKit(here, ['earthquake', 'other'], async (h) =>
    h === 'earthquake' ? [place(1, 0.02, 0), place(2, 0, 0.005)] : [place(9, -0.003, 0)]);
  const stops = kitStops(kit, 'earthquake', here);
  assert.deepEqual(stops.map((s) => s.id), ['2', '1']);
  assert.equal(stops[0].direction, 'east');
  assert.equal(stops[1].direction, 'north');
  assert.deepEqual(kitStops(kit, 'tsunami', here).map((s) => [s.id, s.direction]), [['9', 'south']]);
});

test('saved, loaded and cleared; a kit made 3 km away is far', async () => {
  const s = memory();
  const kit = await buildKit(here, ['other'], async () => [place(1, 0.01, 0)]);
  assert.equal(saveKit(kit, s), true);
  assert.deepEqual(loadKit(s), kit);
  assert.equal(kitIsFar(kit, { lat: here.lat + 0.027, lng: here.lng }), true);
  assert.equal(kitIsFar(kit, here), false);
  clearKit(s);
  assert.equal(loadKit(s), null);
});
