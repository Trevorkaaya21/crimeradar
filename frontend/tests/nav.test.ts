// Tests for the history rules in lib/nav.ts. Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import { HOME, NAV_START, navStep, type NavState, type View } from '../src/lib/nav.ts';

/** Follow a list of screen changes and count how many history entries they leave. */
function walkThrough(steps: View[], start: View = HOME, st: NavState = NAV_START) {
  let from = start;
  let entries = 1;
  const ops: string[] = [];
  for (const to of steps) {
    const r = navStep(from, to, st);
    st = r.st;
    ops.push(r.op);
    if (r.op === 'push') entries += 1;
    if (r.op === 'back') entries -= 1;
    if (r.op !== 'none') from = to;
  }
  return { entries, ops, st };
}

test('the same screen does nothing', () => {
  assert.equal(navStep('explore', 'explore', NAV_START).op, 'none');
});

test('Home is Go somewhere: the From and To bar on the map', () => {
  assert.equal(HOME, 'directions');
});

test('Home to a screen adds one entry, so Back returns to Home', () => {
  const r = navStep(HOME, 'explore', NAV_START);
  assert.equal(r.op, 'push');
  assert.equal(r.st.fromHome, true);
});

test('screen to screen replaces the entry: five taps leave two entries', () => {
  const { entries, ops } = walkThrough(['explore', 'parking', 'walk', 'places', 'alerts']);
  assert.deepEqual(ops, ['push', 'replace', 'replace', 'replace', 'replace']);
  assert.equal(entries, 2);
});

test('Home from a screen opened from Home goes back instead of adding an entry', () => {
  const { entries, ops } = walkThrough(['explore', 'alerts', HOME]);
  assert.deepEqual(ops, ['push', 'replace', 'back']);
  assert.equal(entries, 1);
});

test('Home with nothing under it replaces the entry', () => {
  assert.equal(navStep('explore', HOME, NAV_START).op, 'replace');
});

test('trip guidance is a flow: it adds one entry and ending it (back to Home) removes that entry', () => {
  const { entries, ops, st } = walkThrough(['trip', HOME]);
  assert.deepEqual(ops, ['push', 'back']);
  assert.equal(entries, 1);
  assert.equal(st.inTrip, false);
});

test('ending a trip into another screen replaces the trip entry', () => {
  const r = navStep('trip', 'alerts', { fromHome: false, inTrip: true });
  assert.equal(r.op, 'replace');
  assert.equal(r.st.inTrip, false);
});

test('a trip with no entry of its own (a reload on the trip address) leaves with a replace', () => {
  assert.equal(navStep('trip', HOME, NAV_START).op, 'replace');
});

test('the turn banner reads the turn from the words when a step has no modifier (steps from the CrimeRadar API)', async () => {
  const { glyphFor } = await import('../src/lib/turns.ts');
  const g = (instruction: string) => glyphFor({ type: 'turn', instruction });
  assert.deepEqual(g('Turn left onto Pine Street'), { glyph: 'turn', left: true });
  assert.deepEqual(g('Turn slight right onto 5th Avenue'), { glyph: 'slight', left: false });
  assert.deepEqual(g('Turn sharp left'), { glyph: 'sharp', left: true });
  assert.deepEqual(g('Make a U-turn'), { glyph: 'uturn', left: false });
  assert.deepEqual(g('Continue straight'), { glyph: 'straight', left: false });
  assert.deepEqual(glyphFor({ type: 'arrive', instruction: 'Arrive at the destination' }), { glyph: 'arrive', left: false });
});
