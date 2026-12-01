// The blocks of the risk model, as plain functions: which block a point is in, the high blocks of a heatmap, and the counts that the map and
// the highlights use. Nothing here needs the browser or the network, so `npm test` can test it. The loading is in heatmap.ts.

import type { Heatmap } from '../api';

/** The grid of the risk model (GET /api/risk/meta has it too). A block is 0.002 degrees tall and 0.003 wide. */
export interface Grid { lat0: number; lng0: number; dLat: number; dLng: number; rows: number; cols: number }
export const GRID: Grid = { lat0: 47.48, lng0: -122.46, dLat: 0.002, dLng: 0.003, rows: 135, cols: 80 };

/** The number of the block that holds a point (row * 100 + column, as the API numbers them), or -1 outside the grid. */
export function cellOf(lat: number, lng: number, g: Grid = GRID): number {
  const row = Math.floor((lat - g.lat0) / g.dLat);
  const col = Math.floor((lng - g.lng0) / g.dLng);
  return row >= 0 && row < g.rows && col >= 0 && col < g.cols ? row * 100 + col : -1;
}

/** The numbers of the high blocks of a heatmap. */
export const highCells = (data: Heatmap): Set<number> => new Set(data.features.filter((f) => f.properties.level === 'high').map((f) => f.properties.cell));

/** The middle of a block (GeoJSON ring: [lng, lat] pairs, the first point repeated at the end). */
export function centroid(ring: number[][]): { lat: number; lng: number } {
  let lat = 0;
  let lng = 0;
  const n = Math.max(1, ring.length - 1);
  for (let i = 0; i < n; i++) { lng += ring[i][0]; lat += ring[i][1]; }
  return { lat: lat / n, lng: lng / n };
}

export interface BlockStats {
  high: number;
  elevated: number;
  low: number;
  /** The highest-scoring blocks, at least about 600 m apart (they get the radar blips on the map). */
  top: { lat: number; lng: number }[];
}

export function blockStats(data: Heatmap | null, maxBlips = 6): BlockStats {
  const out: BlockStats = { high: 0, elevated: 0, low: 0, top: [] };
  if (!data) return out;
  for (const f of data.features) out[f.properties.level] += 1;
  const ranked = data.features.filter((f) => f.properties.level === 'high').sort((a, b) => b.properties.score - a.properties.score);
  for (const f of ranked) {
    if (out.top.length >= maxBlips) break;
    const c = centroid(f.geometry.coordinates[0]);
    if (out.top.some((p) => Math.abs(p.lat - c.lat) < 0.0055 && Math.abs(p.lng - c.lng) < 0.008)) continue;
    out.top.push(c);
  }
  return out;
}
