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

import { kokoroSpeak, kokoroStatus, loadKokoro, naturalWanted, type KokoroSpeaking } from './kokoro.ts';

const w = (): Window & { __junoSilent?: boolean; __junoEar?: RecognitionCtor; SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor } =>
  (typeof window === 'undefined' ? {} : window) as never;

const silent = () => {
  try { return w().__junoSilent === true || localStorage.getItem('crimeradar.silent') === '1'; } catch { return w().__junoSilent === true; }
};

/** The speech recognizer to use, or undefined where the browser has none (Firefox) or the page is silent. */
const ear = (): RecognitionCtor | undefined => w().__junoEar ?? (silent() ? undefined : w().SpeechRecognition || w().webkitSpeechRecognition);

export const canSpeak = () => typeof window !== 'undefined' && ('speechSynthesis' in window || silent());
export const canListen = () => typeof window !== 'undefined' && !!ear();

// ---------- The voice: the most natural one the device has ----------
//
// Browsers mix a few very natural voices with many robotic ones. The best, by how they sound:
//   Apple "(Premium)" and "(Enhanced)" voices, Edge "Online (Natural)" voices, Google's network voices, Android's Google TTS.
// The worst are Apple's novelty and Eloquence voices (Albert, Bubbles, Fred, Grandma…), "compact" voices and eSpeak.
// Juno is a she, so a woman's voice ranks a little higher. The person can also pick a voice herself (saved in this browser).

export interface VoiceLike { name: string; lang: string; voiceURI?: string; localService?: boolean }

const NOVELTY = /\b(albert|bad news|bahh|bells|boing|bubbles|cellos|good news|jester|organ|superstar|trinoids|whisper|wobble|zarvox|junior|ralph|fred|kathy|grandma|grandpa|rocko|eddy|flo|reed|sandy|shelley|hysterical|deranged)\b/i;
const WOMAN = /\b(aria|jenny|michelle|ana|emma|ava|allison|samantha|susan|zoe|noelle|joanna|salli|kendra|kimberly|libby|sonia|maisie|natasha|karen|moira|tessa|serena|fiona|veena|female|zira|hazel|catherine|nicky|sara|nora)\b/i;
const MAN = /\b(guy|davis|christopher|eric|roger|steffan|andrew|brian|david|mark|alex|daniel|tom|evan|nathan|aaron|arthur|oliver|george|ryan|thomas|male)\b/i;

/** How natural a voice sounds, as a score: higher is better. Not English is never used. */
export function voiceScore(v: VoiceLike): number {
  const name = v.name;
  if (!/^en([-_]|$)/i.test(v.lang)) return -1000;
  let s = /^en[-_]US/i.test(v.lang) ? 40 : 25;
  if (NOVELTY.test(name) && !/\((enhanced|premium)\)/i.test(name)) s -= 200;
  if (/espeak/i.test(name)) s -= 100;
  if (/compact/i.test(name)) s -= 20;
  if (/\(premium\)/i.test(name)) s += 60;
  else if (/\bnatural\b/i.test(name)) s += 55;
  else if (/\bneural\b/i.test(name)) s += 50;
  else if (/\(enhanced\)/i.test(name)) s += 45;
  else if (/^google\b/i.test(name)) s += 35;
  else if (/-x-[a-z]{3}-(network|local)$/i.test(v.voiceURI ?? '') || /^english \(/i.test(name)) s += 30; // Android Google TTS
  else if (/\bonline\b/i.test(name)) s += 30;
  if (/\bdesktop\b/i.test(name)) s -= 5; // Windows' old voices
  if (WOMAN.test(name) || /^google us english$/i.test(name)) s += 8;
  else if (MAN.test(name)) s -= 6;
  return s;
}

/** English voices from the most to the least natural. */
export function rankVoices<V extends VoiceLike>(voices: readonly V[]): V[] {
  return voices.filter((v) => voiceScore(v) > -100).sort((a, b) => voiceScore(b) - voiceScore(a));
}

/** A score from which a voice sounds natural (a Premium, Enhanced, Natural or Google voice). */
const NATURAL = 70;
const CHOICE_KEY = 'crimeradar.juno.voiceuri';
const readChoice = () => { try { return localStorage.getItem(CHOICE_KEY); } catch { return null; } };

/** The voices to offer in a menu: the most natural first. */
export function voiceMenu(): { id: string; label: string; natural: boolean }[] {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return [];
  return rankVoices(window.speechSynthesis.getVoices()).slice(0, 12).map((v) => ({
    id: v.voiceURI,
    label: `${v.name.replace(/^Microsoft /, '').replace(/ Online \(Natural\)/, ' (Natural)')} · ${v.lang}`,
    natural: voiceScore(v) >= NATURAL,
  }));
}
/** The voice the person picked (its id), or '' for "the most natural one". */
export const voiceChoice = () => readChoice() ?? '';
export function setVoiceChoice(id: string) {
  try { if (id) localStorage.setItem(CHOICE_KEY, id); else localStorage.removeItem(CHOICE_KEY); } catch { /* private window */ }
  chosen = null;
}
/** Run `fn` when the browser's list of voices changes (some load late). Returns an unsubscribe function. */
export function onVoicesChanged(fn: () => void): () => void {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return () => undefined;
  window.speechSynthesis.addEventListener?.('voiceschanged', fn);
  return () => window.speechSynthesis.removeEventListener?.('voiceschanged', fn);
}

let chosen: SpeechSynthesisVoice | null = null;

function pickVoice(): SpeechSynthesisVoice | null {
  if (chosen) return chosen;
  const voices = window.speechSynthesis.getVoices();
  if (!voices.length) return null;
  const want = readChoice();
  chosen = (want && voices.find((v) => v.voiceURI === want)) || rankVoices(voices)[0] || null;
  return chosen;
}

/** Split a line into sentences: short utterances sound more natural and avoid Chrome cutting long ones off. */
export function sentences(text: string): string[] {
  const parts = text.match(/[^.!?]+(?:[.!?]+["')\]]*|$)/g)?.map((p) => p.trim()).filter(Boolean) ?? [];
  return parts.length ? parts : [text];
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
  stopSpeaking();
  const parts = sentences(text);
  // The natural voice (Kokoro) when it is wanted and ready; it starts loading the first time it is wanted.
  if (naturalWanted()) {
    if (kokoroStatus() === 'ready') {
      let fallback: Speaking | null = null;
      const k = kokoroSpeak(parts, {
        onStart: () => o.onStart?.(),
        onEnd: finish,
        onFail: (rest) => { if (!over) fallback = deviceSpeak(rest, { onStart: o.onStart, onWord: o.onWord, onEnd: finish }); },
      });
      current = k;
      return { cancel: () => { over = true; k.cancel(); fallback?.cancel(); } };
    }
    if (kokoroStatus() === 'off') void loadKokoro();
  }
  const d = deviceSpeak(parts, { onStart: o.onStart, onWord: o.onWord, onEnd: finish });
  return { cancel: () => { over = true; d.cancel(); } };
}

/** The device's own voice, one sentence at a time. */
function deviceSpeak(parts: string[], o: { onStart?: () => void; onEnd: () => void; onWord?: () => void }): Speaking {
  let over = false;
  const finish = () => { if (!over) { over = true; o.onEnd(); } };
  const synth = window.speechSynthesis;
  synth.cancel();
  const voice = pickVoice();
  const natural = !!voice && voiceScore(voice) >= NATURAL;
  let started = false;
  parts.forEach((part, i) => {
    const u = new SpeechSynthesisUtterance(part);
    if (voice) { u.voice = voice; u.lang = voice.lang; } else u.lang = 'en-US';
    // Natural voices sound best as they are; a robotic one is a touch slower, never pitched up.
    u.rate = natural ? 1 : 0.95;
    u.pitch = 1;
    u.onstart = () => { if (!started) { started = true; o.onStart?.(); } };
    u.onboundary = () => o.onWord?.();
    if (i === parts.length - 1) u.onend = finish;
    u.onerror = (e) => {
      const why = (e as SpeechSynthesisErrorEvent).error;
      if (why !== 'interrupted' && why !== 'canceled' && !over) { synth.cancel(); finish(); }
    };
    synth.speak(u);
  });
  return { cancel: () => { over = true; synth.cancel(); } };
}

/** The Kokoro line playing now, so stopSpeaking() can stop it too. */
let current: KokoroSpeaking | null = null;

export function stopSpeaking() {
  current?.cancel();
  current = null;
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
