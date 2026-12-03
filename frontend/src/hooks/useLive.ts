// The live feed: crime reports from users, Seattle Fire's live 911 dispatches and SPD 911 crime calls, for the
// whole city (GET /api/live, every 30 seconds while the page is visible). A new crime close to you (or anywhere,
// when your location is not set) raises an alert: a toast with a vibration, and a system notification when the
// page is in the background and notifications are allowed.
//
// If the reports server cannot be reached (an older server, no connection, or ?demo=1), reports you make are kept
// on this device and the app says so.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, DEMO_FORCED, api, type CrimeReport, type LiveFeed, type NewReport } from '../api';
import type { LatLng } from '../lib/geo';
import { distM } from '../lib/geo';
import { formatDistance } from '../lib/format';
import {
  REPORT_TYPES, crimeAlerts, forgetMine, freshAlerts, localReports, markSeen, myReports, rememberMine, removeLocalReport,
  saveLocalReport, seenAlerts, type CrimeAlert,
} from '../lib/reports';

const POLL_MS = 30_000;
const SLOW_POLL_MS = 120_000;

export interface Live {
  feed: LiveFeed | null;
  /** Crime alerts, newest first: user reports (also this device's local ones), 911 violence, SPD crime calls. */
  crimes: CrimeAlert[];
  /** Live 911 dispatches that are not about crime: fires, crashes, gas leaks, rescues. */
  emergencies: LiveFeed['dispatches'];
  /** The reports server is not there (older server or no connection): reports stay on this device. */
  localOnly: boolean;
  loading: boolean;
  mine: ReadonlySet<string>;
  report: (body: NewReport) => Promise<CrimeReport>;
  flag: (id: string) => Promise<void>;
  remove: (id: string) => Promise<void>;
  refresh: () => void;
}

interface Options {
  enabled: boolean;
  here: LatLng | null;
  /** A new crime alert arrived. */
  onAlert: (text: string, alert: CrimeAlert) => void;
}

export function useLive({ enabled, here, onAlert }: Options): Live {
  const [feed, setFeed] = useState<LiveFeed | null>(null);
  const [local, setLocal] = useState<CrimeReport[]>(() => localReports());
  const [localOnly, setLocalOnly] = useState(DEMO_FORCED);
  const [loading, setLoading] = useState(false);
  const [mine, setMine] = useState<Set<string>>(() => new Set(Object.keys(myReports())));
  const [tick, setTick] = useState(0);
  const first = useRef(true);
  const latest = useRef({ here, onAlert });
  latest.current = { here, onAlert };

  useEffect(() => {
    if (!enabled) return;
    if (DEMO_FORCED) { setLocalOnly(true); return; }
    const c = new AbortController();
    let timer = 0;
    let wait = POLL_MS;
    const load = () => {
      if (document.hidden) { timer = window.setTimeout(load, wait); return; }
      setLoading(true);
      api.live(c.signal).then((f) => {
        setFeed(f);
        setLocalOnly(false);
        wait = POLL_MS;
      }).catch((e) => {
        if (c.signal.aborted) return;
        // An older server has no /api/live yet, or the server is down: keep what we have, ask again more slowly.
        if (e instanceof ApiError && (e.status === 404 || e.status === null)) setLocalOnly(true);
        wait = SLOW_POLL_MS;
      }).finally(() => {
        if (c.signal.aborted) return;
        setLoading(false);
        timer = window.setTimeout(load, wait);
      });
    };
    load();
    const onVisible = () => { if (!document.hidden) { window.clearTimeout(timer); load(); } };
    document.addEventListener('visibilitychange', onVisible);
    return () => { c.abort(); window.clearTimeout(timer); document.removeEventListener('visibilitychange', onVisible); };
  }, [enabled, tick]);

  const crimes = useMemo(() => {
    const server = feed?.reports ?? [];
    const ids = new Set(server.map((r) => r.id));
    return crimeAlerts([...local.filter((r) => !ids.has(r.id)), ...server], feed?.dispatches ?? [], feed?.police ?? []);
  }, [feed, local]);

  // New alerts: the first answer only marks what is already there as seen (no burst of old alerts on opening).
  useEffect(() => {
    if (!feed) return;
    const seen = seenAlerts();
    const fresh = first.current ? [] : freshAlerts(crimes, seen, mine, latest.current.here);
    first.current = false;
    markSeen(crimes.map((a) => a.id));
    if (!fresh.length) return;
    const top = fresh[0];
    const where = latest.current.here ? `, ${formatDistance(distM(latest.current.here, top))} away` : '';
    const more = fresh.length > 1 ? ` (+${fresh.length - 1} more)` : '';
    const text = `${top.source === 'report' ? 'Reported' : '911'}: ${top.title}${where}${more}`;
    latest.current.onAlert(text, top);
    try { navigator.vibrate?.([200, 100, 200]); } catch { /* not supported */ }
    if (document.hidden && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
      try { new Notification('CrimeRadar crime alert', { body: text, tag: top.id }); } catch { /* not allowed here */ }
    }
  }, [feed, crimes, mine]);

  const report = useCallback(async (body: NewReport): Promise<CrimeReport> => {
    const keepHere = (): CrimeReport => {
      const now = new Date();
      const r: CrimeReport = {
        id: `local-${now.getTime()}`, type: body.type, typeLabel: REPORT_TYPES.find((t) => t.key === body.type)?.label ?? 'Crime', lat: body.lat, lng: body.lng, place: body.place ?? null,
        story: body.story, avoid: body.avoid, reporter: body.reporter ?? 'You', createdAt: now.toISOString(),
        expiresAt: new Date(now.getTime() + 24 * 3600_000).toISOString(), photoUrl: body.photo ?? null, flags: 0, localOnly: true,
      };
      saveLocalReport(r);
      setLocal(localReports());
      return r;
    };
    if (DEMO_FORCED) return keepHere();
    try {
      const { report: r, deleteToken } = await api.createReport(body);
      rememberMine(r.id, deleteToken);
      markSeen([r.id]);
      setMine(new Set(Object.keys(myReports())));
      setFeed((f) => (f ? { ...f, reports: [r, ...f.reports.filter((x) => x.id !== r.id)] } : f));
      setLocalOnly(false);
      return r;
    } catch (e) {
      if (e instanceof ApiError && (e.status === 404 || e.status === null)) { setLocalOnly(true); return keepHere(); }
      throw e;
    }
  }, []);

  const flag = useCallback(async (id: string) => {
    const r = await api.flagReport(id);
    if (r.hidden) setFeed((f) => (f ? { ...f, reports: f.reports.filter((x) => x.id !== id) } : f));
  }, []);

  const remove = useCallback(async (id: string) => {
    if (id.startsWith('local-')) { removeLocalReport(id); setLocal(localReports()); return; }
    const token = myReports()[id];
    if (!token) throw new Error('Only the device that made a report can remove it.');
    await api.removeReport(id, token);
    forgetMine(id);
    setMine(new Set(Object.keys(myReports())));
    setFeed((f) => (f ? { ...f, reports: f.reports.filter((x) => x.id !== id) } : f));
  }, []);

  const mineAll = useMemo(() => new Set([...mine, ...local.map((r) => r.id)]), [mine, local]);
  return {
    feed, crimes, emergencies: (feed?.dispatches ?? []).filter((d) => d.kind !== 'crime'), localOnly, loading,
    mine: mineAll, report, flag, remove, refresh: () => setTick((n) => n + 1),
  };
}
