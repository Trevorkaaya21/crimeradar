// The map's look: day and night palettes in the manner of Apple Maps over the OpenFreeMap "positron" vector
// style (free, no API key), AWS terrain, hillshade and 3D buildings, plus every data layer CrimeRadar draws
// (block risk from the API, routes, alerts, hazards, safe places), inserted before the basemap labels.

import type { ExpressionSpecification, LayerSpecification, StyleSpecification } from 'maplibre-gl';
import { KIND_COLOR, OTHER_KIND_COLOR } from '../hazards';
import { SEVERITY_COLOR } from '../format';

export const STYLE_URL = 'https://tiles.openfreemap.org/styles/positron';
const TERRAIN_TILES = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png';
const TERRAIN_ATTRIBUTION = 'Terrain: Mapzen / AWS Terrain Tiles (Open Data on AWS)';
export const TERRAIN_SOURCE = 'terrain-dem';

// Satellite pictures: by default the USGS National Map imagery (orthoimagery of the United States from the US
// government: public domain, free, no key, open to any site). It is sharp to zoom 16 and stretched above that. Set
// VITE_SATELLITE_TILES (a {z}/{y}/{x} or {z}/{x}/{y} tile URL you may use) and VITE_SATELLITE_ATTRIBUTION to use
// another source, or VITE_SATELLITE_TILES=off to hide the Satellite choice.
const env = import.meta.env as Record<string, string | undefined>;
const USGS_TILES = 'https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}';
const USGS_ATTRIBUTION = 'Imagery: <a href="https://www.usgs.gov/programs/national-geospatial-program/national-map" target="_blank" rel="noopener">USGS The National Map</a> (public domain)';
const chosenTiles = env.VITE_SATELLITE_TILES === 'off' ? '' : env.VITE_SATELLITE_TILES || USGS_TILES;
export const SAT_TILES = chosenTiles;
export const SAT_ATTRIBUTION = env.VITE_SATELLITE_TILES && env.VITE_SATELLITE_TILES !== 'off' ? env.VITE_SATELLITE_ATTRIBUTION || '' : USGS_ATTRIBUTION;
/** The deepest zoom the pictures have; the map stretches them past it. */
const SAT_MAXZOOM = env.VITE_SATELLITE_TILES ? 19 : 16;
export const SATELLITE_AVAILABLE = SAT_TILES.length > 0;
export const SAT_SOURCE = 'cr-satellite';
export const SAT_LAYER = 'cr-satellite';
/** Close up (zoom 16 and in), sharper pictures: USDA NAIP aerial photos (30-60 cm a pixel, public domain), cut to
 *  each tile by the USGS image service. Only with the default imagery. */
export const SAT_HD_SOURCE = 'cr-satellite-hd';
export const SAT_HD_LAYER = 'cr-satellite-hd';
export const SAT_HD = !env.VITE_SATELLITE_TILES;
const NAIP_TILES = 'https://imagery.nationalmap.gov/arcgis/rest/services/USGSNAIPImagery/ImageServer/exportImage?bbox={bbox-epsg-3857}&bboxSR=3857&imageSR=3857&size=256,256&format=jpg&f=image';

export const PALETTE = {
  // Day, in the manner of Apple Maps: light warm-gray land, soft green parks, sky-blue water, white streets with a faint
  // casing, yellow highways, light gray buildings and quiet gray labels.
  day: {
    land: '#f4f3ef', landuse: '#ecebe6', park: '#cfe8bf', water: '#a8d5f7', waterText: '#244f78',
    building: '#e4e2dd', building3d: '#dddbd5',
    minor: '#ffffff', major: '#ffffff', casing: '#dcd9d2', motorway: '#fcd26a', motorwayCasing: '#e8b13b',
    rail: '#d3d0c9', boundary: '#c9c5be', text: '#4a4a50', halo: '#ffffff',
    sky: '#cde4f7', horizon: '#f1f4f7', fog: '#eef1f4', shadow: '#5f6368', highlight: '#ffffff', routeCasing: '#ffffff',
  },
  // Night, in the manner of Apple Maps' dark mode: deep blue-gray land, dark navy water, dim green parks, gray streets,
  // muted gold highways and light gray labels.
  night: {
    land: '#22262c', landuse: '#262a31', park: '#203328', water: '#152a40', waterText: '#8fb7dd',
    building: '#2c3037', building3d: '#3b4048',
    minor: '#3b4049', major: '#4a505a', casing: '#1b1e23', motorway: '#8f7440', motorwayCasing: '#2a2418',
    rail: '#3a3e45', boundary: '#4d525a', text: '#d6d9de', halo: '#1a1d21',
    sky: '#121822', horizon: '#2a3240', fog: '#20252c', shadow: '#000000', highlight: '#3a404a', routeCasing: '#ffffff',
  },
  // Satellite view: the imagery shows through, so land, water and flat buildings are clear. Roads are thin, faint
  // white lines (so the pictures and the buildings lead), labels stay on top (white with a dark halo), and the
  // 3D buildings are light so they stand out.
  sat: {
    land: 'rgba(0,0,0,0)', landuse: 'rgba(0,0,0,0)', park: 'rgba(0,0,0,0)', water: 'rgba(0,0,0,0)', waterText: '#d6ebff',
    building: 'rgba(0,0,0,0)', building3d: '#e9e1d3',
    minor: 'rgba(255,255,255,0.24)', major: 'rgba(255,255,255,0.5)', casing: 'rgba(0,0,0,0)', motorway: 'rgba(255,226,170,0.8)', motorwayCasing: 'rgba(0,0,0,0)',
    rail: 'rgba(255,255,255,0.2)', boundary: 'rgba(255,255,255,0.3)', text: '#ffffff', halo: 'rgba(24,16,8,0.85)',
    sky: '#bcd0dd', horizon: '#efe6d5', fog: '#efe6d5', shadow: '#000000', highlight: '#ffffff', routeCasing: '#ffffff',
  },
};
export type Palette = typeof PALETTE.day;

// Block risk score (0 to 100): a sequential "fire" ramp that is all warm (no pink, no purple). Day: honey to oxblood on the
// paper map (more = darker). Dusk: brick to cream (more = brighter).
export const SCORE_LIGHT: [number, string][] = [[0, '#f6d98a'], [18, '#f0b055'], [46, '#e4793a'], [70, '#c8472f'], [100, '#7d1f2a']];
export const SCORE_DARK: [number, string][] = [[0, '#7a3b2c'], [18, '#b8502f'], [46, '#e87d3a'], [70, '#f6b94f'], [100, '#fff1c2']];
export const LEVEL_COLOR = { low: '#3a8350', elevated: '#d98a2b', high: '#c8472f' } as const;
/** The inner stripe of the selected route: the level of each stretch at the time you pass it. */
export const SEGMENT_COLOR = { low: '#ffffff', elevated: '#ffd166', high: '#5c1a12', unknown: '#b5aa97' } as const;
/** Route colors compare the options: best = recommended, mid = moderate, worst = most dangerous. */
export const ROLE_COLOR = { best: '#2d8a55', mid: '#e09a26', worst: '#c8472f' } as const;
export const ROLE_LABEL = { best: 'Recommended', mid: 'Moderate risk', worst: 'Most dangerous' } as const;
export const ROLE_ORDER = { worst: 0, mid: 1, best: 2 } as const;
export type Role = keyof typeof ROLE_COLOR;
/** Hazard exposure (worst to safest), relative 0-100. */
export const EXPOSURE_RAMP: [number, string][] = [[0, '#5fa86a'], [20, '#e6c04d'], [50, '#e68a3a'], [80, '#c8472f']];

type Paint = Record<string, unknown>;

/** Paint changes for one basemap layer of the positron style, or null to leave it. */
export function paintFor(layer: { id: string; type: string }, p: Palette): Paint | null {
  const { id, type: t } = layer;
  if (id.startsWith('cr-') || id.startsWith('bc-') || id === 'hillshade') return null;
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

/** MapLibre fill color from a block's `score` (0 to 100), for the day or the dusk palette. */
export function scoreColor(dark: boolean): ExpressionSpecification {
  return ['interpolate', ['linear'], ['get', 'score'], ...(dark ? SCORE_DARK : SCORE_LIGHT).flat()] as unknown as ExpressionSpecification;
}

/** A building grows from the ground between two zoom levels (so it does not pop in). */
const rise = (from: number, to: number, key: string, fallback: number) =>
  ['interpolate', ['linear'], ['zoom'], from, 0, to, ['coalesce', ['get', key], fallback]] as ExpressionSpecification;
export const BUILDING_MINZOOM = 13.5;
export const BUILDING_HEIGHT = rise(13.5, 14.6, 'render_height', 8);
export const BUILDING_BASE = rise(13.5, 14.6, 'render_min_height', 0);
export const BUILDING_OPACITY: ExpressionSpecification = ['interpolate', ['linear'], ['zoom'], 13.5, 0, 14.6, 0.82];
/** On satellite pictures the buildings show from farther away, grow sooner to full height and are a little stronger, so the 3D shapes read clearly. */
export const SAT_BUILDING_MINZOOM = 12.8;
export const SAT_BUILDING_HEIGHT = rise(12.8, 13.8, 'render_height', 8);
export const SAT_BUILDING_BASE = rise(12.8, 13.8, 'render_min_height', 0);
export const SAT_BUILDING_OPACITY: ExpressionSpecification = ['interpolate', ['linear'], ['zoom'], 12.8, 0, 13.6, 0.86];
/** At night the pictures dim only a little: the point of this view is to see the buildings. */
export const SAT_NIGHT_BRIGHTNESS = 0.85;

export function skyFor(p: Palette, dark: boolean) {
  return {
    'sky-color': p.sky, 'horizon-color': p.horizon, 'fog-color': p.fog,
    'sky-horizon-blend': 0.6, 'horizon-fog-blend': 0.7, 'fog-ground-blend': 0.8, 'atmosphere-blend': dark ? 0.2 : 0.5,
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
    'bc-hazard-grid': geo(), 'bc-hazard-zones': geo(), 'bc-alerts': geo(), 'bc-danger': geo(), 'bc-places': geo(),
  });
  style.sky = skyFor(p, dark);
  // The satellite picture sits just above the background, under every road, fill and label. It starts
  // hidden: MapLibre does not fetch tiles for a source whose layers are all hidden.
  if (SATELLITE_AVAILABLE) {
    style.sources[SAT_SOURCE] = { type: 'raster', tiles: [SAT_TILES], tileSize: 256, maxzoom: SAT_MAXZOOM, attribution: SAT_ATTRIBUTION };
    const bgAt = style.layers.findIndex((l) => l.type === 'background');
    style.layers.splice(bgAt + 1, 0, {
      id: SAT_LAYER, type: 'raster', source: SAT_SOURCE, layout: { visibility: 'none' },
      paint: { 'raster-fade-duration': 250, 'raster-saturation': 0.08, 'raster-brightness-max': dark ? SAT_NIGHT_BRIGHTNESS : 1 },
    });
    if (SAT_HD) {
      style.sources[SAT_HD_SOURCE] = { type: 'raster', tiles: [NAIP_TILES], tileSize: 256, minzoom: 15, maxzoom: 19, attribution: 'Close-up imagery: USDA NAIP via USGS (public domain)' };
      style.layers.splice(bgAt + 2, 0, {
        id: SAT_HD_LAYER, type: 'raster', source: SAT_HD_SOURCE, minzoom: 15.5, layout: { visibility: 'none' },
        paint: { 'raster-fade-duration': 300, 'raster-saturation': 0.08, 'raster-brightness-max': dark ? SAT_NIGHT_BRIGHTNESS : 1 },
      });
    }
  }

  const sev =match('severity', SEVERITY_COLOR, SEVERITY_COLOR.Unknown);
  const exposure = ['interpolate', ['linear'], ['get', 'score'], ...EXPOSURE_RAMP.flat()] as unknown as ExpressionSpecification;
  const zoneColor = match('level', { high: '#c8472f', moderate: '#e0832f', low: '#e2b740' }, '#e0832f');
  const levelOpacity = ['match', ['get', 'level'], 'high', 0.62, 'elevated', 0.46, 0.22] as unknown as ExpressionSpecification;
  const ours: LayerSpecification[] = [
    { id: 'bc-hazard-grid', type: 'fill', source: 'bc-hazard-grid', paint: { 'fill-color': exposure, 'fill-opacity': 0.42, 'fill-outline-color': 'rgba(0,0,0,0)' } },
    { id: 'bc-hazard-zones-fill', type: 'fill', source: 'bc-hazard-zones', paint: { 'fill-color': zoneColor, 'fill-opacity': 0.22 } },
    { id: 'bc-hazard-zones-line', type: 'line', source: 'bc-hazard-zones', paint: { 'line-color': zoneColor, 'line-width': 1.6, 'line-opacity': 0.8 } },
    // Block risk from GET /api/risk/heatmap: flat blocks, or 3D columns whose height follows the score.
    { id: 'cr-risk-fill', type: 'fill', source: 'cr-risk', paint: { 'fill-color': scoreColor(dark), 'fill-opacity': levelOpacity, 'fill-outline-color': 'rgba(0,0,0,0)' } },
    {
      id: 'cr-buildings-3d', type: 'fill-extrusion', source: vector, 'source-layer': 'building', minzoom: BUILDING_MINZOOM,
      layout: { visibility: 'none' }, filter: ['!=', ['get', 'hide_3d'], true],
      paint: {
        'fill-extrusion-color': p.building3d,
        'fill-extrusion-height': BUILDING_HEIGHT,
        'fill-extrusion-base': BUILDING_BASE,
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
    // The trip assistant's "area" answer: a highlighted circle.
    { id: 'cr-area-fill', type: 'fill', source: 'cr-area', paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.22 } },
    { id: 'cr-area-line', type: 'line', source: 'cr-area', paint: { 'line-color': ['get', 'color'], 'line-width': 2.5, 'line-dasharray': [2, 1.2] } },
    { id: 'bc-alerts-fill', type: 'fill', source: 'bc-alerts', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'fill-color': sev, 'fill-opacity': 0.16 } },
    { id: 'bc-alerts-line', type: 'line', source: 'bc-alerts', filter: ['==', ['geometry-type'], 'Polygon'], paint: { 'line-color': sev, 'line-width': 2, 'line-dasharray': [2, 1.5] } },
    { id: 'bc-danger-fill', type: 'fill', source: 'bc-danger', paint: { 'fill-color': '#c8472f', 'fill-opacity': 0.2 } },
    { id: 'bc-danger-line', type: 'line', source: 'bc-danger', paint: { 'line-color': '#c8472f', 'line-width': 2.5, 'line-dasharray': [2, 1.2] } },
    { id: 'cr-routes-hit', type: 'line', source: 'cr-routes', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#000000', 'line-opacity': 0, 'line-width': 22 } },
    {
      id: 'cr-routes-glow', type: 'line', source: 'cr-routes', filter: ['==', ['get', 'sel'], 1], layout: { 'line-cap': 'round', 'line-join': 'round' },
      paint: { 'line-color': ['get', 'color'], 'line-width': ['+', ['get', 'w'], 16], 'line-blur': 12, 'line-opacity': 0.55 },
    },
    {
      id: 'cr-routes-casing', type: 'line', source: 'cr-routes', layout: { 'line-cap': 'round', 'line-join': 'round', 'line-sort-key': ['get', 'sort'] },
      paint: { 'line-color': p.routeCasing, 'line-width': ['+', ['get', 'w'], 5], 'line-opacity': 0.95 },
    },
    {
      id: 'cr-routes-line', type: 'line', source: 'cr-routes', layout: { 'line-cap': 'round', 'line-join': 'round', 'line-sort-key': ['get', 'sort'] },
      paint: { 'line-color': ['get', 'color'], 'line-width': ['get', 'w'], 'line-opacity': ['case', ['==', ['get', 'sel'], 1], 1, 0.9] },
    },
    {
      id: 'cr-routes-flow', type: 'line', source: 'cr-routes', filter: ['==', ['get', 'sel'], 1], layout: { 'line-cap': 'butt', 'line-join': 'round' },
      paint: { 'line-color': '#ffffff', 'line-width': 3, 'line-opacity': 0.9, 'line-dasharray': [0, 4, 3] },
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
      id: 'bc-places', type: 'circle', source: 'bc-places',
      paint: {
        'circle-color': match('kind', KIND_COLOR, OTHER_KIND_COLOR),
        'circle-radius': ['interpolate', ['linear'], ['zoom'], 11, 4.5, 16, 8],
        'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1.5,
      },
    },
    {
      id: 'bc-places-label', type: 'symbol', source: 'bc-places', minzoom: 14.5,
      layout: { 'text-field': ['get', 'name'], 'text-font': ['Noto Sans Regular'], 'text-size': 11, 'text-offset': [0, 1.1], 'text-anchor': 'top', 'text-optional': true },
      paint: { 'text-color': p.text, 'text-halo-color': p.halo, 'text-halo-width': 1.4 },
    },
  );
  return style;
}
