// The places a person can pick without typing: "My location", "Pick on the map", saved places, recent trips and popular places while they
// type. Go somewhere and Parking both use them in their place boxes.

import { useMemo } from 'react';
import { useApp } from '../../context';
import type { Place } from '../../lib/places';
import type { SavedKind } from '../../lib/storage';
import type { Section } from './PlaceBox';

export const asPlace = (p: { label: string; address: string; lat: number; lng: number; kind: SavedKind }): Place =>
  ({ name: p.label, detail: p.address, lat: p.lat, lng: p.lng, kind: p.kind });

/** The destinations of the recent trips, newest first, each place once. */
export function useRecentPlaces(): Place[] {
  const { trips } = useApp();
  return useMemo(() => {
    const seen = new Set<string>();
    const out: Place[] = [];
    for (const t of trips) {
      const key = `${t.toLabel}|${t.toLat.toFixed(4)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ name: t.toLabel, detail: 'Recent trip', lat: t.toLat, lng: t.toLng, kind: 'recent' });
    }
    return out;
  }, [trips]);
}

/** The suggestions of a place box: before typing, the two actions and the lists; while typing, the places that match. */
export function useSuggestions() {
  const { landmarks, location, places } = useApp();
  const recent = useRecentPlaces();
  return (q: string, forFrom: boolean): Section[] => {
    const ql = q.toLowerCase();
    const saved = places.map(asPlace);
    const marks: Place[] = landmarks.map((l) => ({ name: l.name, detail: l.category ?? 'Landmark', lat: l.lat, lng: l.lng, kind: 'landmark' }));
    const out: Section[] = [];
    if (!q) {
      out.push({ title: null, items: [
        { name: 'My location', detail: location ? 'Your set location' : 'Use this device’s location', lat: 0, lng: 0, kind: 'gps' },
        { name: 'Pick on the map', detail: forFrom ? 'Tap where you start' : 'Tap where you go', lat: 0, lng: 0, kind: 'pin' },
      ] });
      if (saved.length) out.push({ title: 'Saved', items: saved });
      if (recent.length) out.push({ title: 'Recent', items: recent.slice(0, 3) });
      out.push({ title: 'Popular places', items: marks.slice(0, 6) });
    } else {
      const match = (x: Place) => x.name.toLowerCase().includes(ql) || String(x.detail ?? '').toLowerCase().includes(ql);
      const found = [...saved, ...recent, ...marks].filter(match).slice(0, 5);
      if (found.length) out.push({ title: 'Suggestions', items: found });
    }
    return out;
  };
}
