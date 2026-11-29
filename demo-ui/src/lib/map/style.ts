// The map's look: daylight and midnight palettes over the OpenFreeMap "positron" vector style (free, no
// API key), AWS terrain, hillshade and 3D buildings, plus every data layer the demo draws, inserted
// before the basemap labels.

import type { ExpressionSpecification, LayerSpecification, StyleSpecification } from 'maplibre-gl';
import { KIND_COLOR, OTHER_KIND_COLOR } from '../hazards';
import { SEVERITY_COLOR } from '../format';

export const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron';
const TERRAIN_TILES = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';
const TERRAIN_ATTRIBUTION = 'Terrain: Mapzen / AWS Terrain Tiles (Open Data on AWS)';
export const TERRAIN_SOURCE = 'terrain-dem';

export const PALETTE = {
  day: {
    land: '#eef1f6', landuse: '#e7eaf2', park: '#d9ead6', water: '#a9cdf2', waterText: '#36659a',
    building: '#dde2eb', building3d: '#d3d9e6',
    minor: '#ffffff', major: '#ffffff', casing: '#d0d6e2', motorway: '#ffe0b3', motorwayCasing: '#efbd83',
    rail: '#c4cbd8', boundary: '#b2bacb', text: '#44506c', halo: '#ffffff',
    sky: '#b9d3f3', horizon: '#eef1f6', shadow: '#5b6680', highlight: '#ffffff',
  },
  night: {
    land: '#0b0e1d', landuse: '#0e1226', park: '#0c1a1e', water: '#050a18', waterText: '#5b78b2',
    building: '#151a33', building3d: '#202650',
    minor: '#191f3d', major: '#262f63', casing: '#0f1329', motorway: '#4c3fa8', motorwayCasing: '#1a1745',
    rail: '#222a4b', boundary: '#2d345f', text: '#a6aed6', halo: '#0b0e1d',
    sky: '#05060f', horizon: '#1c2150', shadow: '#000000', highlight: '#2b3170',
  },
};
export type Palette = typeof PALETTE.day;

/** Block risk score (0-100) ramps: light map light -> dark, dark map dark -> light (more = brighter). */
export const SCORE_LIGHT: [number, string][] = [[0, '#ffe39a'], [18, '#ffb55c'], [46, '#f9773f'], [70, '#e03b3b'], [100, '#9d174d']];
export const SCORE_DARK: [number, string][] = [[0, '#5b1a5e'], [18, '#a3245f'], [46, '#e4453e'], [70, '#ff8c3a'], [100, '#ffe17d']];
export const LEVEL_COLOR = { low: '#0ca30c', elevated: '#ec835a', high: '#e5484d' } as const;
/** Inner stripe of the selected route: the level of each stretch at the time you pass it. */
export const SEGMENT_COLOR = { low: '#ffffff', elevated: '#ffd43b', high: '#7f1d1d', unknown: '#adb5bd' } as const;
/** Route colors compare the options: best = recommended, mid = moderate, worst = most exposed. */
export const ROLE_COLOR = { best: '#16a34a', mid: '#f59f00', worst: '#e03131' } as const;
export const ROLE_LABEL = { best: 'Recommended', mid: 'Moderate', worst: 'Most exposed' } as const;
export const ROLE_ORDER = { worst: 0, mid: 1, best: 2 } as const;
export type Role = keyof typeof ROLE_COLOR;
/** Hazard exposure (worst to safest), relative 0-100. */
export const EXPOSURE_RAMP: [number, string][] = [[0, '#22c55e'], [20, '#eab308'], [50, '#f97316'], [80, '#dc2626']];

type Paint = Record<string, unknown>;

/** Paint changes for one basemap layer of the positron style, or null to leave it. */
export function paintFor(layer: { id: string; type: string }, p: Palette): Paint | null {
  const { id, type: t } = layer;
  if (id.startsWith('cr-') || id.startsWith('sf-') || id === 'hillshade') return null;
  if (t === 'background') return { 'background-color': p.land };
  if (t === 'symbol') return { 'text-color': /water/.test(id) ? p.waterText : p.text, 'text-halo-color': p.halo };
  if (id === 'water') return { 'fill-color': p.water };
  if (id === 'waterway') return { 'line-color': p.water };
  if (id === 'park' || id.startsWith('landcover')) return { 'fill-color': p.park };
  if (id.startsWith('landuse')) return { 'fill-color': p.landuse };
  if (id === 'building') return { 'fill-color': p.building, 'fill-outline-color': p.building };
  if (t !== 'line' && t !== 'fill') return null;
  const key = t === 'line' ? 'line-color' : 'fill-color';
  if (id.includes('casing')) return { [key]: id.includes('motorway') ? p.motorwayCasing : p.casing };
  if (id.includes('motorway')) return { [key]: p.motorway };
  if (id.includes('major')) return { [key]: p.major };
  if (id.startsWith('highway') || id.startsWith('road') || id.startsWith('tunnel')) return { [key]: p.minor };
  if (id.startsWith('railway')) return { [key]: p.rail };
  if (id.startsWith('aeroway')) return { [key]: t === 'line' ? p.minor : p.landuse };
  if (id.startsWith('boundary')) return { [key]: p.boundary };
  return null;
}

/** Fill color for a block from its score. */
export function scoreColor(dark: boolean): ExpressionSpecification {
  return ['interpolate', ['linear'], ['get', 'score'], ...(dark ? SCORE_DARK : SCORE_LIGHT).flat()] as unknown as ExpressionSpecification;
}

export const BUILDING_OPACITY: ExpressionSpecification = ['interpolate', ['linear'], ['zoom'], 13.5, 0, 14.6, 0.82];

export function skyFor(p: Palette, dark: boolean) {
  return {
    'sky-color': p.sky, 'horizon-color': p.horizon, 'fog-color': p.land,
    'sky-horizon-blend': 0.6, 'horizon-fog-blend': 0.7, 'fog-ground-blend': 0.8, 'atmosphere-blend': dark ? 0.25 : 0.6,
  };
}

const EMPTY = { type: 'FeatureCollection', features: [] } as const;
const geo = () => ({ type: 'geojson' as const, data: EMPTY as unknown as GeoJSON.FeatureCollection });
const match = (prop: string, colors: Record<string, string>, fallback: string) =>
  ['match', ['get', prop], ...Object.entries(colors).flat(), fallback] as unknown as ExpressionSpecification;

/** Recolor the basemap, add terrain sources, 3D buildings and every data layer before the labels. */
export function prepareStyle(styleJson: StyleSpecification, dark: boolean): StyleSpecification {
  const style = JSON.parse(JSON.stringify(styleJson)) as StyleSpecification;
  const p = dark ? PALETTE.night : PALETTE.day;
  style.transition = { duration: 900, delay: 0 };
  // US highway shields need data the basemap does not have (MapLibre warns about their filters).
  style.layers = style.layers.filter((l) => !l.id.includes('shield'));
  for (const layer of style.layers) {
    const paint = paintFor(layer, p);
    if (paint) (layer as { paint?: Paint }).paint = { ...((layer as { paint?: Paint }).paint ?? {}), ...paint };
  }
  const vector = Object.entries(style.sources).find(([, s]) => s.type === 'vector')?.[0] ?? 'openmaptiles';
  const dem = { type: 'raster-dem' as const, tiles: [TERRAIN_TILES], encoding: 'terrarium' as const, tileSize: 256, maxzoom: 15 };
  Object.assign(style.sources, {
    [TERRAIN_SOURCE]: { ...dem, attribution: TERRAIN_ATTRIBUTION },
    'hillshade-dem': dem,
    'cr-risk': geo(), 'cr-routes': geo(), 'cr-segments': geo(), 'cr-area': geo(),
    'sf-hazard-grid': geo(), 'sf-hazard-zones': geo(), 'sf-alerts': geo(), 'sf-danger': geo(), 'sf-places': geo(),
  });
  style.sky = skyFor(p, dark);

  const sev = match('severity', SEVERITY_COLOR, SEVERITY_COLOR.Unknown);
  const exposure = ['interpolate', ['linear'], ['get', 'score'], ...EXPOSURE_RAMP.flat()] as unknown as ExpressionSpecification;
  const zoneColor = match('level', { high: '#dc2626', moderate: '#f97316', low: '#eab308' }, '#f97316');
  const levelOpacity = ['match', ['get', 'level'], 'high', 0.62, 'elevated', 0.46, 0.22] as unknown as ExpressionSpecification;
  const ours: LayerSpecification[] = [
    { id: 'sf-hazard-grid', type: 'fill', source: 'sf-hazard-grid', paint: { 'fill-color': exposure, 'fill-opacity': 0.42, 'fill-outline-color': 'rgba(0,0,0,0)' } },
    { id: 'sf-hazard-zones-fill', type: 'fill', source: 'sf-hazard-zones', paint: { 'fill-color': zoneColor, 'fill-opacity': 0.22 } },
    { id: 'sf-hazard-zones-line', type: 'line', source: 'sf-hazard-zones', paint: { 'line-color': zoneColor, 'line-width': 1.6, 'line-opacity': 0.8 } },
    // Block risk from GET /api/risk/heatmap: flat blocks, or 3D columns whose height follows the score.
    { id: 'cr-risk-fill', type: 'fill', source: 'cr-risk', paint: { 'fill-color': scoreColor(dark), 'fill-opacity': levelOpacity, 'fill-outline-color': 'rgba(0,0,0,0)' } },
    {
      id: 'cr-buildings-3d', type: 'fill-extrusion', source: vector, 'source-layer': 'building', minzoom: 13.5,
      layout: { visibility: 'none' }, filter: ['!=', ['get', 'hide_3d'], true],
      paint: {
        'fill-extrusion-color': p.building3d,
        'fill-extrusion-height': ['interpolate', ['linear'], ['zoom'], 13.5, 0, 14.6, ['coalesce', ['get', 'render_height'], 8]],
        'fill-extrusion-base': ['interpolate', ['linear'], ['zoom'], 13.5, 0, 14.6, ['coalesce', ['get', 'render_min_height'], 0]],
        'fill-extrusion-opacity': BUILDING_OPACITY,
      },
    },
    {
      id: 'cr-risk-3d', type: 'fill-extrusion', source: 'cr-risk', layout: { visibility: 'none' }, filter: ['!=', ['get', 'level'], 'low'],
      paint: {
        'fill-extrusion-color': scoreColor(dark),
        'fill-extrusion-height': ['*', ['get', 'score'], 4],
        'fill-extrusion-base': 0,
        'fill-extrusion-opacity': 0.7,
        'fill-extrusion-vertical-gradient': true,
      },
    },
    // The assistant's "area" answer: a highlighted circle.
    { id: 'cr-area-fill', type: 'fill', source: 'cr-area', paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.22 } },
    { id: 'cr-area-line', type: 'line', source: 'cr-area', paint: { 'line-color': ['get', 'color'], 'line-width': 2.5, 'line-dasharray': [2, 1.2] } },
    { id: 'sf-alerts-fill', type: 'fill', source: 'sf-alerts', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': sev, 'fill-opacity': 0.16 } },
    { id: 'sf-alerts-line', type: 'line', source: 'sf-alerts', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'line-color': sev, 'line-width': 2, 'line-dasharray': [2, 1.5] } },
    { id: 'sf-danger-fill', type: 'fill', source: 'sf-danger', paint: { 'fill-color': '#ef4444', 'fill-opacity': 0.2 } },
    { id: 'sf-danger-line', type: 'line', source: 'sf-danger', paint: { 'line-color': '#ef4444', 'line-width': 2.5, 'line-dasharray': [2, 1.2] } },
    { id: 'cr-routes-hit', type: 'line', source: 'cr-routes', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#000000', 'line-opacity': 0, 'line-width': 22 } },
    {
      id: 'cr-routes-glow', type: 'line', source: 'cr-routes', filter: ['==', ['get', 'sel'], 1], layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: { 'line-color': ['get', 'color'], 'line-width': ['+', ['get', 'w'], 16], 'line-blur': 12, 'line-opacity': 0.55 },
    },
    {
      id: 'cr-routes-casing', type: 'line', source: 'cr-routes', layout: { 'line-cap': 'round', 'line-join': 'round', 'line-sort-key': ['get', 'sort'] },
      paint: { 'line-color': '#ffffff', 'line-width': ['+', ['get', 'w'], 5], 'line-opacity': 0.95 },
    },
    {
      id: 'cr-routes-line', type: 'line', source: 'cr-routes', layout: { 'line-cap': 'round', 'line-join': 'round', 'line-sort-key': ['get', 'sort'] },
      paint: { 'line-color': ['get', 'color'], 'line-width': ['get', 'w'], 'line-opacity': ['case', ['==', ['get', 'sel'], 1], 1, 0.9] },
    },
    // The selected route's stretches by level (from the API's `segments`).
    {
      id: 'cr-segments', type: 'line', source: 'cr-segments', layout: { 'line-cap': 'butt', 'line-join': 'round' },
      paint: { 'line-color': match('level', SEGMENT_COLOR, SEGMENT_COLOR.unknown), 'line-width': 3.2, 'line-opacity': 0.95 },
    },
  ];
  const firstSymbol = style.layers.findIndex((l) => l.type === 'symbol');
  style.layers.splice(firstSymbol < 0 ? style.layers.length : firstSymbol, 0, ...ours);
  const hillAt = style.layers.findIndex((l) => l.id === 'waterway');
  style.layers.splice(hillAt < 0 ? 1 : hillAt, 0, {
    id: 'hillshade', type: 'hillshade', source: 'hillshade-dem',
    paint: { 'hillshade-exaggeration': 0.2, 'hillshade-shadow-color': p.shadow, 'hillshade-highlight-color': p.highlight, 'hillshade-accent-color': p.shadow },
  });
  // Safe places on top of everything, with names when zoomed in.
  style.layers.push(
    {
      id: 'sf-places', type: 'circle', source: 'sf-places',
      paint: {
        'circle-color': match('kind', KIND_COLOR, OTHER_KIND_COLOR),
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 4.5, 16, 8],
        'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5,
      },
    },
    {
      id: 'sf-places-label', type: 'symbol', source: 'sf-places', minzoom: 14.5,
      layout: { 'text-field': ['get', 'name'], 'text-font': ['Noto Sans Regular'], 'text-size': 11, 'text-offset': [0, 1.1], 'text-anchor': 'top', 'text-optional': true },
      paint: { 'text-color': p.text, 'text-halo-color': p.halo, 'text-halo-width': 1.4 },
    },
  );
  return style;
}
