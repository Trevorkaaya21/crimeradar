// Tests for the Walk with me rules. Run with `npm test` (Node 24 runs TypeScript directly).
import assert from 'node:assert/strict';
import test from 'node:test';
import {
  IDLE, alertText, cleanPhone, clockText, mapLink, matchWord, safeText, secondsLeft, smsHref, startText, telHref, validPhone,
  walkStep, type WalkEvent, type WalkRules, type WalkState,
} from '../src/lib/walk.ts';

const rules: WalkRules = { intervalSec: 600, countdownSec: 15, stoppedSec: 180, checkWord: 'Sunshine', duressWord: 'pineapple' };
const T0 = 1_000_000;
const MIN = 60_000;
const run = (events: WalkEvent[], r: WalkRules = rules, from: WalkState = IDLE) => events.reduce((s, e) => walkStep(s, e, r), from);
const started = (tracking = true, r: WalkRules = rules) => run([{ type: 'start', at: T0, tracking }], r);

test('start: the walk is active and the first check-in is scheduled', () => {
  const s = started();
  assert.equal(s.phase, 'active');
  assert.equal(s.walking, true);
  assert.equal(s.nextCheckAt, T0 + 10 * MIN);
  assert.equal(s.lastMoveAt, T0);
});

test('start: without tracking, movement is not watched', () => {
  assert.equal(started(false).lastMoveAt, null);
});

test('start: a second start does not restart a running walk', () => {
  const s = started();
  assert.equal(walkStep(s, { type: 'start', at: T0 + 5000, tracking: true }, rules), s);
});

test('tick: nothing happens before the check-in time', () => {
  const s = started();
  assert.equal(walkStep(s, { type: 'tick', at: T0 + 10 * MIN - 1 }, { ...rules, stoppedSec: 0 }), s);
});

test('tick: at the check-in time the person is asked "Are you OK?" with a countdown', () => {
  const s = run([{ type: 'start', at: T0, tracking: true }, { type: 'moved', at: T0 + 9 * MIN }, { type: 'tick', at: T0 + 10 * MIN }]);
  assert.equal(s.phase, 'asking');
  assert.equal(s.askWhy, 'timer');
  assert.equal(s.askUntil, T0 + 10 * MIN + 15_000);
});

test('ok: answering goes back to active and schedules the next check-in', () => {
  const at = T0 + 10 * MIN;
  const s = run([
    { type: 'start', at: T0, tracking: false }, { type: 'tick', at }, { type: 'ok', at: at + 4000 },
  ]);
  assert.equal(s.phase, 'active');
  assert.equal(s.checkIns, 1);
  assert.equal(s.askUntil, null);
  assert.equal(s.nextCheckAt, at + 4000 + 10 * MIN);
});

test('no answer: when the countdown ends, a visible alert is raised', () => {
  const at = T0 + 10 * MIN;
  const s = run([{ type: 'start', at: T0, tracking: false }, { type: 'tick', at }, { type: 'tick', at: at + 15_000 }]);
  assert.equal(s.phase, 'alerting');
  assert.equal(s.alert?.cause, 'no_answer');
  assert.equal(s.alert?.silent, false);
  assert.equal(s.alert?.why, 'timer');
  assert.equal(s.nextCheckAt, null);
});

test('no answer: one second before the countdown ends the person is still being asked', () => {
  const at = T0 + 10 * MIN;
  const s = run([{ type: 'start', at: T0, tracking: false }, { type: 'tick', at }, { type: 'tick', at: at + 14_999 }]);
  assert.equal(s.phase, 'asking');
});

test('stopped: asks when the phone has not moved for too long', () => {
  const s = run([{ type: 'start', at: T0, tracking: true }, { type: 'tick', at: T0 + 3 * MIN }]);
  assert.equal(s.phase, 'asking');
  assert.equal(s.askWhy, 'stopped');
});

test('stopped: moving resets the clock', () => {
  const s = run([
    { type: 'start', at: T0, tracking: true }, { type: 'moved', at: T0 + 2 * MIN }, { type: 'tick', at: T0 + 4 * MIN },
  ]);
  assert.equal(s.phase, 'active');
  assert.equal(run([{ type: 'tick', at: T0 + 5 * MIN }], rules, s).phase, 'asking');
});

test('stopped: never asks when movement is not tracked, or after tracking is lost', () => {
  assert.equal(run([{ type: 'start', at: T0, tracking: false }, { type: 'tick', at: T0 + 9 * MIN }]).phase, 'active');
  const lost = run([{ type: 'start', at: T0, tracking: true }, { type: 'untracked', at: T0 + MIN }, { type: 'tick', at: T0 + 9 * MIN }]);
  assert.equal(lost.phase, 'active');
});

test('stopped: answering gives a fresh grace period', () => {
  const s = run([
    { type: 'start', at: T0, tracking: true }, { type: 'tick', at: T0 + 3 * MIN }, { type: 'ok', at: T0 + 3 * MIN + 2000 },
    { type: 'tick', at: T0 + 5 * MIN },
  ]);
  assert.equal(s.phase, 'active');
});

test('words: the check-in word works like the OK button, in any case', () => {
  const s = run([{ type: 'start', at: T0, tracking: false }, { type: 'ask', at: T0 + 1000 }, { type: 'word', at: T0 + 2000, text: '  SUNSHINE ' }]);
  assert.equal(s.phase, 'active');
  assert.equal(s.checkIns, 1);
  assert.equal(s.alert, null);
});

test('words: the secret help word looks like a check-in but raises a silent alert', () => {
  const s = run([{ type: 'start', at: T0, tracking: false }, { type: 'ask', at: T0 + 1000 }, { type: 'word', at: T0 + 2000, text: 'Pineapple' }]);
  assert.equal(s.phase, 'active');
  assert.equal(s.checkIns, 1);
  assert.equal(s.alert?.cause, 'duress');
  assert.equal(s.alert?.silent, true);
});

test('words: the secret help word raises only one silent alert', () => {
  const once = run([{ type: 'start', at: T0, tracking: false }, { type: 'word', at: T0 + 1000, text: 'pineapple' }]);
  const twice = walkStep(once, { type: 'word', at: T0 + 9000, text: 'pineapple' }, rules);
  assert.equal(twice.alert?.id, once.alert?.id);
});

test('words: a wrong word changes nothing', () => {
  const s = run([{ type: 'start', at: T0, tracking: false }, { type: 'ask', at: T0 + 1000 }]);
  assert.equal(walkStep(s, { type: 'word', at: T0 + 2000, text: 'banana' }, rules), s);
});

test('words: with no words set, nothing matches (real walk)', () => {
  const none: WalkRules = { ...rules, checkWord: '', duressWord: '' };
  assert.equal(matchWord(none, ''), 'none');
  assert.equal(matchWord(none, 'sunshine'), 'none');
  assert.equal(matchWord(rules, 'sunshine'), 'check');
  assert.equal(matchWord(rules, 'PINEAPPLE'), 'duress');
});

test('sos: the help button raises an alert during a walk', () => {
  const s = run([{ type: 'start', at: T0, tracking: false }, { type: 'sos', at: T0 + 5000 }]);
  assert.equal(s.phase, 'alerting');
  assert.equal(s.alert?.cause, 'sos');
  assert.equal(s.walking, true);
});

test('sos: works with no walk, and "it was a mistake" returns to idle', () => {
  const s = walkStep(IDLE, { type: 'sos', at: T0 }, rules);
  assert.equal(s.phase, 'alerting');
  assert.equal(s.walking, false);
  assert.deepEqual(walkStep(s, { type: 'cancelAlert', at: T0 + 1000 }, rules), IDLE);
});

test('cancelAlert: during a walk it goes back to active with a new check-in time', () => {
  const alerting = run([{ type: 'start', at: T0, tracking: false }, { type: 'sos', at: T0 + 5000 }]);
  const s = walkStep(alerting, { type: 'cancelAlert', at: T0 + 20_000 }, rules);
  assert.equal(s.phase, 'active');
  assert.equal(s.alert, null);
  assert.equal(s.nextCheckAt, T0 + 20_000 + 10 * MIN);
});

test('end: the walk is done, and later ticks are ignored', () => {
  const s = run([{ type: 'start', at: T0, tracking: false }, { type: 'end', at: T0 + MIN, reason: 'arrived' }]);
  assert.equal(s.phase, 'done');
  assert.equal(s.endReason, 'arrived');
  assert.equal(walkStep(s, { type: 'tick', at: T0 + 99 * MIN }, rules), s);
  assert.equal(walkStep(s, { type: 'ok', at: T0 + 99 * MIN }, rules), s);
});

test('sos: still works after a walk is done', () => {
  const done = run([{ type: 'start', at: T0, tracking: false }, { type: 'end', at: T0 + MIN, reason: 'stopped' }]);
  const s = walkStep(done, { type: 'sos', at: T0 + 2 * MIN }, rules);
  assert.equal(s.phase, 'alerting');
  assert.equal(s.walking, false);
  assert.equal(s.alert?.cause, 'sos');
});

test('reset: back to idle', () => {
  assert.deepEqual(run([{ type: 'start', at: T0, tracking: false }, { type: 'reset' }]), IDLE);
});

test('time helpers', () => {
  assert.equal(secondsLeft(T0 + 4500, T0), 5);
  assert.equal(secondsLeft(T0 - 1, T0), 0);
  assert.equal(secondsLeft(null, T0), 0);
  assert.equal(clockText(245), '4:05');
  assert.equal(clockText(0), '0:00');
  assert.equal(clockText(-5), '0:00');
});

test('messages: the map link and the alert texts say who, when and where', () => {
  const fix = { lat: 47.60948, lng: -122.34215, at: T0 };
  assert.equal(mapLink(fix), 'https://www.openstreetmap.org/?mlat=47.60948&mlon=-122.34215#map=17/47.60948/-122.34215');
  const none = alertText({ cause: 'no_answer', why: 'timer' }, fix, '9:42 PM', '9:41 PM');
  assert.match(none, /9:42 PM/);
  assert.match(none, /did not answer a safety check/);
  assert.match(none, /openstreetmap\.org/);
  assert.match(none, /9:41 PM/);
  assert.match(alertText({ cause: 'no_answer', why: 'stopped' }, fix, '9:42 PM'), /stopped moving/);
  assert.match(alertText({ cause: 'sos', why: null }, fix, '9:42 PM'), /pressed the help button/);
  const duress = alertText({ cause: 'duress', why: null }, fix, '9:42 PM');
  assert.match(duress, /do not call me/i);
  assert.match(duress, /Call 911/);
  assert.match(alertText({ cause: 'sos', why: null }, null, '9:42 PM'), /could not get my location/);
  assert.match(startText('Home', 10, fix, '9:10 PM'), /to Home at 9:10 PM/);
  assert.match(startText(null, 10, null, '9:10 PM'), /every 10 minutes/);
  assert.match(safeText('9:50 PM'), /I am safe/);
});

test('phone numbers: clean, check, and build links', () => {
  assert.equal(cleanPhone('(206) 555-0100'), '2065550100');
  assert.equal(cleanPhone(' +1 206 555 0100 '), '+12065550100');
  assert.equal(validPhone('206-555-0100'), true);
  assert.equal(validPhone('12345'), false);
  assert.equal(validPhone('abc'), false);
  assert.equal(validPhone('+1234567890123456'), false);
  assert.equal(telHref('(206) 555-0100'), 'tel:2065550100');
  const href = smsHref('206 555 0100', 'Help & call me: https://x.test/?a=1');
  assert.ok(href.startsWith('sms:2065550100?&body='));
  assert.ok(!href.includes(' '));
  assert.ok(href.includes('%26'));
});
