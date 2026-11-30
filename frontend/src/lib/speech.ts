// Speech for Juno: her voice (speechSynthesis) and the person's voice (SpeechRecognition).
// Both are the browser's own services. Chrome and Edge send what the person says to their speech service to turn it into
// text. CrimeRadar saves nothing. The person can always type instead.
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

const w = (): Window & { __junoSilent?: boolean; __junoEar?: RecognitionCtor; SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor } =>
  (typeof window === 'undefined' ? {} : window) as never;

const silent = () => {
  try { return w().__junoSilent === true || localStorage.getItem('crimeradar.silent') === '1'; } catch { return w().__junoSilent === true; }
};

/** The speech recognizer to use, or undefined where the browser has none (Firefox) or the page is silent. */
const ear = (): RecognitionCtor | undefined => w().__junoEar ?? (silent() ? undefined : w().SpeechRecognition || w().webkitSpeechRecognition);

export const canSpeak = () => typeof window !== 'undefined' && ('speechSynthesis' in window || silent());
export const canListen = () => typeof window !== 'undefined' && !!ear();

let chosen: SpeechSynthesisVoice | null = null;

/** The most natural English voice the browser has (Edge "Natural" voices, Google, Apple and Windows voices rank high). */
function pickVoice(): SpeechSynthesisVoice | null {
  if (chosen) return chosen;
  const voices = window.speechSynthesis.getVoices();
  if (!voices.length) return null;
  const score = (v: SpeechSynthesisVoice) => {
    let s = 0;
    if (/^en[-_]US/i.test(v.lang)) s += 4; else if (/^en/i.test(v.lang)) s += 2; else s -= 10;
    if (/natural|neural|online/i.test(v.name)) s += 5;
    if (/google/i.test(v.name)) s += 2;
    if (/aria|jenny|samantha|ava|allison|joanna|zira|libby|sonia|female/i.test(v.name)) s += 3;
    if (/\b(david|mark|guy|george|male)\b/i.test(v.name) && !/female/i.test(v.name)) s -= 1;
    return s;
  };
  chosen = [...voices].sort((a, b) => score(b) - score(a))[0] ?? null;
  return chosen;
}

export interface Speaking { cancel: () => void }

/** Say `text` out loud. `onEnd` runs when she is done (or when it is cancelled by a new call). `onWord` runs at each word. */
export function speak(text: string, o: { onStart?: () => void; onEnd: () => void; onWord?: () => void }): Speaking {
  let over = false;
  const finish = () => { if (!over) { over = true; o.onEnd(); } };
  if (silent() || !('speechSynthesis' in window)) {
    // No sound: a pretend speech of about the right length, so the robot still "talks".
    o.onStart?.();
    const t = window.setTimeout(finish, Math.min(5200, 500 + text.length * 38));
    return { cancel: () => { window.clearTimeout(t); over = true; } };
  }
  const synth = window.speechSynthesis;
  synth.cancel();
  const u = new SpeechSynthesisUtterance(text);
  const voice = pickVoice();
  if (voice) { u.voice = voice; u.lang = voice.lang; } else u.lang = 'en-US';
  u.rate = 0.96;
  u.pitch = 1.06;
  u.onstart = () => o.onStart?.();
  u.onboundary = () => o.onWord?.();
  u.onend = finish;
  u.onerror = finish;
  synth.speak(u);
  return { cancel: () => { over = true; synth.cancel(); } };
}

export function stopSpeaking() {
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) window.speechSynthesis.cancel();
}

// Some browsers load their voices late.
if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
  window.speechSynthesis.addEventListener?.('voiceschanged', () => { chosen = null; });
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
