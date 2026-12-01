// The choices of the crime map and Home (the lens, weekday or weekend, the hour, the map layer, "Play the day") live here,
// outside the panel, so the controls on the map, the Home screen and the crime map panel read and change the same state.
// The hour and the day type always start at "now" (a saved hour from yesterday would be wrong today); the lens and the layer are kept.

import { useSyncExternalStore } from 'react';
import type { DayType, Lens } from '../api';
import { seattleClock } from './clock';
import { readJson, writeJson } from './storage';

/** 'flat' = blocks colored by score, '3d' = columns whose height is the score. */
export type LayerKey = 'flat' | '3d';
export interface ExploreState { lens: Lens; dayType: DayType; hour: number; layer: LayerKey; showLow: boolean; playing: boolean }

const KEY = 'crimeradar.explore.v2';
export const LENSES: readonly Lens[] = ['walk', 'park', 'home'];

/** The hour and the day type of Seattle right now. */
export function nowChoice(): { hour: number; dayType: DayType } {
  const n = seattleClock();
  return { hour: n.hour, dayType: n.weekend ? 'weekend' : 'weekday' };
}

function load(): ExploreState {
  const saved = readJson<Partial<ExploreState> | null>(KEY, null);
  return {
    lens: saved?.lens && LENSES.includes(saved.lens) ? saved.lens : 'walk',
    ...nowChoice(),
    layer: saved?.layer === '3d' ? '3d' : 'flat',
    showLow: saved?.showLow === true,
    playing: false,
  };
}

let state = load();
const listeners = new Set<() => void>();
const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
};

export function setExplore(patch: Partial<ExploreState>) {
  state = { ...state, ...patch };
  writeJson(KEY, { lens: state.lens, layer: state.layer, showLow: state.showLow }); // the time and "playing" are never saved
  listeners.forEach((fn) => fn());
}

/** Back to the hour and the day type of right now. */
export const goNow = () => setExplore({ ...nowChoice(), playing: false });

export const useExplore = (): ExploreState => useSyncExternalStore(subscribe, () => state);
