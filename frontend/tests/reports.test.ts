import { test } from 'node:test';
import assert from 'node:assert/strict';
import type { CrimeReport, Dispatch, PoliceCall } from '../src/api.ts';
import { agoText, crimeAlerts, crimesAhead, fitSize, freshAlerts, localReports, markSeen, myReports, rememberMine, forgetMine, saveLocalReport, seenAlerts } from '../src/lib/reports.ts';
import { DEMO_ACCOUNT, checkSignIn, clearSession, loadSession, saveSession } from '../src/lib/session.ts';

const NOW = Date.parse('2026-12-03T20:00:00Z');
const iso = (minAgo: number) => new Date(NOW - minAgo * 60_000).toISOString();
const here = { lat: 47.6094, lng: -122.3414 };

function memory() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => { m.set(k, v); }, removeItem: (k: string) => { m.delete(k); } };
}
const report = (id: string, minAgo: number, lat = here.lat, lng = here.lng): CrimeReport => ({
  id, type: 'robbery', typeLabel: 'Robbery or mugging', lat, lng, place: 'Pike St', story: '', avoid: true, reporter: 'admin',
  createdAt: iso(minAgo), expiresAt: new Date(NOW + 24 * 3600_000 - minAgo * 60_000).toISOString(), photoUrl: null, flags: 0,
});
const dispatch = (id: string, kind: Dispatch['kind'], minAgo: number): Dispatch => ({ id, source: 'fire', kind, label: 'Violence or shooting', detail: 'Scenes Of Violence 7', lat: 47.61, lng: -122.34, time: iso(minAgo) });
const police: PoliceCall = { id: 'spd-1', source: 'police', kind: 'crime', label: 'Shots Heard · In Progress', detail: 'Belltown', priority: 1, lat: 47.615, lng: -122.345, time: iso(3 * 24 * 60) };

test('the demo account signs in, anything else does not', () => {
  assert.equal(checkSignIn(DEMO_ACCOUNT.username, DEMO_ACCOUNT.password), null);
  assert.equal(checkSignIn(' ADMIN ', DEMO_ACCOUNT.password), null);
  assert.match(checkSignIn('admin', 'nope') ?? '', /not the demo account/);
  assert.match(checkSignIn('', '') ?? '', /Enter the username/);
});

test('a session lasts for the tab, or on the device when kept', () => {
  const s = { tab: memory(), device: memory() };
  assert.equal(loadSession(s), null);
  saveSession('admin', false, s, 1);
  assert.equal(loadSession(s)?.name, 'admin');
  assert.equal(loadSession({ tab: memory(), device: s.device }), null);     // a new tab: sign in again
  saveSession('admin', true, s, 2);
  assert.equal(loadSession({ tab: memory(), device: s.device })?.signedInAt, 2);
  clearSession(s);
  assert.equal(loadSession(s), null);
});

test('crime alerts merge every source, newest first, and keep only crime dispatches', () => {
  const all = crimeAlerts([report('r1', 5)], [dispatch('fire-1', 'crime', 2), dispatch('fire-2', 'fire', 1)], [police]);
  assert.deepEqual(all.map((a) => a.id), ['fire-1', 'r1', 'spd-1']);
  assert.equal(all[1].report?.id, 'r1');
});

test('fresh alerts: new, recent, not mine, near me; police calls never notify', () => {
  const items = crimeAlerts([report('r1', 5), report('r2', 50), report('far', 5, 47.70, -122.30), report('mine', 1)],
    [dispatch('fire-1', 'crime', 3)], [police]);
  const fresh = freshAlerts(items, new Set(['fire-1']), new Set(['mine']), here, NOW);
  assert.deepEqual(fresh.map((a) => a.id), ['r1']);
  // No location: anywhere in the city.
  assert.deepEqual(freshAlerts(items, new Set(), new Set(), null, NOW).map((a) => a.id).sort(), ['far', 'fire-1', 'mine', 'r1'].sort());
});

test('ago text and photo sizes', () => {
  assert.equal(agoText(iso(0.5), NOW), 'just now');
  assert.equal(agoText(iso(12), NOW), '12 min ago');
  assert.equal(agoText(iso(185), NOW), '3 h ago');
  assert.equal(agoText(iso(60 * 50), NOW), '2 days ago');
  assert.deepEqual(fitSize(4032, 3024), { width: 1280, height: 960 });
  assert.deepEqual(fitSize(800, 600), { width: 800, height: 600 });
});

test('this device remembers its reports, local reports and what it has seen', () => {
  const s = memory();
  rememberMine('a', 'tok-a', s);
  rememberMine('b', 'tok-b', s);
  forgetMine('a', s);
  assert.deepEqual(myReports(s), { b: 'tok-b' });
  saveLocalReport(report('local-1', 1), s);
  assert.deepEqual(localReports(NOW, s).map((r) => r.id), ['local-1']);
  assert.deepEqual(localReports(NOW + 25 * 3600_000, s), []);   // gone after a day
  markSeen(['x', 'y'], s);
  markSeen(['y', 'z'], s);
  assert.deepEqual([...seenAlerts(s)], ['x', 'y', 'z']);
});

test('crimes ahead on the route: near it, ahead of me, recent, not at the destination', () => {
  const coords: [number, number][] = [[47.600, -122.340], [47.610, -122.340], [47.620, -122.340]];
  const a = (id: string, lat: number, lng: number, minAgo = 5) => crimeAlerts([report(id, minAgo, lat, lng)], [], [])[0];
  const items = [a('ahead', 47.612, -122.3401), a('behind', 47.603, -122.3401), a('far', 47.612, -122.330),
    a('old', 47.614, -122.3401, 300), a('at-end', 47.6195, -122.3401)];
  const me = { lat: 47.606, lng: -122.340 };
  assert.deepEqual(crimesAhead(coords, items, me, NOW).map((x) => x.id), ['ahead']);
  assert.deepEqual(crimesAhead(coords, items, null, NOW).map((x) => x.id).sort(), ['ahead', 'behind']);
});
