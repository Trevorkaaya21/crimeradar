// A faster first map: the basemap style from the last visit (so the map can start drawing without waiting for the style
// server) and the map area the person last looked at. Both live in this browser only.

import type { StyleSpecification } from 'maplibre-gl';
import { SEATTLE_BOX } from '../geo.ts';

const STYLE_KEY = 'crimeradar.map.style.v1';
const VIEW_KEY = 'crimeradar.map.view.v1';
/** A saved style older than this is still used, but only after a fresh copy fails. */
export const STYLE_FRESH_MS = 7 * 24 * 3600 * 1000;

type Store = Pick<Storage, 'getItem' | 'setItem'>;

function store(): Store | null {
  try { return typeof localStorage === 'undefined' ? null : localStorage; } catch { return null; }
}

export interface SavedStyle { style: StyleSpecification; savedAt: number }

export function savedStyle(s: Store | null = store()): SavedStyle | null {
  try {
    const raw = s?.getItem(STYLE_KEY);
    if (!raw) return null;
    const v = JSON.parse(raw) as SavedStyle;
    return v && v.style && v.style.version === 8 && Array.isArray(v.style.layers) && typeof v.savedAt === 'number' ? v : null;
  } catch { return null; }
}

export function saveStyle(style: StyleSpecification, s: Store | null = store(), now = Date.now()): void {
  try { s?.setItem(STYLE_KEY, JSON.stringify({ style, savedAt: now })); } catch { /* full or blocked: next visit fetches it */ }
}

export interface MapView { lng: number; lat: number; zoom: number }

/** The last map area, if it is a sensible Seattle view (a saved view of somewhere else, or a nonsense zoom, is ignored). */
export function savedView(s: Store | null = store()): MapView | null {
  try {
    const raw = s?.getItem(VIEW_KEY);
    if (!raw) return null;
    const v = JSON.parse(raw) as MapView;
    const ok = [v.lng, v.lat, v.zoom].every((n) => typeof n === 'number' && Number.isFinite(n))
      && v.lat >= SEATTLE_BOX.s && v.lat <= SEATTLE_BOX.n && v.lng >= SEATTLE_BOX.w && v.lng <= SEATTLE_BOX.e
      && v.zoom >= 10 && v.zoom <= 18.5;
    return ok ? { lng: v.lng, lat: v.lat, zoom: v.zoom } : null;
  } catch { return null; }
}

export function saveView(v: MapView, s: Store | null = store()): void {
  try {
    s?.setItem(VIEW_KEY, JSON.stringify({ lng: +v.lng.toFixed(5), lat: +v.lat.toFixed(5), zoom: +v.zoom.toFixed(2) }));
  } catch { /* ignore */ }
}
