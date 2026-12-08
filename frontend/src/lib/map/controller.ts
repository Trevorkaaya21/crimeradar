// The map engine: MapLibre GL with the CrimeRadar palettes, the block risk layer (flat or 3D columns), glowing
// routes with a moving dash and level stripes, parking markers, pulsing radar blips, 3D buildings and terrain,
// plus alert areas, hazard layers and safe places. Views drive it through methods; React state never mirrors the map.

import * as maplibregl from 'maplibre-gl';
import type { GeoJSONSource, Map as MlMap, Marker, StyleSpecification } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
// maplibre-gl 6 loads its worker relative to its own module URL, which breaks under a bundler.
// Let Vite bundle the worker (with its shared chunk) and hand maplibre the URL.
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import type { BBox } from '../../api';
import { isPhone, reducedMotion } from '../format';

/** A touch screen (phones and tablets, an iPad included): lighter map effects. */
const coarsePointer = () => window.matchMedia('(pointer: coarse)').matches;

/**
 * The part of the map that the floating pieces leave free on a computer, measured from the page (styles/simple.css places them):
 * the rail at the left edge and an open panel next to it, the From and To bar with its route card at the top, the map tools at the
 * right. A piece that is not on the screen counts as nothing.
 */
function desktopRoom() {
  const box = (selector: string) => {
    const r = document.querySelector(selector)?.getBoundingClientRect();
    return r && r.width > 0 && r.height > 0 ? r : null;
  };
  const panel = box('.panel') ?? box('.sv-sheet');
  const rail = box('.nav-dock');
  const top = box('.trip-col');
  const left = Math.max(panel?.right ?? 0, rail?.right ?? 0);
  return { top: Math.max(90, Math.round((top?.bottom ?? 0) + 32)), bottom: 70, left: Math.round(left + 48), right: 90 };
}

/** Map choices kept in this browser: crime hotspots on or off, and the day/night look. */
export type ThemeMode = 'auto' | 'day' | 'night';
const PREF = { crime: 'crimeradar.map.crime', theme: 'crimeradar.map.theme' } as const;
const readPref = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const writePref = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* private window */ } };
import { circleRing, type LatLng, type Pt } from '../geo';
import { saveView, savedView } from './bootCache';
import { labelPoints, pillOffsets } from './labels';
import {
  BUILDING_BASE, BUILDING_HEIGHT, BUILDING_MINZOOM, BUILDING_OPACITY, PALETTE, ROLE_COLOR, ROLE_ORDER,
  SAT_BUILDING_BASE, SAT_BUILDING_HEIGHT, SAT_BUILDING_MINZOOM, SAT_BUILDING_OPACITY, SAT_HD, SAT_HD_LAYER, SAT_LAYER, SAT_NIGHT_BRIGHTNESS, SAT_SOURCE,
  SATELLITE_AVAILABLE, TERRAIN_SOURCE, paintFor, prepareStyle, scoreColor, skyFor, type Role,
} from './style';

maplibregl.setWorkerUrl(workerUrl);

type FC = GeoJSON.FeatureCollection;
const EMPTY: FC = { type: 'FeatureCollection', features: [] };
const FLOW_DASHES = [
  [0, 4, 3], [0.5, 4, 2.5], [1, 4, 2], [1.5, 4, 1.5], [2, 4, 1], [2.5, 4, 0.5], [3, 4, 0],
  [0, 0.5, 3, 3.5], [0, 1, 3, 3], [0, 1.5, 3, 2.5], [0, 2, 3, 2], [0, 2.5, 3, 1.5], [0, 3, 3, 1], [0, 3.5, 3, 0.5],
];
const HOME: [number, number] = [-122.334, 47.6145];
const LONG_PRESS_MS = 550;

export interface CellInfo { title: string; lines: string[] }
export interface DrawRoute {
  coords: Pt[];
  role?: Role;
  duration: number;
  /** The pill text, for example "R1" (default: R plus the position). */
  label?: string;
  hotspots?: { lat: number; lng: number }[];
  /** The stretches of the route by level (only the selected route's are drawn). */
  segments?: { level: string; coordinates: [number, number][] }[];
}
export interface ParkingMarker extends LatLng { id: string; title: string }
/** A live alert on the map: a crime report from a user or a live 911 dispatch. */
export interface LiveMarker extends LatLng { id: string; kind: 'report' | 'crime' | 'fire' | 'traffic' | 'hazmat' | 'rescue' | 'other'; title: string; lines: string[]; fresh?: boolean }

export function markerEl(cls: string, title?: string): HTMLDivElement {
  const wrap = document.createElement('div');
  wrap.className = 'gl-marker';
  const inner = document.createElement('div');
  inner.className = cls;
  wrap.append(inner);
  if (title) wrap.title = title;
  return wrap;
}

/** Popup body from text nodes only (API strings are never parsed as HTML). */
export function tipNode(title: string, lines: (string | null | undefined)[]): HTMLElement {
  const root = document.createElement('div');
  const t = document.createElement('div');
  t.className = 'tip-title';
  t.textContent = title;
  root.append(t);
  for (const line of lines) {
    if (!line) continue;
    const d = document.createElement('div');
    d.className = 'tip-sub';
    d.textContent = line;
    root.append(d);
  }
  return root;
}

export function supportsWebGL(): boolean {
  try {
    const c = document.createElement('canvas');
    return Boolean(c.getContext('webgl2') || c.getContext('webgl'));
  } catch {
    return false;
  }
}

export class MapController {
  readonly map: MlMap;
  dark: boolean;
  is3D = false;
  /** Crime hotspots (block colors, 3D columns and radar blips) on the map. Off keeps the map clean; the data still loads. */
  crimeShown = readPref(PREF.crime) !== 'off';
  /** Day, night, or auto (the look follows the hour the app is showing). */
  themeMode: ThemeMode = (['day', 'night'].includes(readPref(PREF.theme) ?? '') ? readPref(PREF.theme) : 'auto') as ThemeMode;
  private autoDark = false;
  private terrainTimer = 0;
  loaded = false;
  private queue: (() => void)[] = [];
  private terrainFailed = false;
  /** Satellite pictures under the map (see setSatellite). */
  satellite = false;
  private satelliteFailed = false;
  private satErrors = 0;
  /** Called when the satellite pictures cannot load, so the app can say so and switch back. */
  onSatelliteFailed: (() => void) | null = null;
  /** Explore: hover / tap text for a risk block, from the block's properties (null = no tooltips). */
  riskInfo: ((props: Record<string, unknown>) => CellInfo | null) | null = null;
  /** When set, the next map click picks a point instead of anything else. */
  pickHandler: ((p: LatLng) => void) | null = null;
  /** Long-press (touch) or right-click: "I'm here". */
  onContext: ((p: LatLng) => void) | null = null;
  onMoveEnd: ((bbox: BBox, zoom: number) => void) | null = null;
  private onRouteSelect: ((i: number) => void) | null = null;
  private tipPopup: maplibregl.Popup;
  private stickyPopup: maplibregl.Popup | null = null;
  private pills: { marker: Marker; lngLat: [number, number]; selected: boolean }[] = [];
  private hotMarkers: Marker[] = [];
  private blipMarkers: Marker[] = [];
  private areaMarkers: Marker[] = [];
  private parkMarkers: Marker[] = [];
  private liveMarkers: Marker[] = [];
  private named: Record<string, Marker | null> = {};
  private riskMode: 'flat' | '3d' | 'none' = 'none';
  private riskFaint = false;
  private noAmbient = false;
  private screenRisk: FC | null = null;
  private ambientRisk: FC | null = null;
  private flow = 0;
  private panning = false;

  constructor(container: HTMLElement, styleJson: StyleSpecification, dark: boolean) {
    this.dark = dark;
    // Open where the person last looked (a trip's close-up camera opens a little wider).
    const last = savedView();
    this.map = new maplibregl.Map({
      container,
      style: prepareStyle(styleJson, dark),
      center: last ? [last.lng, last.lat] : HOME,
      zoom: last ? Math.min(last.zoom, 16) : 12.7,
      minZoom: 3,
      maxZoom: 18.5,
      maxPitch: 70,
      // Phones and tablets draw at 1.5x: far less work for the graphics chip, and hard to tell apart from 2x or 3x.
      pixelRatio: Math.min(window.devicePixelRatio || 1, coarsePointer() ? 1.5 : 2),
      attributionControl: false,
      fadeDuration: 180,
    });
    container.classList.toggle('is-dark', dark);
    document.body.classList.toggle('crime-off', !this.crimeShown);
    // Development only: the map in the console (window.__crMap) for debugging. Not in a production build.
    if (import.meta.env.DEV) (window as unknown as { __crMap?: maplibregl.Map }).__crMap = this.map;
    this.map.addControl(new maplibregl.AttributionControl({
      compact: true,
      customAttribution: 'Crime data: <a href="https://data.seattle.gov/d/tazs-3rd5" target="_blank" rel="noopener">Seattle Police</a> · Safe places &copy; OpenStreetMap contributors',
    }), 'bottom-right');
    // Zoom, 3D and "my location" are the map tools at the top right of the screen (components/MapTools.tsx).
    this.map.on('load', () => {
      this.applyCleanMap();
      this.loaded = true;
      // The credits start folded behind the (i) button on every screen size: the satellite pictures
      // make them long. They stay one tap away, as the providers allow.
      const attrib = this.map.getContainer().querySelector('.maplibregl-ctrl-attrib');
      attrib?.classList.remove('maplibregl-compact-show');
      attrib?.removeAttribute('open');
      const q = this.queue;
      this.queue = [];
      for (const fn of q) fn();
      this.reportView();
    });
    this.map.on('error', (e) => {
      const sourceId = (e as { sourceId?: string }).sourceId;
      if (sourceId === TERRAIN_SOURCE && !this.terrainFailed) {
        this.terrainFailed = true;
        this.map.setTerrain(null);
      }
      // One lost tile is normal; several in a row mean the picture service is down.
      if (sourceId === SAT_SOURCE && this.satellite && !this.satelliteFailed && ++this.satErrors >= 6) {
        this.satelliteFailed = true;
        this.setSatellite(false);
        this.onSatelliteFailed?.();
      }
    });
    this.tipPopup = new maplibregl.Popup({ closeButton: false, closeOnClick: false, className: 'gl-tip', offset: 14, maxWidth: '280px' });
    this.bindEvents();
  }

  whenReady(fn: () => void) {
    if (this.loaded) fn();
    else this.queue.push(fn);
  }

  private setData(id: string, data: FC | GeoJSON.Feature[]) {
    this.whenReady(() => {
      const src = this.map.getSource(id) as GeoJSONSource | undefined;
      src?.setData(Array.isArray(data) ? { type: 'FeatureCollection', features: data } : data);
    });
  }

  private show(id: string, on: boolean) {
    this.whenReady(() => { if (this.map.getLayer(id)) this.map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none'); });
  }

  private reportView() {
    const b = this.map.getBounds();
    this.onMoveEnd?.([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()], this.map.getZoom());
  }

  bbox(): BBox {
    const b = this.map.getBounds();
    return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()];
  }

  /** The properties of the risk block under a point of the screen (null when there is none). */
  private riskAt(point: maplibregl.PointLike): Record<string, unknown> | null {
    if (!this.riskInfo || this.riskMode === 'none') return null;
    const layer = this.riskMode === '3d' ? 'cr-risk-3d' : 'cr-risk-fill';
    if (!this.map.getLayer(layer)) return null;
    return this.map.queryRenderedFeatures(point, { layers: [layer] })[0]?.properties ?? null;
  }

  private bindEvents() {
    let pending: maplibregl.MapMouseEvent | null = null;
    let frame = 0;
    this.map.on('mousemove', (e) => {
      if (!this.riskInfo || isPhone()) return;
      pending = e;
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        if (pending) this.showTip(pending.lngLat, this.riskAt(pending.point), false);
      });
    });
    this.map.getCanvas().addEventListener('mouseleave', () => this.closeTip());
    this.map.on('click', (e) => {
      if (this.pickHandler) {
        const pick = this.pickHandler;
        this.pickHandler = null;
        this.map.getCanvas().style.cursor = '';
        pick({ lat: e.lngLat.lat, lng: e.lngLat.lng });
        return;
      }
      const layers = ['cr-routes-hit', 'bc-places', 'bc-alerts-fill', 'bc-hazard-zones-fill', 'bc-hazard-grid'].filter((l) => this.map.getLayer(l));
      const hits = this.map.queryRenderedFeatures(e.point, { layers });
      const route = hits.find((f) => f.layer.id === 'cr-routes-hit');
      if (route && this.onRouteSelect) { this.onRouteSelect(Number(route.properties.idx)); return; }
      const place = hits.find((f) => f.layer.id === 'bc-places');
      if (place) {
        const p = place.properties as Record<string, string | null>;
        this.popupAt(e.lngLat.lat, e.lngLat.lng, tipNode(p.name || p.kindLabel || 'Safe place', [p.kindLabel, p.address, p.phone, p.openingHours && `Hours: ${p.openingHours}`]));
        return;
      }
      const alert = hits.find((f) => f.layer.id === 'bc-alerts-fill');
      if (alert) {
        const p = alert.properties as Record<string, string | null>;
        this.popupAt(e.lngLat.lat, e.lngLat.lng, tipNode(p.event ?? 'Alert', [p.headline, p.severity && `Severity: ${p.severity}`]));
        return;
      }
      const zone = hits.find((f) => f.layer.id === 'bc-hazard-zones-fill');
      if (zone) {
        const p = zone.properties as Record<string, string | null>;
        this.popupAt(e.lngLat.lat, e.lngLat.lng, tipNode(p.name || 'Hazard zone', [p.kind?.replace(/_/g, ' '), p.level && `Level: ${p.level}`]));
        return;
      }
      const cell = hits.find((f) => f.layer.id === 'bc-hazard-grid');
      if (cell && !this.riskInfo) {
        const p = cell.properties as Record<string, number | string>;
        this.popupAt(e.lngLat.lat, e.lngLat.lng, tipNode(`Exposure ${p.score} of 100`, [`${p.level} compared with the rest of the map`, 'Relative, not a probability']));
        return;
      }
      if (this.riskInfo) this.showTip(e.lngLat, this.riskAt(e.point), true);
    });
    for (const id of ['cr-routes-hit', 'bc-places']) {
      this.map.on('mouseenter', id, () => { if (!this.pickHandler) this.map.getCanvas().style.cursor = 'pointer'; });
      this.map.on('mouseleave', id, () => { if (!this.pickHandler) this.map.getCanvas().style.cursor = ''; });
    }
    this.map.on('moveend', () => {
      this.reportView();
      const c = this.map.getCenter();
      saveView({ lng: c.lng, lat: c.lat, zoom: this.map.getZoom() });
    });
    for (const ev of ['zoomend', 'rotateend', 'pitchend'] as const) this.map.on(ev, () => this.layoutPills());

    const context = (lngLat: maplibregl.LngLat) => this.onContext?.({ lat: lngLat.lat, lng: lngLat.lng });
    this.map.on('contextmenu', (e) => { e.preventDefault(); context(e.lngLat); });
    let pressTimer = 0;
    let pressStart: maplibregl.Point | null = null;
    const cancel = () => { window.clearTimeout(pressTimer); pressStart = null; };
    this.map.on('touchstart', (e) => {
      cancel();
      if (e.originalEvent.touches.length !== 1) return;
      pressStart = e.point;
      const lngLat = e.lngLat;
      pressTimer = window.setTimeout(() => { pressStart = null; context(lngLat); }, LONG_PRESS_MS);
    });
    this.map.on('touchmove', (e) => { if (pressStart && pressStart.dist(e.point) > 10) cancel(); });
    this.map.on('touchend', cancel);
    this.map.on('touchcancel', cancel);
  }

  /** Pick mode: crosshair cursor until the next click. */
  pick(handler: ((p: LatLng) => void) | null) {
    this.pickHandler = handler;
    this.map.getCanvas().style.cursor = handler ? 'crosshair' : '';
  }

  private showTip(lngLat: maplibregl.LngLat, props: Record<string, unknown> | null, sticky: boolean) {
    const info = props ? this.riskInfo?.(props) : null;
    if (!info) { this.closeTip(); return; }
    const body = tipNode(info.title, info.lines);
    if (sticky) {
      this.closeTip();
      this.popupAt(lngLat.lat, lngLat.lng, body);
    } else {
      this.tipPopup.setLngLat(lngLat).setDOMContent(body);
      if (!this.tipPopup.isOpen()) this.tipPopup.addTo(this.map);
    }
  }

  closeTip() {
    this.tipPopup.remove();
  }

  popupAt(lat: number, lng: number, node: HTMLElement) {
    this.stickyPopup?.remove();
    this.stickyPopup = new maplibregl.Popup({ maxWidth: '280px', className: 'gl-popup', offset: 10 }).setLngLat([lng, lat]).setDOMContent(node).addTo(this.map);
  }

  closePopup() {
    this.stickyPopup?.remove();
    this.stickyPopup = null;
  }

  // ---------- look ----------

  /** Night palette for evening and night; colors fade over 0.9 s. Only the map changes: the panel and the controls stay white. */
  /** The look for the hour the app is showing; a Day or Night choice in the layers menu wins over it. */
  setDark(autoDark: boolean) {
    this.autoDark = autoDark;
    const dark = this.themeMode === 'auto' ? autoDark : this.themeMode === 'night';
    if (dark === this.dark) return;
    this.dark = dark;
    this.map.getContainer().classList.toggle('is-dark', dark);
    this.whenReady(() => this.applyTheme());
  }

  setThemeMode(mode: ThemeMode) {
    this.themeMode = mode;
    writePref(PREF.theme, mode);
    this.setDark(this.autoDark);
  }

  /** Show or hide the crime hotspots (the data stays loaded, so turning them back on is instant). */
  setCrimeShown(on: boolean) {
    this.crimeShown = on;
    writePref(PREF.crime, on ? 'on' : 'off');
    document.body.classList.toggle('crime-off', !on); // the crime legend and blips hide with the blocks
    this.drawRisk();
    for (const m of this.blipMarkers) m.getElement().style.display = on ? '' : 'none';
    this.whenReady(() => this.applyCleanMap());
  }

  /** With hotspots off the map is clean: the tinted alert areas and hazard zones hide too. The danger zone of survival
   *  mode (bc-danger) always shows, because then it is about the person's safety. */
  private applyCleanMap() {
    for (const id of ['bc-alerts-fill', 'bc-alerts-line', 'bc-hazard-grid', 'bc-hazard-zones-fill', 'bc-hazard-zones-line']) {
      if (this.map.getLayer(id)) this.show(id, this.crimeShown);
    }
  }

  /** Satellite view: real aerial pictures under the roads, labels, data layers and 3D buildings. */
  setSatellite(on: boolean) {
    if (on && (this.satelliteFailed || !SATELLITE_AVAILABLE)) return;
    this.satellite = on;
    this.satErrors = 0;
    this.whenReady(() => {
      if (SATELLITE_AVAILABLE) this.show(SAT_LAYER, on);
      if (SAT_HD) this.show(SAT_HD_LAYER, on);
      this.applyTheme();
      this.applyBuildings();
    });
  }

  /** Paint every basemap layer for the current look: day, night, or satellite (dimmed at night). */
  private applyTheme() {
    const dark = this.dark;
    const p = this.satellite ? PALETTE.sat : dark ? PALETTE.night : PALETTE.day;
    for (const layer of this.map.getStyle().layers) {
      const paint = paintFor(layer, p);
      if (!paint) continue;
      for (const [prop, value] of Object.entries(paint)) {
        try { this.map.setPaintProperty(layer.id, prop as never, value as never); } catch { /* property not on this layer */ }
      }
    }
    // 3D buildings: on satellite pictures they show from farther away and grow sooner, and the risk blocks are lighter.
    const sat = this.satellite;
    this.map.setLayerZoomRange('cr-buildings-3d', sat ? SAT_BUILDING_MINZOOM : BUILDING_MINZOOM, 24);
    this.map.setPaintProperty('cr-buildings-3d', 'fill-extrusion-color', p.building3d);
    this.map.setPaintProperty('cr-buildings-3d', 'fill-extrusion-height', sat ? SAT_BUILDING_HEIGHT : BUILDING_HEIGHT);
    this.map.setPaintProperty('cr-buildings-3d', 'fill-extrusion-base', sat ? SAT_BUILDING_BASE : BUILDING_BASE);
    this.map.setPaintProperty('cr-buildings-3d', 'fill-extrusion-opacity', sat ? SAT_BUILDING_OPACITY : BUILDING_OPACITY);
    this.applyRiskOpacity();
    // Sunlight from the south-west on the pictures: the sides of the buildings are shaded, so the shapes read well.
    try {
      this.map.setLight((sat
        ? { anchor: 'map', position: [1.3, 215, 42], intensity: 0.62, color: '#fff6e5' }
        : { anchor: 'viewport', position: [1.15, 210, 30], intensity: 0.5, color: '#ffffff' }) as never);
    } catch { /* an older map library has no light */ }
    this.map.setPaintProperty('cr-routes-casing', 'line-color', p.routeCasing);
    this.map.setPaintProperty('cr-risk-fill', 'fill-color', scoreColor(dark));
    this.map.setPaintProperty('cr-risk-3d', 'fill-extrusion-color', scoreColor(dark));
    this.map.setPaintProperty('bc-places-label', 'text-color', p.text);
    this.map.setPaintProperty('bc-places-label', 'text-halo-color', p.halo);
    this.map.setPaintProperty('hillshade', 'hillshade-shadow-color', p.shadow);
    this.map.setPaintProperty('hillshade', 'hillshade-highlight-color', p.highlight);
    // The pictures already show the hills, so the hillshade steps aside.
    this.map.setPaintProperty('hillshade', 'hillshade-exaggeration', this.satellite ? 0 : 0.2);
    if (SATELLITE_AVAILABLE) this.map.setPaintProperty(SAT_LAYER, 'raster-brightness-max', dark ? SAT_NIGHT_BRIGHTNESS : 1);
    if (SAT_HD) this.map.setPaintProperty(SAT_HD_LAYER, 'raster-brightness-max', dark ? SAT_NIGHT_BRIGHTNESS : 1);
    this.map.setSky(skyFor(dark ? PALETTE.night : PALETTE.day, dark));
    this.redrawTerrain();
  }

  /** With 3D terrain on, MapLibre draws the map from a cached picture and does not redraw it when only the colors
   *  change, so the old look stayed until the map moved (Night looked light, Day looked dark). Setting the terrain
   *  again after the 0.9 s color fade makes it draw the new look. */
  private redrawTerrain() {
    window.clearTimeout(this.terrainTimer);
    this.terrainTimer = window.setTimeout(() => {
      const terrain = this.map.getTerrain();
      if (terrain) this.map.setTerrain(terrain);
    }, 1000);
  }

  /** 3D: tilt the camera, show 3D buildings and terrain. */
  set3D(on: boolean, animate = true) {
    this.is3D = on;
    this.whenReady(() => {
      this.applyBuildings();
      // Terrain (hills in 3D) only on a computer: on phones it costs every frame and Seattle's hills read fine flat.
      this.map.setTerrain(on && !this.terrainFailed && !isPhone() && !coarsePointer() ? { source: TERRAIN_SOURCE, exaggeration: 1.3 } : null);
      if (animate) this.map.easeTo({ pitch: on ? 58 : 0, bearing: on ? -20 : 0, duration: reducedMotion() ? 0 : 1600 });
    });
  }

  /** Tilt the camera (for the 3D risk columns) unless it is already tilted. */
  tilt(pitch = 60) {
    this.whenReady(() => {
      if (this.map.getPitch() < 35) this.map.easeTo({ pitch, bearing: this.map.getBearing() || -20, zoom: Math.min(this.map.getZoom(), 13.6), duration: reducedMotion() ? 0 : 1400 });
    });
  }

  private buildingsHidden = { columns: false, route: false };

  /**
   * 3D buildings hide route lines and risk columns behind them (even see-through ones), so they step aside while
   * either is on the map; the terrain and the tilt stay.
   */
  dimBuildings(dim: boolean) {
    this.buildingsHidden.route = dim;
    this.applyBuildings();
  }

  private applyBuildings() {
    const { columns, route } = this.buildingsHidden;
    // Satellite view is the real picture only: the drawn 3D buildings would cover the buildings in the photo.
    this.show('cr-buildings-3d', this.is3D && !this.satellite && !columns && !route);
  }

  /** Pulsing radar blips on the riskiest blocks (Explore). */
  setBlips(points: LatLng[]) {
    for (const m of this.blipMarkers) m.remove();
    this.blipMarkers = points.map((p) => {
      const el = markerEl('blip', 'High-risk block');
      if (!this.crimeShown) el.style.display = 'none';
      return new maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat([p.lng, p.lat]).addTo(this.map);
    });
  }

  // ---------- block risk ----------

  /** Block risk polygons from GET /api/risk/heatmap (null clears). */
  setRisk(fc: FC | null) { this.screenRisk = fc; this.drawRisk(); }

  /** The blocks of the current hour, shown on every screen that does not show blocks of its own, so the Crime hotspots
   *  switch always means the crime blocks together with the alert and hazard tints (null clears). */
  setAmbientRisk(fc: FC | null) { this.ambientRisk = fc; this.drawRisk(); }

  /** 'flat' = colored blocks, '3d' = columns whose height follows the score, 'none' = the screen shows no blocks of its
   *  own (the current hour's blocks show instead, unless `noAmbient`: survival mode keeps the map on the danger). */
  setRiskMode(mode: 'flat' | '3d' | 'none', opts: { faint?: boolean; noAmbient?: boolean } = {}) {
    this.riskMode = mode;
    this.riskFaint = opts.faint === true;
    this.noAmbient = opts.noAmbient === true;
    this.drawRisk();
  }

  /** What the block layers show: the screen's own blocks, or else the current hour's. */
  private drawRisk() {
    const own = this.riskMode !== 'none' && this.screenRisk !== null;
    const ambient = !own && !this.noAmbient && this.ambientRisk !== null;
    const mode = own ? this.riskMode : ambient ? 'flat' : this.riskMode;
    this.setData('cr-risk', (own ? this.screenRisk : ambient ? this.ambientRisk : null) ?? EMPTY);
    this.show('cr-risk-fill', mode === 'flat' && this.crimeShown);
    this.show('cr-risk-3d', mode === '3d' && this.crimeShown);
    this.buildingsHidden.columns = mode === '3d' && this.crimeShown;
    this.applyBuildings();
    this.whenReady(() => this.applyRiskOpacity());
  }

  /** The blocks are lighter when they are faint (behind routes) and on satellite pictures, so what is under them stays visible. */
  private applyRiskOpacity() {
    const k = this.satellite ? 0.7 : 1;
    const level = (high: number, elevated: number, low: number) => ['match', ['get', 'level'], 'high', high * k, 'elevated', elevated * k, low * k];
    this.map.setPaintProperty('cr-risk-fill', 'fill-opacity', (this.riskFaint ? level(0.3, 0.2, 0.08) : level(0.62, 0.46, 0.22)) as never);
  }

  /** Highlight a circle (the trip assistant's "area" answer); null clears. */
  setArea(center: LatLng | null, radiusM = 150, color = '#c8472f') {
    this.setData('cr-area', center ? [{
      type: 'Feature', properties: { color }, geometry: { type: 'Polygon', coordinates: [circleRing(center, radiusM)] },
    }] : []);
  }

  // ---------- safety overlays ----------

  setAlertAreas(fc: FC | null) { this.setData('bc-alerts', fc ?? EMPTY); }
  setSafePlaces(fc: FC | null) { this.setData('bc-places', fc ?? EMPTY); }
  setHazardGrid(fc: FC | null) { this.setData('bc-hazard-grid', fc ?? EMPTY); }
  setHazardZones(fc: FC | null) { this.setData('bc-hazard-zones', fc ?? EMPTY); }
  setDangerArea(fc: FC | null) { this.setData('bc-danger', fc ?? EMPTY); }

  /** "Where to go" safe areas as flag markers. */
  setSafeAreas(areas: (LatLng & { title: string })[], onPick?: (i: number) => void) {
    for (const m of this.areaMarkers) m.remove();
    this.areaMarkers = areas.map((a, i) => {
      const el = markerEl('area-pin', a.title);
      if (onPick) el.addEventListener('click', (ev) => { ev.stopPropagation(); onPick(i); });
      return new maplibregl.Marker({ element: el, anchor: 'bottom' }).setLngLat([a.lng, a.lat]).addTo(this.map);
    });
  }

  /** Parking spots P1 to P3 as labelled pins; the selected one is raised. */
  setParking(spots: ParkingMarker[], selected = -1, onPick?: (i: number) => void) {
    for (const m of this.parkMarkers) m.remove();
    this.parkMarkers = spots.map((s, i) => {
      const el = document.createElement('div');
      el.className = 'gl-marker';
      el.title = s.title;
      const pin = document.createElement('div');
      pin.className = `park-pin${i === selected ? ' is-selected' : ''}`;
      pin.textContent = s.id;
      el.append(pin);
      if (i === selected) el.style.zIndex = '3';
      if (onPick) el.addEventListener('click', (ev) => { ev.stopPropagation(); onPick(i); });
      return new maplibregl.Marker({ element: el, anchor: 'bottom' }).setLngLat([s.lng, s.lat]).addTo(this.map);
    });
  }

  /** Live alerts: user crime reports and 911 dispatches. A tap opens what happened and when. */
  setLive(items: LiveMarker[]) {
    for (const m of this.liveMarkers) m.remove();
    this.liveMarkers = items.map((it) => {
      const el = markerEl(`live-pin kind-${it.kind}${it.fresh ? ' is-fresh' : ''}`, it.title);
      el.setAttribute('role', 'button');
      el.setAttribute('aria-label', `${it.title}. ${it.lines.join('. ')}`);
      el.addEventListener('click', (ev) => { ev.stopPropagation(); this.popupAt(it.lat, it.lng, tipNode(it.title, it.lines)); });
      return new maplibregl.Marker({ element: el }).setLngLat([it.lng, it.lat]).addTo(this.map);
    });
  }

  /** Open a live alert's details at its place (from a list outside the map). */
  showLive(item: LiveMarker) {
    this.flyTo(item.lat, item.lng, 16);
    this.popupAt(item.lat, item.lng, tipNode(item.title, item.lines));
  }

  // ---------- routes ----------

  clearRoutes() {
    this.onRouteSelect = null;
    this.setData('cr-routes', EMPTY);
    this.setData('cr-segments', EMPTY);
    for (const p of this.pills) p.marker.remove();
    for (const m of this.hotMarkers) m.remove();
    this.pills = [];
    this.hotMarkers = [];
    this.stopFlow();
    this.dimBuildings(false);
  }

  /**
   * All options at once: green = recommended, orange = moderate, red = most dangerous; the selected one glows.
   * `guide` draws one bold route (survival guidance) without pills.
   */
  drawRoutes(routes: DrawRoute[], selected: number, onSelect: ((i: number) => void) | null, opts: { guide?: boolean; color?: string } = {}) {
    this.clearRoutes();
    this.onRouteSelect = onSelect;
    const feats: GeoJSON.Feature[] = routes.map((r, i) => ({
      type: 'Feature',
      geometry: { type: 'LineString', coordinates: r.coords.map(([lat, lng]) => [lng, lat]) },
      properties: {
        idx: i, color: opts.color ?? ROLE_COLOR[r.role ?? 'best'],
        sel: i === selected ? 1 : 0, sort: i === selected ? 10 : ROLE_ORDER[r.role ?? 'best'],
        w: opts.guide ? 11 : i === selected ? 8 : 6,
      },
    }));
    this.setData('cr-routes', feats);
    const chosen = routes[selected];
    this.setData('cr-segments', (chosen?.segments ?? []).map((seg) => ({
      type: 'Feature', properties: { level: seg.level }, geometry: { type: 'LineString', coordinates: seg.coordinates },
    })));
    this.dimBuildings(true);
    if (!opts.guide) {
      this.pills = labelPoints(routes).map((p, i) => {
        const r = routes[i];
        const el = document.createElement('div');
        el.className = 'gl-marker gl-pill';
        const pill = document.createElement('div');
        pill.className = `route-pill route-pill-${r.role ?? 'best'}${i === selected ? ' is-selected' : ''}`;
        pill.append(r.label ?? `R${i + 1}`);
        const mins = document.createElement('span');
        mins.textContent = `${Math.max(1, Math.round(r.duration / 60))} min`;
        pill.append(mins);
        el.append(pill);
        el.addEventListener('click', (ev) => { ev.stopPropagation(); onSelect?.(i); });
        if (i === selected) el.style.zIndex = '3';
        const lngLat: [number, number] = [p[1], p[0]];
        return { marker: new maplibregl.Marker({ element: el, anchor: 'center' }).setLngLat(lngLat).addTo(this.map), lngLat, selected: i === selected };
      });
      this.layoutPills();
      const sel = routes[selected];
      this.hotMarkers = (sel?.hotspots ?? []).slice(0, 12).map((s) => new maplibregl.Marker({ element: markerEl('hot-dot', 'High-risk block'), anchor: 'center' })
        .setLngLat([s.lng, s.lat]).addTo(this.map));
    }
    if (routes[selected]) this.startFlow();
  }

  private layoutPills() {
    if (!this.pills.length) return;
    const offsets = pillOffsets(this.pills.map((p) => {
      const pt = this.map.project(p.lngLat);
      return { x: pt.x, y: pt.y, selected: p.selected };
    }));
    this.pills.forEach((p, i) => p.marker.setOffset([0, offsets[i]]));
  }

  /** A white dash runs along the selected route, in the direction of travel. */
  private startFlow() {
    this.stopFlow();
    // Phones: no moving dashes. Changing the dash pattern ~18 times a second redraws the whole map (3D buildings
    // included) without pause, and scrolling the panel over it stutters. The route stays drawn, still.
    if (reducedMotion() || isPhone() || coarsePointer()) return;
    let step = -1;
    const tick = (now: number) => {
      const next = Math.floor(now / 55) % FLOW_DASHES.length;
      if (next !== step && this.loaded) {
        step = next;
        this.map.setPaintProperty('cr-routes-flow', 'line-dasharray', FLOW_DASHES[step]);
      }
      this.flow = requestAnimationFrame(tick);
    };
    this.flow = requestAnimationFrame(tick);
  }

  private stopFlow() {
    cancelAnimationFrame(this.flow);
    this.flow = 0;
  }

  // ---------- markers ----------

  /** One named DOM marker (start, destination, me, traveler ...); null removes it. */
  private marker(name: string, pos: LatLng | null, cls: string, opts: { anchor?: maplibregl.PositionAnchor; z?: number; title?: string } = {}) {
    const old = this.named[name];
    if (!pos) { old?.remove(); this.named[name] = null; return null; }
    if (old && old.getElement().firstElementChild?.className === cls) {
      old.setLngLat([pos.lng, pos.lat]);
      return old;
    }
    old?.remove();
    const el = markerEl(cls, opts.title);
    if (opts.z) el.style.zIndex = String(opts.z);
    const m = new maplibregl.Marker({ element: el, anchor: opts.anchor ?? 'center', rotationAlignment: 'map' }).setLngLat([pos.lng, pos.lat]).addTo(this.map);
    this.named[name] = m;
    return m;
  }

  setEndpoints(from: LatLng | null, to: LatLng | null, toIsSafe = false) {
    this.marker('from', from, 'start-dot', { title: 'Start' });
    this.marker('to', to, toIsSafe ? 'safe-pin' : 'dest-pin', { anchor: 'bottom', title: toIsSafe ? 'Safe place' : 'Destination' });
  }

  setMe(pos: LatLng | null) { this.marker('me', pos, 'me-dot', { title: 'Your location' }); }

  /** The moving traveler; `heading` (degrees) turns its arrow along the route. */
  setTraveler(pos: Pt | null, heading?: number) {
    const m = this.marker('sim', pos ? { lat: pos[0], lng: pos[1] } : null, 'sim-dot', { z: 4 });
    if (m && heading != null) m.setRotation(heading);
  }

  // ---------- camera ----------

  /** Room left by the floating pieces (desktop: measured) or the bottom sheet (phone, with the 64 px navigation bar under it). */
  padding(sheetFraction = 0.48) {
    if (!isPhone()) return desktopRoom();
    // Home on a phone has no sheet: the From and To bar at the top and the route card at the bottom (styles/simple.css).
    const bar = document.querySelector('.route-search')?.getBoundingClientRect();
    const card = document.querySelector('.route-result')?.getBoundingClientRect();
    if (bar && bar.height > 0) {
      return { top: Math.round(bar.bottom + 24), bottom: Math.round(card && card.height > 0 ? window.innerHeight - card.top + 24 : 90), left: 28, right: 28 };
    }
    return { top: 110, bottom: Math.round(window.innerHeight * sheetFraction) + 64, left: 28, right: 28 };
  }

  fit(points: Pt[], maxZoom = 16, sheetFraction?: number) {
    if (!points.length) return;
    let s = 90; let w = 180; let n = -90; let e = -180;
    for (const [lat, lng] of points) {
      s = Math.min(s, lat); n = Math.max(n, lat); w = Math.min(w, lng); e = Math.max(e, lng);
    }
    this.whenReady(() => this.map.fitBounds([[w, s], [e, n]], {
      padding: this.padding(sheetFraction), maxZoom, duration: reducedMotion() ? 0 : 1100, bearing: this.map.getBearing(),
      pitch: this.is3D ? 40 : 0,
    }));
  }

  private offset(sheetFraction = 0.48): [number, number] {
    if (isPhone()) return [0, -Math.round(window.innerHeight * (sheetFraction / 2 - 0.02) + 32)];
    const room = desktopRoom();
    return [Math.round((room.left - room.right) / 2), Math.round((room.top - room.bottom) / 2)];
  }

  flyTo(lat: number, lng: number, zoom = 15, sheetFraction?: number) {
    this.whenReady(() => this.map.flyTo({ center: [lng, lat], zoom, offset: this.offset(sheetFraction), duration: reducedMotion() ? 0 : 1400, essential: true }));
  }

  /** Keep a moving point centred in the visible part of the map (survival guidance). */
  follow(pos: Pt, zoom?: number, sheetFraction?: number) {
    if (this.map.isMoving() && this.panning) return;
    this.panning = true;
    this.map.once('moveend', () => { this.panning = false; });
    this.map.easeTo({ center: [pos[1], pos[0]], zoom: zoom ?? Math.max(this.map.getZoom(), 16), offset: this.offset(sheetFraction), duration: reducedMotion() ? 0 : 700 });
  }

  // ---------- turn-by-turn navigation camera ----------
  //
  // Like Apple Maps while you navigate: the camera sits close behind the traveler, tilted, turned so the way ahead is up,
  // with the traveler low on the screen (the next streets in view above). Dragging, rotating or zooming the map stops
  // following; recenter() starts it again.
  private navOn = false;
  private navFollowing = true;
  private navBearing = 0;
  private navZoom = 17.8;
  private onNavFollow: ((following: boolean) => void) | null = null;
  private navStop: (() => void) | null = null;

  startNav(onFollowChange: (following: boolean) => void, zoom = 17.8) {
    this.stopNav(false);
    this.navOn = true; this.navFollowing = true; this.navZoom = zoom; this.onNavFollow = onFollowChange;
    this.navBearing = this.map.getBearing();
    const leave = (e: { originalEvent?: unknown }) => {
      if (!e.originalEvent || !this.navFollowing) return; // only the person's own gestures
      this.navFollowing = false;
      this.onNavFollow?.(false);
    };
    const events = ['dragstart', 'rotatestart', 'pitchstart', 'zoomstart'] as const;
    events.forEach((ev) => this.map.on(ev, leave));
    this.navStop = () => events.forEach((ev) => this.map.off(ev, leave));
  }

  stopNav(level = true) {
    this.navStop?.(); this.navStop = null;
    const was = this.navOn;
    this.navOn = false; this.onNavFollow = null;
    // Leaving navigation: back to a normal view (level, north up, zoomed out to see the area).
    if (was && level) this.map.easeTo({ pitch: this.is3D ? 40 : 0, bearing: 0, zoom: Math.min(this.map.getZoom(), 15), padding: { top: 0, bottom: 0, left: 0, right: 0 }, duration: reducedMotion() ? 0 : 900 });
  }

  /** Follow the traveler again after the person moved the map. */
  recenter() {
    if (!this.navOn) return;
    this.navFollowing = true;
    this.onNavFollow?.(true);
  }

  private navPadding() {
    const H = window.innerHeight;
    // Phones: room for the turn banner on top and the trip card at the bottom; the traveler sits about 70% down.
    return isPhone()
      ? { top: Math.round(H * 0.42), bottom: 150, left: 20, right: 20 }
      : { top: Math.round(H * 0.4), bottom: 80, left: desktopRoom().left, right: 80 };
  }

  /**
   * Move the navigation camera to the traveler, facing `heading`. `smooth` (live GPS): a short ease between fixes.
   * Otherwise (a simulated trip, every frame): a direct move, with the turn of the camera eased so it never spins.
   */
  navCamera(pos: Pt, heading: number, smooth: boolean) {
    if (!this.navOn || !this.navFollowing || !this.loaded) return;
    let diff = ((heading - this.navBearing + 540) % 360) - 180; // the short way round
    if (!smooth) diff *= 0.08;
    this.navBearing = (this.navBearing + diff + 360) % 360;
    const cam = { center: [pos[1], pos[0]] as [number, number], bearing: this.navBearing, pitch: 58, zoom: this.navZoom, padding: this.navPadding() };
    if (smooth && !reducedMotion()) this.map.easeTo({ ...cam, duration: 900, easing: (t) => t });
    else this.map.jumpTo(cam);
  }

  /** Keep a moving point (the traveler) in the visible part of the map. One pan at a time. */
  panIfNeeded(p: Pt) {
    if (this.panning) return;
    const canvas = this.map.getCanvas();
    const W = canvas.clientWidth;
    const H = canvas.clientHeight;
    const box = isPhone() ? { x0: 30, y0: 150, x1: W - 30, y1: H * 0.5 } : { x0: desktopRoom().left, y0: 150, x1: W - 70, y1: H - 90 };
    const pt = this.map.project([p[1], p[0]]);
    if (pt.x >= box.x0 && pt.x <= box.x1 && pt.y >= box.y0 && pt.y <= box.y1) return;
    const dx = pt.x - (box.x0 + box.x1) / 2;
    const dy = pt.y - (box.y0 + box.y1) / 2;
    this.panning = true;
    const done = () => { this.panning = false; };
    this.map.once('moveend', done);
    window.setTimeout(done, 1200);
    this.map.panBy([dx, dy], { duration: reducedMotion() ? 0 : 550 });
  }

  /** Opening camera: a gentle fly-in over downtown in 3D. On satellite pictures it starts closer and steeper, so the buildings show at once. */
  intro(threeD: boolean) {
    this.set3D(threeD, false);
    this.whenReady(() => {
      const phone = isPhone();
      const sat = this.satellite;
      this.map.flyTo({
        center: [-122.3372, 47.6078], zoom: sat ? (phone ? 14.3 : 14.2) : (phone ? 13.6 : 13.4), pitch: threeD ? (sat ? 58 : 52) : 0, bearing: threeD ? -20 : 0,
        offset: this.offset(), duration: reducedMotion() ? 0 : 2800, curve: 1.3,
      });
    });
  }

  remove() {
    this.stopFlow();
    this.map.remove();
  }
}
