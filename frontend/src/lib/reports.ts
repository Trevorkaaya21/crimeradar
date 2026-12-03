// Crime reports and live alerts: the kinds of crime, the reports this device made (and the tokens that remove
// them), which alerts are new, and the photo shrinking done before an upload. Pure functions apart from storage
// and the canvas, so they can be tested (tests/reports.test.ts).

import type { CrimeReport, Dispatch, PoliceCall, ReportType } from '../api.ts';
import { cumulative, distM, project, type LatLng, type Pt } from './geo.ts';

export const REPORT_TYPES: { key: ReportType; label: string; avoidByDefault: boolean }[] = [
  { key: 'assault', label: 'Assault or fight', avoidByDefault: true },
  { key: 'robbery', label: 'Robbery or mugging', avoidByDefault: true },
  { key: 'shooting', label: 'Shots fired or a weapon', avoidByDefault: true },
  { key: 'harassment', label: 'Harassment or threats', avoidByDefault: true },
  { key: 'theft', label: 'Theft or pickpocketing', avoidByDefault: false },
  { key: 'car', label: 'Car break-in or car theft', avoidByDefault: false },
  { key: 'vandalism', label: 'Vandalism', avoidByDefault: false },
  { key: 'suspicious', label: 'Suspicious activity', avoidByDefault: false },
  { key: 'other', label: 'Other crime', avoidByDefault: false },
];

/** A live crime alert, from any source, as the app shows it. */
export interface CrimeAlert {
  id: string;
  source: 'report' | 'fire' | 'police';
  title: string;
  detail: string | null;
  lat: number;
  lng: number;
  time: string;
  avoid: boolean;
  report?: CrimeReport;
}

/** Everything about crime in the feed, newest first: user reports, 911 "scenes of violence", SPD crime calls. */
export function crimeAlerts(reports: CrimeReport[], dispatches: Dispatch[], police: PoliceCall[]): CrimeAlert[] {
  const out: CrimeAlert[] = [
    ...reports.map((r): CrimeAlert => ({ id: r.id, source: 'report', title: r.typeLabel, detail: r.place, lat: r.lat, lng: r.lng, time: r.createdAt, avoid: r.avoid, report: r })),
    ...dispatches.filter((d) => d.kind === 'crime').map((d): CrimeAlert => ({ id: d.id, source: 'fire', title: d.label, detail: d.detail, lat: d.lat, lng: d.lng, time: d.time, avoid: true })),
    ...police.map((p): CrimeAlert => ({ id: p.id, source: 'police', title: p.label, detail: p.detail, lat: p.lat, lng: p.lng, time: p.time, avoid: false })),
  ];
  return out.sort((a, b) => Date.parse(b.time) - Date.parse(a.time));
}

/** Alerts worth a notification: new since the last look, from the last 30 minutes, not made on this device,
 *  and (when the person's location is known) within 3 km. SPD calls are days old, so they never notify. */
export function freshAlerts(items: CrimeAlert[], seen: ReadonlySet<string>, mine: ReadonlySet<string>, here: LatLng | null,
  now = Date.now(), maxAgeMin = 30, radiusM = 3000): CrimeAlert[] {
  return items.filter((a) => a.source !== 'police' && !seen.has(a.id) && !mine.has(a.id)
    && now - Date.parse(a.time) <= maxAgeMin * 60_000
    && (!here || distM(here, a) <= radiusM));
}

export function agoText(iso: string, now = Date.now()): string {
  const min = Math.max(0, Math.round((now - Date.parse(iso)) / 60_000));
  if (min < 2) return 'just now';
  if (min < 60) return `${min} min ago`;
  const h = Math.floor(min / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.floor(h / 24);
  return `${d} day${d > 1 ? 's' : ''} ago`;
}

/** Crimes of the last `maxAgeMin` minutes within `nearM` of the part of a route still ahead (from `pos`, or the whole
 *  route when the position is not known), leaving out the ones at the destination (they cannot be avoided). */
export function crimesAhead(coords: Pt[], items: CrimeAlert[], pos: LatLng | null, now = Date.now(), nearM = 80, maxAgeMin = 180): CrimeAlert[] {
  if (coords.length < 2) return [];
  const acc = cumulative(coords);
  const total = acc[acc.length - 1];
  const here = pos ? project(coords, acc, [pos.lat, pos.lng]).along : 0;
  const end = { lat: coords[coords.length - 1][0], lng: coords[coords.length - 1][1] };
  return items.filter((a) => {
    if (a.source === 'police' || now - Date.parse(a.time) > maxAgeMin * 60_000) return false;
    if (distM(a, end) <= 150) return false;
    const p = project(coords, acc, [a.lat, a.lng]);
    return p.off <= nearM && p.along > here + 20 && p.along <= total;
  });
}

// ---- this device's reports and what it has seen ----

type Store = Pick<Storage, 'getItem' | 'setItem'>;
function store(): Store | null { try { return typeof localStorage === 'undefined' ? null : localStorage; } catch { return null; } }
function read<T>(key: string, fallback: T, s: Store | null = store()): T {
  try { const raw = s?.getItem(key); return raw ? (JSON.parse(raw) as T) : fallback; } catch { return fallback; }
}
function write(key: string, value: unknown, s: Store | null = store()): void {
  try { s?.setItem(key, JSON.stringify(value)); } catch { /* full or blocked */ }
}

const MINE = 'crimeradar.reports.mine.v1';
const LOCAL = 'crimeradar.reports.local.v1';
const SEEN = 'crimeradar.reports.seen.v1';

/** Report id -> the token that removes it (only this device has it). */
export const myReports = (s?: Store | null): Record<string, string> => read(MINE, {}, s);
export function rememberMine(id: string, token: string, s?: Store | null): void {
  const all = myReports(s);
  all[id] = token;
  write(MINE, Object.fromEntries(Object.entries(all).slice(-50)), s);
}
export function forgetMine(id: string, s?: Store | null): void {
  const all = myReports(s);
  delete all[id];
  write(MINE, all, s);
}

/** Reports kept on this device because the reports server could not be reached; dropped after a day. */
export function localReports(now = Date.now(), s?: Store | null): CrimeReport[] {
  return read<CrimeReport[]>(LOCAL, [], s).filter((r) => Date.parse(r.expiresAt) > now);
}
export function saveLocalReport(r: CrimeReport, s?: Store | null): void {
  write(LOCAL, [r, ...localReports(Date.now(), s)].slice(0, 30), s);
}
export function removeLocalReport(id: string, s?: Store | null): void {
  write(LOCAL, localReports(Date.now(), s).filter((r) => r.id !== id), s);
}

export const seenAlerts = (s?: Store | null): Set<string> => new Set(read<string[]>(SEEN, [], s));
export function markSeen(ids: Iterable<string>, s?: Store | null): void {
  write(SEEN, [...new Set([...seenAlerts(s), ...ids])].slice(-500), s);
}

// ---- photos ----

/** The size a photo is drawn at so its long side is at most `max` pixels. */
export function fitSize(width: number, height: number, max = 1280): { width: number; height: number } {
  const k = Math.min(1, max / Math.max(width, height, 1));
  return { width: Math.max(1, Math.round(width * k)), height: Math.max(1, Math.round(height * k)) };
}

/** A picked photo as a JPEG data URL of at most 1280 px. Drawing it on a canvas also drops its metadata
 *  (GPS position, camera) before it leaves the phone; the server removes it again. */
export async function shrinkPhoto(file: File, max = 1280, quality = 0.78): Promise<string> {
  if (!file.type.startsWith('image/')) throw new Error('Choose a photo (JPEG, PNG or WebP).');
  const bitmap = await createImageBitmap(file).catch(() => { throw new Error('This photo could not be opened. Try another one.'); });
  const { width, height } = fitSize(bitmap.width, bitmap.height, max);
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  canvas.getContext('2d')!.drawImage(bitmap, 0, 0, width, height);
  bitmap.close();
  let q = quality;
  let url = canvas.toDataURL('image/jpeg', q);
  while (url.length > 1_400_000 && q > 0.4) { q -= 0.12; url = canvas.toDataURL('image/jpeg', q); }
  return url;
}
