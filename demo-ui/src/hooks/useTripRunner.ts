// Survival guidance engine: plays the walk to a safe place (Simulate) or follows the device
// (watchPosition, only while navigating), moves the traveller on the map, keeps it in view, and works
// out the turn-by-turn guidance (next turn, heading, distance and time to go).

import { useEffect, useRef, useState } from 'react';
import { useApp } from '../context';
import { bearing, cumulative, pointAt, project, type LatLng, type Pt } from '../lib/geo';
import type { RouteStep } from '../lib/osrm';

export interface GuidePlan {
  id: number;
  coords: Pt[];
  duration: number;
  distance: number;
  steps: RouteStep[];
  from: LatLng & { name: string };
  to: LatLng & { name: string };
  simulate: boolean;
}

export interface TripProgress {
  d: number;
  f: number;
  pos: Pt;
  heading: number;
  arrived: boolean;
  /** Live only: more than 60 m from the route. */
  offRoute: boolean;
  nextStep: RouteStep | null;
  distToNext: number;
  remainingM: number;
  remainingS: number;
  waiting: boolean;
}

const OFF_ROUTE_M = 60;

export function useTripRunner(plan: GuidePlan | null): TripProgress | null {
  const { ctrl, toast } = useApp();
  const [progress, setProgress] = useState<TripProgress | null>(null);
  const live = useRef({ ctrl, toast });
  live.current = { ctrl, toast };

  useEffect(() => {
    if (!plan) { setProgress(null); return; }
    const map = live.current.ctrl;
    const coords = plan.coords;
    const acc = cumulative(coords);
    const total = acc[acc.length - 1] || 1;
    let lastPaint = 0;
    let lastFollow = 0;
    let arrived = false;
    let raf = 0;
    let watchId: number | null = null;
    let stopped = false;

    const measure = (pos: Pt, d: number, offRoute: boolean, waiting = false): TripProgress => {
      const ahead = pointAt(coords, acc, Math.min(total, d + 25));
      const heading = d >= total - 1 ? bearing(coords[Math.max(0, coords.length - 2)], coords[coords.length - 1]) : bearing(pos, ahead);
      const nextStep = plan.steps.find((s) => s.at > d + 8 && s.type !== 'depart') ?? null;
      const f = Math.min(1, d / total);
      return {
        d, f, pos, heading, arrived, offRoute, nextStep,
        distToNext: nextStep ? Math.max(0, nextStep.at - d) : Math.max(0, total - d),
        remainingM: Math.max(0, total - d), remainingS: Math.max(0, plan.duration * (1 - f)), waiting,
      };
    };

    const step = (pos: Pt, d: number, now: number, offRoute = false) => {
      const p = measure(pos, d, offRoute);
      map.setTraveler(pos, p.heading);
      if (now - lastFollow > 1500) { lastFollow = now; map.follow(pos, undefined, 0.04); } // the sheet is small while walking
      if (now - lastPaint > 150 || arrived) { lastPaint = now; setProgress(p); }
    };

    const arrive = () => {
      if (arrived) return;
      arrived = true;
      cancelAnimationFrame(raf);
      if (watchId != null) navigator.geolocation.clearWatch(watchId);
      watchId = null;
      setProgress(measure(coords[coords.length - 1], total, false));
    };

    map.flyTo(coords[0][0], coords[0][1], 16.2, 0.04);
    map.setTraveler(coords[0], measure(coords[0], 0, false).heading);
    setProgress(measure(coords[0], 0, false, !plan.simulate));

    if (plan.simulate) {
      const seconds = Math.min(40, Math.max(14, plan.duration / 25));
      const t0 = performance.now() + 900; // let the camera settle first
      const frame = (now: number) => {
        if (stopped) return;
        const f = Math.max(0, Math.min(1, (now - t0) / (seconds * 1000)));
        const d = f * total;
        step(pointAt(coords, acc, d), d, now);
        if (f < 1) raf = requestAnimationFrame(frame);
        else arrive();
      };
      raf = requestAnimationFrame(frame);
    } else if (!('geolocation' in navigator)) {
      live.current.toast('This browser cannot share its location. Use Simulate to see the guidance.');
    } else {
      watchId = navigator.geolocation.watchPosition((p) => {
        if (stopped || arrived) return;
        const pos: Pt = [p.coords.latitude, p.coords.longitude];
        const { along, off } = project(coords, acc, pos);
        step(pos, along, performance.now(), off > OFF_ROUTE_M);
        if (total - along < 30 && off < OFF_ROUTE_M) arrive();
      }, (err) => {
        live.current.toast(err.code === 1
          ? 'Location access is off, so live guidance cannot follow you. Use Simulate, or allow location.'
          : 'Waiting for your location…');
      }, { enableHighAccuracy: true, maximumAge: 5000, timeout: 20000 });
    }

    return () => {
      stopped = true;
      cancelAnimationFrame(raf);
      if (watchId != null) navigator.geolocation.clearWatch(watchId);
      map.setTraveler(null);
    };
  }, [plan]);

  return progress;
}
