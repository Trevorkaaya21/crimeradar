// Speech for Juno: her voice (Kokoro, made on this device, lib/kokoro.ts) and her ear (Whisper, on this device,
// lib/whisperEar.ts). Neither sends anything anywhere. Only where Whisper cannot run does the ear fall back to the
// browser's SpeechRecognition (Chrome and Edge send that speech to their maker's servers). The person can always type.
// Juno has one voice only, the natural one. Until it is ready (the first time, while it downloads), or on a device that
// cannot run it, she answers in writing: never in a robotic device voice.
// A page can mute everything with `window.__junoSilent = true` (tests do this): Juno then "speaks" for a short time
// without a sound, so the screen behaves the same, and the microphone is off. A test can put a fake ear in
// `window.__junoEar` (a SpeechRecognition look-alike): it is used even when the page is silent.

interface RecognitionEvent { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }
export interface Recognition {
  lang: string; interimResults: boolean; continuous: boolean; maxAlternatives: number;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void; stop: () => void; abort: () => void;
}
export type RecognitionCtor = new () => Recognition;

import { kokoroSpeak, kokoroStatus, kokoroSupported, loadKokoro, type KokoroSpeaking } from './kokoro.ts';
import { listenWhisper, whisperSupported } from './whisperEar.ts';

const w = (): Window & { __junoSilent?: boolean; __junoEar?: RecognitionCtor; SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor } =>
  (typeof window === 'undefined' ? {} : window) as never;

const silent = () => {
  try { return w().__junoSilent === true || localStorage.getItem('crimeradar.silent') === '1'; } catch { return w().__junoSilent === true; }
};

/** The speech recognizer to use, or undefined where the browser has none (Firefox) or the page is silent. */
const ear = (): RecognitionCtor | undefined => w().__junoEar ?? (silent() ? undefined : w().SpeechRecognition || w().webkitSpeechRecognition);

export const canSpeak = () => typeof window !== 'undefined' && (kokoroSupported() || silent());
/** Juno can hear: with her own on-device ear (Whisper), or, where that cannot run, the browser's recognizer. */
export const canListen = () => typeof window !== 'undefined' && (!!w().__junoEar || (!silent() && whisperSupported()) || !!ear());

// ---------- The voice ----------

/** Split a line into sentences: Kokoro makes one while the one before it plays, so long lines start quickly. */
export function sentences(text: string): string[] {
  const parts = text.match(/[^.!?]+(?:[.!?]+["')\]]*|$)/g)?.map((p) => p.trim()).filter(Boolean) ?? [];
  return parts.length ? parts : [text];
}

export interface Speaking { cancel: () => void }

/** The line playing now (one voice at a time), and how to tell its owner it is over if another line cuts it off. */
let current: { kokoro: KokoroSpeaking | null; cutOff: () => void } | null = null;

/**
 * Say `text` out loud in Juno's voice. `onEnd` runs when she is done, or when another line cuts this one off (so the
 * owner, a call for example, never waits for a line that will not finish). It does not run on the owner's own cancel.
 * When her voice is not ready yet (or cannot run here), nothing is heard and `onEnd` runs at once. `load: false` never
 * starts the voice download (the trip's spoken directions only speak when the voice is already there).
 */
export function speak(text: string, o: { onStart?: () => void; onEnd: () => void; onWord?: () => void; load?: boolean }): Speaking {
  let over = false;
  const finish = () => { if (!over) { over = true; if (current?.cutOff === finish) current = null; o.onEnd(); } };
  if (silent()) {
    // No sound: a pretend speech of about the right length, so the robot still "talks".
    o.onStart?.();
    const t = window.setTimeout(finish, Math.min(5200, 500 + text.length * 38));
    return { cancel: () => { window.clearTimeout(t); over = true; } };
  }
  // Another line is playing: stop it, and tell its owner it ended.
  const before = current;
  current = null;
  before?.kokoro?.cancel();
  before?.cutOff();
  const mine = { kokoro: null as KokoroSpeaking | null, cutOff: finish };
  current = mine;
  const go = () => {
    if (over) return;
    if (kokoroStatus() !== 'ready') { finish(); return; } // not ready or cannot run: she answers in writing
    mine.kokoro = kokoroSpeak(sentences(text), { onStart: () => o.onStart?.(), onEnd: finish, onFail: finish });
  };
  if (kokoroStatus() === 'ready') go();
  else if (kokoroStatus() === 'failed' || o.load === false) queueMicrotask(finish);
  else {
    // Starting up (a few seconds from the browser's cache): wait a little for her voice before answering in writing.
    const waited = new Promise((r) => window.setTimeout(r, VOICE_WAIT_MS));
    void Promise.race([loadKokoro(), waited]).then(go);
  }
  return { cancel: () => { over = true; mine.kokoro?.cancel(); if (current === mine) current = null; } };
}

/** How long a line waits for Juno's voice to finish starting before she answers in writing instead. */
const VOICE_WAIT_MS = 8000;

/** Stop whatever is playing (its owner is not told: the caller is the one who stops it). */
export function stopSpeaking() {
  const c = current;
  current = null;
  c?.kokoro?.cancel();
}

// ---------- The ear: listening like a phone call ----------

/** An open ear. It hears one turn at a time: the person speaks, pauses, and the turn is handed over. */
export interface LiveEar {
  /** Hear (again). A fresh listening session starts. */
  resume: () => void;
  /** Stop hearing for now, because Juno is talking or the person is muted. The call stays on. */
  pause: () => void;
  /** Hang up: stop for good. */
  stop: () => void;
}

export interface LiveOptions {
  /** The words heard so far in this turn, for live captions. Empty when nobody is speaking. */
  onWords: (text: string) => void;
  /** The person spoke and then paused: the turn is over. The ear is closed until `resume()` (Juno answers first). */
  onTurn: (text: string) => void;
  /** The microphone cannot be used. The ear is already stopped. */
  onProblem: (why: 'denied' | 'error') => void;
}

/** "Um" and "hmm" are not a turn. */
const FILLER = /^(u+h+m*|u+m+|h+m+|m+h*m+|e+r+m*|a+h+|o+h+)[.,!?\s]*$/i;

/**
 * How long a pause ends a turn, in milliseconds. A short phrase gets more time ("well..." is not the end of a thought).
 * After a result the speech engine has already marked final, the engine has waited too, so the wait is short.
 */
export function turnPause(text: string, engineSaidFinal: boolean): number {
  if (engineSaidFinal) return 650;
  const words = text.split(/\s+/).filter(Boolean).length;
  return words <= 2 ? 1700 : words <= 5 ? 1400 : 1200;
}

/**
 * Open the ear for a call. Returns null where the browser cannot hear. `Inject` is for tests: a fake recognizer.
 *
 * Why it is built this way:
 * - The recognizer runs in continuous mode and its interim words become live captions, so the person sees they are heard.
 * - The turn ends on a pause (`turnPause`), not on a button. Then the ear closes and the session is thrown away, so Juno
 *   never hears her own voice and no word is heard twice. The owner calls `resume()` when she has finished talking.
 * - Browsers end a session by themselves after some silence (and Android Chrome after every phrase). The ear starts a new
 *   one at once, so to the person it is one long call. A hot loop of instant failures ends in `onProblem('error')`.
 */
export function listenLive(o: LiveOptions, Inject?: RecognitionCtor): LiveEar | null {
  // Juno's own ear (Whisper on this device) hears in every browser, and the voice stays on the device. A recognizer given
  // by a test (or `window.__junoEar`) is used instead, and the browser's recognizer only where Whisper cannot run.
  if (!Inject && !w().__junoEar && !silent() && whisperSupported()) return listenWhisper(o);
  const Ctor = Inject ?? ear();
  if (!Ctor) return null;

  let active = false;     // the ear should be open
  let dead = false;       // hung up, or failed
  let rec: Recognition | null = null;
  let gen = 0;            // which session the callbacks belong to
  let said = '';          // finished phrases of this turn
  let partial = '';       // the phrase being spoken now
  let engineFinal = false;
  let consumed = 0;       // results of this session that belong to ignored turns (um, hmm)
  let seen = 0;           // results of this session so far
  let turnTimer: ReturnType<typeof setTimeout> | undefined;
  let restartTimer: ReturnType<typeof setTimeout> | undefined;
  let startedAt = 0;
  let quickEnds = 0;      // sessions in a row that ended at once with nothing heard
  let networkErrors = 0;

  const text = () => `${said} ${partial}`.replace(/\s+/g, ' ').trim();
  const clearTurn = () => { if (turnTimer !== undefined) { clearTimeout(turnTimer); turnTimer = undefined; } };
  const clearRestart = () => { if (restartTimer !== undefined) { clearTimeout(restartTimer); restartTimer = undefined; } };
  const wipe = () => { clearTurn(); said = ''; partial = ''; engineFinal = false; };
  /** Close the current session. Its callbacks are cut first, so nothing it says later counts. */
  const kill = () => {
    const r = rec;
    rec = null;
    gen += 1;
    if (!r) return;
    r.onresult = null; r.onerror = null; r.onend = null;
    try { r.abort(); } catch { /* already stopped */ }
  };
  const fail = (why: 'denied' | 'error') => {
    dead = true; active = false;
    clearRestart(); wipe(); kill();
    o.onWords('');
    o.onProblem(why);
  };

  const turnOver = () => {
    turnTimer = undefined;
    const t = text();
    if (!t) return;
    if (FILLER.test(t)) { consumed = seen; wipe(); o.onWords(''); return; }
    active = false;
    wipe(); kill();
    o.onWords('');
    o.onTurn(t);
  };

  const begin = () => {
    if (dead || !active || rec) return;
    const r = new Ctor();
    r.lang = 'en-US';
    r.interimResults = true;
    r.continuous = true;
    r.maxAlternatives = 1;
    consumed = 0; seen = 0; wipe();
    rec = r;
    const mine = gen;
    startedAt = Date.now();
    r.onresult = (e) => {
      if (mine !== gen) return;
      quickEnds = 0; networkErrors = 0;
      seen = e.results.length;
      let finals = '';
      let interim = '';
      for (let i = consumed; i < e.results.length; i += 1) {
        const res = e.results[i];
        if (res.isFinal) finals += `${res[0].transcript} `; else interim += res[0].transcript;
      }
      said = finals; partial = interim;
      engineFinal = !interim.trim() && !!finals.trim();
      const t = text();
      o.onWords(t);
      clearTurn();
      if (t) turnTimer = setTimeout(turnOver, turnPause(t, engineFinal));
    };
    r.onerror = (e) => {
      if (mine !== gen) return;
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') fail('denied');
      else if (e.error === 'audio-capture') fail('error');
      else if (e.error === 'network') { networkErrors += 1; if (networkErrors >= 3) fail('error'); }
      // 'no-speech' and 'aborted' are normal: the session ends and a new one starts.
    };
    r.onend = () => {
      if (mine !== gen) return;
      rec = null; gen += 1;
      // The session ended with words not yet handed over (Android Chrome ends after each phrase): that is the turn.
      if (text()) { clearTurn(); turnOver(); }
      if (!active || dead) return;
      const quick = Date.now() - startedAt < 700;
      quickEnds = quick ? quickEnds + 1 : 0;
      if (quickEnds >= 6) { fail('error'); return; }
      clearRestart();
      restartTimer = setTimeout(begin, quick ? 600 : 150);
    };
    try { r.start(); } catch { rec = null; fail('error'); }
  };

  return {
    resume: () => { if (dead) return; active = true; clearRestart(); begin(); },
    pause: () => { active = false; clearRestart(); wipe(); kill(); o.onWords(''); },
    stop: () => { dead = true; active = false; clearRestart(); wipe(); kill(); },
  };
}
