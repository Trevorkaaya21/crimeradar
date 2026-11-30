// Tests for the risk blocks in lib/blocks.ts: which block a point is in, the high blocks of a heatmap, and the counts that the map and the
// highlights use. Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import type { Heatmap } from '../src/api.ts';
import { GRID, blockStats, cellOf, centroid, highCells } from '../src/lib/blocks.ts';

/** A block of the grid as the API draws it: a GeoJSON ring of [lng, lat] points. */
function block(cell: number, level: 'low' | 'elevated' | 'high', score: number) {
  const row = Math.floor(cell / 100);
  const col = cell % 100;
  const s = GRID.lat0 + row * GRID.dLat;
  const w = GRID.lng0 + col * GRID.dLng;
  const n = s + GRID.dLat;
  const e = w + GRID.dLng;
  return {
    type: 'Feature' as const, properties: { cell, intensity: score / 10, level, score },
    geometry: { type: 'Polygon' as const, coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] },
  };
}
const heatmap = (features: ReturnType<typeof block>[]): Heatmap => ({ type: 'FeatureCollection', lens: 'walk', dayType: 'weekday', hour: 21, features });

test('the block of a point: row times 100 plus column, and -1 outside the grid', () => {
  assert.equal(cellOf(GRID.lat0 + 0.0005, GRID.lng0 + 0.0005), 0);
  assert.equal(cellOf(GRID.lat0 + GRID.dLat + 0.0005, GRID.lng0 + 2 * GRID.dLng + 0.0005), 102);
  assert.equal(cellOf(47.6097, -122.3422), Math.floor((47.6097 - 47.48) / 0.002) * 100 + Math.floor((-122.3422 + 122.46) / 0.003));
  assert.equal(cellOf(47.47, -122.33), -1);
  assert.equal(cellOf(47.6, -122.5), -1);
  assert.equal(cellOf(47.6, -122.2), -1);
  assert.equal(cellOf(GRID.lat0 + GRID.rows * GRID.dLat + 0.001, GRID.lng0 + 0.001), -1);
  // The grid in the answer of GET /api/risk/meta can replace the built-in one.
  assert.equal(cellOf(10.0005, 20.0005, { lat0: 10, lng0: 20, dLat: 0.001, dLng: 0.001, rows: 5, cols: 5 }), 0);
});

test('a point in the middle of a block of the heatmap finds that block', () => {
  for (const cell of [0, 1863, 2815, 13479]) {
    const c = centroid(block(cell, 'high', 50).geometry.coordinates[0]);
    assert.equal(cellOf(c.lat, c.lng), cell);
  }
});

test('the high blocks of a heatmap are found by their number', () => {
  const data = heatmap([block(1863, 'high', 55), block(1864, 'elevated', 30), block(2000, 'high', 61), block(2001, 'low', 5)]);
  assert.deepEqual([...highCells(data)].sort((a, b) => a - b), [1863, 2000]);
  assert.equal(highCells(heatmap([])).size, 0);
});

test('the counts of a heatmap, and the radar blips: the highest blocks, at least about 600 m apart', () => {
  const data = heatmap([
    block(5000, 'high', 80), block(5001, 'high', 79),   // next to each other: one blip
    block(5010, 'high', 70),                            // 30 columns away would be far; 10 columns (0.03 degrees of longitude) is far enough
    block(6000, 'elevated', 40), block(6001, 'elevated', 41), block(7000, 'low', 3),
  ]);
  const stats = blockStats(data);
  assert.deepEqual([stats.high, stats.elevated, stats.low], [3, 2, 1]);
  assert.equal(stats.top.length, 2);
  assert.deepEqual(stats.top[0], centroid(data.features[0].geometry.coordinates[0]));
  assert.deepEqual(stats.top[1], centroid(data.features[2].geometry.coordinates[0]));
  assert.equal(blockStats(data, 1).top.length, 1);
  assert.deepEqual(blockStats(null), { high: 0, elevated: 0, low: 0, top: [] });
});
