// Tests for the ear (lib/speech.ts, listenLive): how a phone-style call hears turns. A fake recognizer stands in for the
// browser's, and the clock is a mock, so the pauses are exact. Run: npm test.

import { afterEach, beforeEach, describe, it, mock } from 'node:test';
import assert from 'node:assert/strict';
import { level } from '../src/lib/kokoro.ts';
import { listenLive, rankVoices, sentences, turnPause, voiceScore, type LiveEar, type Recognition } from '../src/lib/speech.ts';

/** A look-alike of the browser's SpeechRecognition. The test plays the part of the speech engine. */
class FakeRec implements Recognition {
  static all: FakeRec[] = [];
  lang = '';
  interimResults = false;
  continuous = false;
  maxAlternatives = 1;
  onresult: Recognition['onresult'] = null;
  onerror: Recognition['onerror'] = null;
  onend: Recognition['onend'] = null;
  started = false;
  aborted = false;
  constructor() { FakeRec.all.push(this); }
  start() { this.started = true; }
  stop() { this.onend?.(); }
  abort() { this.aborted = true; }
  /** The engine reports its results so far: each part is the words and whether the engine marked them final. */
  hear(...parts: [string, boolean][]) {
    const results = parts.map(([t, f]) => Object.assign([{ transcript: t }], { isFinal: f }));
    this.onresult?.({ resultIndex: 0, results } as never);
  }
  static get last(): FakeRec { return FakeRec.all[FakeRec.all.length - 1]; }
}

describe('turnPause', () => {
  it('gives a short phrase more time than a long one', () => {
    assert.equal(turnPause('well', false), 1700);
    assert.equal(turnPause('I had lunch', false), 1400);
    assert.equal(turnPause('I had a ham sandwich for lunch', false), 1200);
  });
  it('is short after the engine marked the words final', () => {
    assert.equal(turnPause('yes', true), 650);
  });
});

describe('listenLive', () => {
  let words: string[];
  let turns: string[];
  let problems: string[];
  let ear: LiveEar;

  beforeEach(() => {
    mock.timers.enable({ apis: ['setTimeout', 'Date'] });
    FakeRec.all = [];
    words = []; turns = []; problems = [];
    ear = listenLive({ onWords: (t) => words.push(t), onTurn: (t) => turns.push(t), onProblem: (w) => problems.push(w) }, FakeRec)!;
  });
  afterEach(() => { mock.timers.reset(); });

  it('stays closed until it is resumed, then listens in continuous mode', () => {
    assert.equal(FakeRec.all.length, 0);
    ear.resume();
    assert.equal(FakeRec.all.length, 1);
    assert.equal(FakeRec.last.started, true);
    assert.equal(FakeRec.last.continuous, true);
    assert.equal(FakeRec.last.interimResults, true);
  });

  it('shows the words as they come and ends the turn after a pause', () => {
    ear.resume();
    FakeRec.last.hear(['I had a ham sandwich for lunch', false]);
    assert.equal(words.at(-1), 'I had a ham sandwich for lunch');
    mock.timers.tick(1199);
    assert.deepEqual(turns, []);
    mock.timers.tick(2);
    assert.deepEqual(turns, ['I had a ham sandwich for lunch']);
    assert.equal(words.at(-1), '');
  });

  it('keeps the turn open while the person is still talking', () => {
    ear.resume();
    FakeRec.last.hear(['I had a ham sandwich', false]);
    mock.timers.tick(1000);
    FakeRec.last.hear(['I had a ham sandwich and a pear for lunch today', false]);
    mock.timers.tick(1000);
    assert.deepEqual(turns, []);
    mock.timers.tick(300);
    assert.deepEqual(turns, ['I had a ham sandwich and a pear for lunch today']);
  });

  it('joins phrases the engine marked final into one turn', () => {
    ear.resume();
    FakeRec.last.hear(['I had a sandwich', true]);
    mock.timers.tick(300);
    FakeRec.last.hear(['I had a sandwich', true], ['and a pear', false]);
    mock.timers.tick(1500);
    assert.deepEqual(turns, ['I had a sandwich and a pear']);
  });

  it('waits less after the engine marked the words final', () => {
    ear.resume();
    FakeRec.last.hear(['yes please that sounds great', true]);
    mock.timers.tick(640);
    assert.deepEqual(turns, []);
    mock.timers.tick(20);
    assert.deepEqual(turns, ['yes please that sounds great']);
  });

  it('closes the session after a turn, and starts a fresh one on resume', () => {
    ear.resume();
    FakeRec.last.hear(['good thanks for asking', true]);
    mock.timers.tick(700);
    assert.equal(turns.length, 1);
    assert.equal(FakeRec.all.length, 1);
    assert.equal(FakeRec.all[0].aborted, true);
    // No answer is heard while it is closed (Juno is talking).
    mock.timers.tick(5000);
    assert.equal(FakeRec.all.length, 1);
    ear.resume();
    assert.equal(FakeRec.all.length, 2);
    assert.equal(FakeRec.last.started, true);
  });

  it('ignores um and hmm, and keeps listening in the same session', () => {
    ear.resume();
    FakeRec.last.hear(['um', false]);
    mock.timers.tick(2000);
    assert.deepEqual(turns, []);
    assert.equal(FakeRec.all.length, 1);
    assert.equal(FakeRec.all[0].aborted, false);
    FakeRec.last.hear(['um', true], ['I had lunch today', false]);
    assert.equal(words.at(-1), 'I had lunch today');
    mock.timers.tick(1700);
    assert.deepEqual(turns, ['I had lunch today']);
  });

  it('pause closes the session, clears the captions and drops a turn in progress', () => {
    ear.resume();
    FakeRec.last.hear(['I was about to say', false]);
    ear.pause();
    assert.equal(FakeRec.all[0].aborted, true);
    assert.equal(words.at(-1), '');
    mock.timers.tick(5000);
    assert.deepEqual(turns, []);
  });

  it('starts a new session by itself when the browser ends one', () => {
    ear.resume();
    mock.timers.tick(8000);
    FakeRec.last.onend?.();
    mock.timers.tick(150);
    assert.equal(FakeRec.all.length, 2);
    assert.equal(FakeRec.last.started, true);
  });

  it('treats a session that ends with words as the turn (Android Chrome ends after each phrase)', () => {
    ear.resume();
    FakeRec.last.hear(['I am fine', true]);
    FakeRec.last.onend?.();
    assert.deepEqual(turns, ['I am fine']);
    mock.timers.tick(5000);
    assert.equal(FakeRec.all.length, 1);
  });

  it('reports a blocked microphone and does not try again', () => {
    ear.resume();
    FakeRec.last.onerror?.({ error: 'not-allowed' });
    assert.deepEqual(problems, ['denied']);
    ear.resume();
    assert.equal(FakeRec.all.length, 1);
  });

  it('ignores a quiet spell (no-speech) and keeps the call going', () => {
    ear.resume();
    mock.timers.tick(8000);
    FakeRec.last.onerror?.({ error: 'no-speech' });
    FakeRec.last.onend?.();
    mock.timers.tick(150);
    assert.deepEqual(problems, []);
    assert.equal(FakeRec.all.length, 2);
  });

  it('gives up after sessions that end at once, over and over', () => {
    ear.resume();
    for (let i = 0; i < 6; i += 1) {
      FakeRec.last.onend?.();
      mock.timers.tick(600);
    }
    assert.deepEqual(problems, ['error']);
  });

  it('stop hangs up for good', () => {
    ear.resume();
    ear.stop();
    ear.resume();
    assert.equal(FakeRec.all.length, 1);
    assert.equal(FakeRec.all[0].aborted, true);
    assert.deepEqual(problems, []);
  });

  it('returns null where the browser has no recognizer', () => {
    // No injected recognizer and no window: nothing can listen.
    assert.equal(listenLive({ onWords: () => {}, onTurn: () => {}, onProblem: () => {} }, undefined as never), null);
  });
});

describe('the voice', () => {
  const v = (name: string, lang = 'en-US', voiceURI = name) => ({ name, lang, voiceURI });
  it('ranks natural voices above robotic ones', () => {
    const mac = [v('Albert'), v('Samantha'), v('Fred'), v('Ava (Premium)'), v('Zoe (Enhanced)'), v('Google US English'), v('Bubbles'), v('Eddy (English (US))')];
    assert.deepEqual(rankVoices(mac).slice(0, 4).map((x) => x.name), ['Ava (Premium)', 'Zoe (Enhanced)', 'Google US English', 'Samantha']);
  });
  it('drops the novelty voices and every voice that is not English', () => {
    const names = rankVoices([v('Bad News'), v('Zarvox'), v('Thomas', 'fr-FR'), v('Moira', 'en-IE')]).map((x) => x.name);
    assert.deepEqual(names, ['Moira']);
  });
  it('prefers an Edge Natural voice and a woman\'s voice for Juno', () => {
    const edge = [v('Microsoft David - English (United States)'), v('Microsoft Guy Online (Natural) - English (United States)'), v('Microsoft Aria Online (Natural) - English (United States)')];
    assert.equal(rankVoices(edge)[0].name, 'Microsoft Aria Online (Natural) - English (United States)');
    assert.ok(voiceScore(v('Microsoft Zira Desktop - English (United States)')) < voiceScore(v('Google US English')));
  });
  it('splits a line into sentences', () => {
    assert.deepEqual(sentences('I am here. Take your time! Would you like to talk?'), ['I am here.', 'Take your time!', 'Would you like to talk?']);
    assert.deepEqual(sentences('No full stop'), ['No full stop']);
  });
});

describe('the natural voice', () => {
  it('keeps every clip under 90% so it never clips on the speakers', () => {
    const loud = level(new Float32Array([0.2, -1.02, 0.5]));
    assert.ok(Math.max(...Array.from(loud, Math.abs)) <= 0.9 + 1e-6);
    assert.ok(Math.abs(loud[0] / loud[2] - 0.4) < 1e-6); // the shape is kept
    assert.deepEqual(Array.from(level(new Float32Array([0.1, -0.3]))), Array.from(new Float32Array([0.1, -0.3])));
  });
});
