// Background danger alerts when no trip runs: only if the user kept alerts on AND already allowed location (CrimeRadar never asks for
// location by itself). The block under the person is found in the grid of the risk model, and it is compared with the high blocks of the
// heatmap for the hour (the same answer the crime map and Home use, so it is usually already there).

import { useEffect } from 'react';
import type { Mode, RiskMeta } from '../api';
import { seattleClock } from '../lib/clock';
import type { DangerAlerts } from '../lib/danger';
import { inSeattle } from '../lib/geo';
import { cellOf, highCells } from '../lib/blocks';
import { loadHeatmap } from '../lib/heatmap';

export function usePassiveAlerts(danger: DangerAlerts | null, enabled: boolean, mode: Mode, grid?: RiskMeta['grid']) {
  useEffect(() => {
    if (!danger || !enabled || !('geolocation' in navigator) || !navigator.permissions) return;
    let watchId: number | null = null;
    let stopped = false;
    let known: { key: string; cells: Set<number> } | null = null;
    const highFor = async (hour: number, weekend: boolean) => {
      const dayType = weekend ? 'weekend' : 'weekday';
      const key = `${dayType}|${hour}`;
      if (known?.key === key) return known.cells;
      const cells = highCells(await loadHeatmap('walk', dayType, hour, 'elevated'));
      known = { key, cells };
      return cells;
    };
    const timer = window.setTimeout(() => {
      navigator.permissions.query({ name: 'geolocation' }).then((s) => {
        if (stopped || s.state !== 'granted') return;
        watchId = navigator.geolocation.watchPosition((p) => {
          const { latitude: lat, longitude: lng } = p.coords;
          if (!inSeattle(lat, lng)) return;
          const { hour, weekend } = seattleClock();
          highFor(hour, weekend).then((cells) => {
            const cell = cellOf(lat, lng, grid);
            if (!stopped && cell >= 0 && cells.has(cell)) danger.here(cell, mode, { areaCooldown: 900000, globalCooldown: 120000 });
          }).catch(() => { /* background alerts are optional */ });
        }, () => { /* background alerts are optional */ }, { enableHighAccuracy: false, maximumAge: 30000, timeout: 30000 });
      }).catch(() => { /* permissions API unavailable */ });
    }, 5000); // let the person look around before any alert
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      if (watchId != null) navigator.geolocation.clearWatch(watchId);
    };
  }, [danger, enabled, mode, grid]);
}
