import { test } from 'node:test';
import assert from 'node:assert/strict';
import { saveStyle, saveView, savedStyle, savedView } from '../src/lib/map/bootCache.ts';

function memory() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); }, m };
}

test('a saved style comes back, a broken one does not', () => {
  const s = memory();
  assert.equal(savedStyle(s), null);
  const style = { version: 8, sources: {}, layers: [] } as never;
  saveStyle(style, s, 1000);
  assert.deepEqual(savedStyle(s), { style, savedAt: 1000 });
  s.m.set('crimeradar.map.style.v1', '{not json');
  assert.equal(savedStyle(s), null);
  s.m.set('crimeradar.map.style.v1', JSON.stringify({ style: { version: 7, layers: [] }, savedAt: 1 }));
  assert.equal(savedStyle(s), null);
});

test('the last map area comes back only if it is a Seattle view', () => {
  const s = memory();
  saveView({ lng: -122.3321234, lat: 47.6062987, zoom: 14.256 }, s);
  assert.deepEqual(savedView(s), { lng: -122.33212, lat: 47.6063, zoom: 14.26 });
  saveView({ lng: -73.98, lat: 40.75, zoom: 14 }, s); // New York
  assert.equal(savedView(s), null);
  saveView({ lng: -122.33, lat: 47.6, zoom: 3 }, s); // the whole country
  assert.equal(savedView(s), null);
});

test('no storage at all is fine', () => {
  assert.equal(savedStyle(null), null);
  assert.equal(savedView(null), null);
  saveView({ lng: -122.33, lat: 47.6, zoom: 14 }, null);
});
