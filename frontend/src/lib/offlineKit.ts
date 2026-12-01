// The offline survival kit: the nearest safe places for every kind of emergency around one spot, saved in this browser,
// so they can be found with no signal. What to do in each emergency is part of the app itself (lib/guidance.ts), and the
// installed app keeps its own files (public/sw.js), so the whole kit opens offline. Pure functions apart from storage,
// so they can be tested (tests/offlineKit.test.ts).

import { bearing, compassWord, haversine, type LatLng } from './geo.ts';

const KEY = 'crimeradar.offline-kit.v1';
/** Places kept per emergency. */
export const PER_HAZARD = 3;

export interface KitPlace {
  id: string; name: string; kind: string; kindLabel: string; lat: number; lng: number;
  address: string | null; phone: string | null; openingHours: string | null;
}

export interface Kit {
  savedAt: number;
  /** Where the kit was made. */
  at: LatLng;
  /** Hazard key -> ids of its places, nearest first. */
  byHazard: Record<string, string[]>;
  places: Record<string, KitPlace>;
}

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
function store(): Store | null {
  try { return typeof localStorage === 'undefined' ? null : localStorage; } catch { return null; }
}

type Found = { id: string | number; name: string; kind: string; kindLabel: string; lat: number; lng: number;
  address: string | null; phone: string | null; openingHours: string | null };

/** Ask for the nearest places of each hazard and put them in one kit. A hazard whose request fails is left out; if all
 *  of them fail the kit cannot be made. */
export async function buildKit(at: LatLng, hazards: readonly string[],
  nearest: (hazard: string) => Promise<Found[]>, now = Date.now()): Promise<Kit> {
  const kit: Kit = { savedAt: now, at: { lat: at.lat, lng: at.lng }, byHazard: {}, places: {} };
  const results = await Promise.allSettled(hazards.map((h) => nearest(h)));
  results.forEach((r, i) => {
    if (r.status !== 'fulfilled') return;
    const ids: string[] = [];
    for (const p of r.value.slice(0, PER_HAZARD)) {
      const id = String(p.id);
      ids.push(id);
      kit.places[id] = { id, name: p.name, kind: p.kind, kindLabel: p.kindLabel, lat: p.lat, lng: p.lng,
        address: p.address ?? null, phone: p.phone ?? null, openingHours: p.openingHours ?? null };
    }
    kit.byHazard[hazards[i]] = ids;
  });
  if (!Object.keys(kit.byHazard).length) throw new Error('Could not reach the safe-places service to make the kit.');
  return kit;
}

export function saveKit(kit: Kit, s: Store | null = store()): boolean {
  try { s?.setItem(KEY, JSON.stringify(kit)); return !!s; } catch { return false; }
}

export function loadKit(s: Store | null = store()): Kit | null {
  try {
    const raw = s?.getItem(KEY);
    if (!raw) return null;
    const k = JSON.parse(raw) as Kit;
    return k && typeof k.savedAt === 'number' && k.at && k.byHazard && k.places ? k : null;
  } catch { return null; }
}

export function clearKit(s: Store | null = store()): void {
  try { s?.removeItem(KEY); } catch { /* ignore */ }
}

export interface KitStop extends KitPlace { distanceM: number; direction: string }

/** The kit's places for a hazard (or for "other" when it has none), measured from where the person is now (or from
 *  where the kit was made): nearest first, with a compass direction, since there may be no map without a signal. */
export function kitStops(kit: Kit, hazard: string, here?: LatLng | null): KitStop[] {
  const ids = kit.byHazard[hazard]?.length ? kit.byHazard[hazard] : kit.byHazard.other ?? [];
  const from = here ?? kit.at;
  return ids.map((id) => kit.places[id]).filter(Boolean).map((p) => ({
    ...p,
    distanceM: haversine([from.lat, from.lng], [p.lat, p.lng]),
    direction: compassWord(bearing([from.lat, from.lng], [p.lat, p.lng])),
  })).sort((a, b) => a.distanceM - b.distanceM);
}

/** A kit made far from here (over 2 km) is about another neighborhood. */
export const kitIsFar = (kit: Kit, here?: LatLng | null) =>
  !!here && haversine([kit.at.lat, kit.at.lng], [here.lat, here.lng]) > 2000;
