// Juno's conversation on the screen: the words come from lib/companion.ts, the voice and the ear from lib/speech.ts.
// The hook owns the timing. There are two ways to talk:
//   - Typing (with or without her voice): she thinks for a moment, answers, and waits.
//   - A call: the microphone stays open like a phone call. She hears you while you speak, answers when you pause, and
//     listens again when she is done. While she talks the ear is closed, so she does not hear herself. Tap her to interrupt.
// The hook lives in App, so the talk is kept while the person looks at another screen. A call keeps going on other
// screens; a typed talk waits. Both stop while an "Are you OK?" prompt is on the screen.

import { useEffect, useRef, useState } from 'react';
import { seattleClock } from '../../lib/clock';
import { BREATHING, nudge, reply, sayBye, startChat, type CompanionState, type Mood, type Reply } from '../../lib/companion';
import { primeAudio } from '../../lib/kokoro';
import { canListen, canSpeak, listenLive, speak, stopSpeaking, type LiveEar, type Speaking } from '../../lib/speech';
import type { JunoUi } from './JunoAvatar';

export type { JunoUi };
export interface Line { id: number; who: 'juno' | 'you'; text: string }

const PREF_KEY = 'crimeradar.juno.v1';
interface Prefs {
  /** Juno speaks out loud. */
  voice: boolean;
  /** Juno starts talking when a walk starts. */
  auto: boolean;
}
function loadPrefs(): Prefs {
  try {
    const j = JSON.parse(localStorage.getItem(PREF_KEY) ?? 'null') as Partial<Prefs> | null;
    return { voice: j?.voice !== false, auto: j?.auto !== false };
  } catch { return { voice: true, auto: true }; }
}
function savePrefs(p: Prefs) {
  try { localStorage.setItem(PREF_KEY, JSON.stringify(p)); } catch { /* private window */ }
}

const YES = /^\s*(y(es|eah|ep|up)?|sure|ok(ay)?|please|let'?s (do it|try)|go ahead)\b/i;
const BREATH_ROUNDS = 3;
/** How long nobody speaks before Juno says a soft line: longer when typing, shorter on a call. */
const QUIET_TYPED_MS = 26000;
const QUIET_CALL_MS = 15000;
const NO_EAR = 'This browser cannot hear me. You can type to me instead.';

/** One step of the breathing exercise: the words, what the circle does (grow, stay, shrink) and for how long. */
export interface Breath { cue: string; kind: 'in' | 'hold' | 'out'; big: boolean; round: number; rounds: number; seconds: number }
const STEP_KIND: Breath['kind'][] = ['in', 'hold', 'out', 'hold'];

export interface Juno {
  open: boolean;
  lines: Line[];
  ui: JunoUi;
  mood: Mood;
  chips: string[];
  /** Show the Help button: the last talk had a danger or a self-harm sign. */
  helpHint: boolean;
  /** Show "Breathe with Juno". */
  offerBreathing: boolean;
  breath: Breath | null;
  waving: boolean;
  /** The words heard so far while the person speaks on a call (live captions). */
  interim: string;
  notice: string | null;
  prefs: Prefs;
  /** A call is on: the ear is open (unless muted). */
  callOn: boolean;
  /** On a call, but the person muted themselves. */
  muted: boolean;
  /** When the call began (ms since 1970), for the timer on the screen. */
  callAt: number | null;
  canListen: boolean;
  canSpeak: boolean;
  start: () => void;
  autoStart: () => void;
  finish: () => void;
  end: () => void;
  send: (text: string) => void;
  startCall: () => void;
  hangUp: () => void;
  toggleMute: () => void;
  /** Tap on Juno while she talks: she stops and listens. */
  hush: () => void;
  setVoice: (on: boolean) => void;
  setAuto: (on: boolean) => void;
  breathe: () => void;
  stopBreathing: () => void;
}

/**
 * `paused`: an "Are you OK?" prompt is on the screen, so Juno is silent and the ear is closed.
 * `away`: another screen is open. A typed talk waits; a call keeps going.
 */
export function useCompanion({ paused, away }: { paused: boolean; away: boolean }): Juno {
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [ui, setUi] = useState<JunoUi>('idle');
  const [mood, setMood] = useState<Mood>('calm');
  const [chips, setChips] = useState<string[]>([]);
  const [helpHint, setHelpHint] = useState(false);
  const [offerBreathing, setOfferBreathing] = useState(false);
  const [breath, setBreath] = useState<Breath | null>(null);
  const [waving, setWaving] = useState(false);
  const [interim, setInterim] = useState('');
  const [notice, setNotice] = useState<string | null>(null);
  const [prefs, setPrefsState] = useState<Prefs>(loadPrefs);
  const [callOn, setCallOn] = useState(false);
  const [muted, setMuted] = useState(false);
  const [callAt, setCallAt] = useState<number | null>(null);

  // What the timers and the speech callbacks need to read: always the latest values.
  const talk = useRef<CompanionState | null>(null);
  const seq = useRef(0);
  const timers = useRef<number[]>([]);
  const quiet = useRef(0);
  const voice = useRef<Speaking | null>(null);
  /** What to do when she finishes her line. A tap on her calls it at once. */
  const afterTalk = useRef<(() => void) | null>(null);
  const ear = useRef<LiveEar | null>(null);
  const live = useRef({ open: false, hold: false, call: false, muted: false, breathing: false, voice: prefs.voice });
  const hold = paused || (away && !callOn);
  live.current.hold = hold;
  live.current.voice = prefs.voice;

  /** A typed reply still being "thought about": kept so a screen change does not lose it. */
  const pendingReply = useRef<Reply | null>(null);
  const later = (ms: number, fn: () => void) => { timers.current.push(window.setTimeout(fn, ms)); };
  const clearTimers = () => { timers.current.forEach((t) => window.clearTimeout(t)); timers.current = []; pendingReply.current = null; };
  const disarmQuiet = () => { window.clearTimeout(quiet.current); quiet.current = 0; };
  const stopVoice = () => { afterTalk.current = null; voice.current?.cancel(); voice.current = null; stopSpeaking(); };
  const pauseEar = () => { ear.current?.pause(); setInterim(''); };
  const hangEar = () => { ear.current?.stop(); ear.current = null; setInterim(''); };
  const stopAll = () => { clearTimers(); disarmQuiet(); stopVoice(); hangEar(); live.current.breathing = false; setBreath(null); setUi('idle'); };
  const callOff = () => { live.current.call = false; live.current.muted = false; setCallOn(false); setMuted(false); setCallAt(null); };

  const addLine = (who: Line['who'], text: string) => setLines((l) => [...l, { id: ++seq.current, who, text }].slice(-40));

  /** Say a line out loud (when the voice is on), then call `done`. */
  const talkOut = (text: string, done: () => void) => {
    if (!live.current.voice || live.current.hold || !canSpeak()) { setUi('idle'); done(); return; }
    setUi('speaking');
    afterTalk.current = done;
    voice.current = speak(text, { onEnd: () => { voice.current = null; afterTalk.current = null; setUi('idle'); done(); } });
  };

  /** After a long quiet spell Juno says a soft line. `nudge` stops after two, so she never nags. */
  const armQuiet = () => {
    disarmQuiet();
    quiet.current = window.setTimeout(() => {
      quiet.current = 0;
      const l = live.current;
      if (!l.open || l.hold || l.muted || !talk.current) return;
      const r = nudge(talk.current);
      if (r) say(r);
    }, live.current.call ? QUIET_CALL_MS : QUIET_TYPED_MS);
  };

  /** A call is on: end it (the person, a problem with the microphone, or the end of the walk). */
  const hangUpCall = (why: string | null) => {
    callOff();
    hangEar();
    disarmQuiet();
    setUi((u) => (u === 'listening' ? 'idle' : u));
    setNotice(why);
    if (live.current.open && talk.current && !live.current.hold) armQuiet();
  };

  /** On a call: open the ear. It waits while Juno talks or thinks, and while the person is muted (she opens it when she is done). */
  const hearNow = () => {
    const l = live.current;
    if (!l.call || l.muted || !l.open || l.hold || l.breathing || voice.current) return;
    if (!ear.current) {
      ear.current = listenLive({
        onWords: (t) => { setInterim(t); if (t) disarmQuiet(); },
        onTurn: (t) => { setInterim(''); send(t); },
        onProblem: (why) => {
          ear.current = null;
          hangUpCall(why === 'denied'
            ? 'The microphone is blocked, so I cannot hear you. You can type to me instead.'
            : 'I could not hear you just now. You can type to me instead.');
        },
      });
      if (!ear.current) { hangUpCall(NO_EAR); return; }
    }
    setNotice(null);
    setUi('listening');
    ear.current.resume();
    armQuiet();
  };

  /** Her line is done: on a call she listens, otherwise she waits for the person. */
  const afterSay = () => { if (live.current.call) hearNow(); else armQuiet(); };

  /** Show Juno's reply, speak it, then listen (on a call) or wait for the person. */
  const say = (r: Reply, userText = '') => {
    talk.current = r.state;
    pauseEar();
    disarmQuiet();
    setMood(r.mood);
    setChips(r.chips);
    setHelpHint((h) => (r.action === 'help' ? true : r.mood === 'calm' ? false : h));
    setOfferBreathing((o) => (r.action === 'breathe' ? true : r.mood === 'calm' ? false : o));
    addLine('juno', r.text);
    talkOut(r.text, () => {
      if (r.action === 'end') {
        // Leave the goodbye on the screen for a moment, then close the talk.
        later(1400, () => { setOpen(false); live.current.open = false; stopAll(); callOff(); talk.current = null; });
        return;
      }
      if (r.action === 'breathe' && YES.test(userText)) { breathe(); return; }
      afterSay();
    });
  };

  const begin = () => {
    const r = startChat({ hour: seattleClock().hour });
    setLines([]);
    setHelpHint(false);
    setOfferBreathing(false);
    setMood('calm');
    setUi('thinking');
    setWaving(true);
    later(2600, () => setWaving(false));
    later(650, () => say(r));
    talk.current = r.state;
  };

  const start = () => {
    primeAudio(); // a tap: browsers let the natural voice play from now on
    setOpen(true);
    live.current.open = true;
    if (!talk.current) begin();
  };

  const send = (text: string) => {
    const clean = text.trim();
    if (!clean) return;
    if (!live.current.open) { setOpen(true); live.current.open = true; }
    if (!talk.current) { talk.current = startChat({ hour: seattleClock().hour }).state; }
    clearTimers();
    disarmQuiet();
    stopVoice();
    pauseEar();
    addLine('you', clean);
    setChips([]);
    setNotice(null);
    setUi('thinking');
    const r = reply(talk.current, clean);
    pendingReply.current = r;
    // On a call she answers quickly, like a person on the phone; when typing she takes a moment.
    const wait = live.current.call ? Math.min(900, 300 + r.text.length * 3) : Math.min(1500, 450 + r.text.length * 6);
    later(wait, () => { pendingReply.current = null; say(r, clean); });
  };

  /** Start a call. A closed talk opens first: Juno says hello, then she listens. */
  const startCall = () => {
    primeAudio();
    if (live.current.call) return;
    if (!canListen()) { setNotice(NO_EAR); return; }
    live.current.call = true;
    live.current.muted = false;
    setCallOn(true);
    setMuted(false);
    setCallAt(Date.now());
    setNotice(null);
    if (!live.current.open) { start(); return; }
    if (!live.current.breathing) { clearTimers(); stopVoice(); }
    disarmQuiet();
    if (!live.current.hold) hearNow();
  };

  /** The person ends the call. The talk stays open for typing. */
  const hangUp = () => {
    if (!live.current.breathing) stopVoice();
    hangUpCall('The call has ended. You can type to me, or tap Call to talk again.');
  };

  const toggleMute = () => {
    if (!live.current.call) return;
    const next = !live.current.muted;
    live.current.muted = next;
    setMuted(next);
    if (next) {
      pauseEar();
      disarmQuiet();
      setUi((u) => (u === 'listening' ? 'idle' : u));
    } else hearNow();
  };

  /** A tap on Juno while she talks: she stops, and carries on as if she had finished (she listens, or waits). */
  const hush = () => {
    if (!voice.current) return;
    const carryOn = afterTalk.current;
    stopVoice();
    setUi('idle');
    carryOn?.();
  };

  const setVoice = (on: boolean) => {
    const next = { ...prefs, voice: on };
    setPrefsState(next);
    savePrefs(next);
    live.current.voice = on;
    if (!on) { stopVoice(); setUi((u) => (u === 'speaking' ? 'idle' : u)); }
  };
  const setAuto = (on: boolean) => { const next = { ...prefs, auto: on }; setPrefsState(next); savePrefs(next); };

  /** One minute of box breathing with Juno: in, hold, out, hold, three times. */
  const breathe = () => {
    clearTimers();
    disarmQuiet();
    stopVoice();
    pauseEar();
    live.current.breathing = true;
    setOfferBreathing(false);
    setUi('breathing');
    let round = 0;
    let step = 0;
    const run = () => {
      const cue = BREATHING[step];
      setBreath({ cue: cue.say, kind: STEP_KIND[step] ?? 'hold', big: step < 2, round: round + 1, rounds: BREATH_ROUNDS, seconds: cue.seconds });
      if (live.current.voice && !live.current.hold && canSpeak()) voice.current = speak(cue.say, { onEnd: () => { voice.current = null; } });
      later(cue.seconds * 1000, () => {
        step += 1;
        if (step >= BREATHING.length) { step = 0; round += 1; }
        if (round >= BREATH_ROUNDS) {
          live.current.breathing = false;
          setBreath(null);
          setUi('idle');
          if (talk.current) say({ text: 'Nice work. How do you feel now?', state: talk.current, mood: 'calm', action: null, chips: ['Calmer', 'Still tense'] });
        } else run();
      });
    };
    run();
  };
  const stopBreathing = () => {
    clearTimers();
    stopVoice();
    live.current.breathing = false;
    setBreath(null);
    setUi('idle');
    afterSay();
  };

  /** The person ends the talk: a warm goodbye, then the chat closes. */
  const end = () => {
    if (!talk.current) { setOpen(false); live.current.open = false; return; }
    clearTimers();
    disarmQuiet();
    stopVoice();
    hangEar();
    live.current.breathing = false;
    setBreath(null);
    callOff();
    say(sayBye(talk.current));
  };

  /** A walk started: Juno begins the talk if the person wants that. The microphone stays off until the person taps Call. */
  const autoStart = () => { if (prefs.auto && !live.current.open) start(); };

  /** The walk is over: a goodbye if a talk is open. */
  const finish = () => { if (live.current.open) end(); };

  // A check-in prompt (or a typed talk on another screen): stop the voice and the ear. When it is over, a call listens again.
  useEffect(() => {
    if (hold) {
      // A reply that was about to show is kept as text (it used to vanish when the screen changed while she was thinking).
      const r = pendingReply.current;
      pendingReply.current = null;
      if (r) { talk.current = r.state; setMood(r.mood); setChips(r.chips); addLine('juno', r.text); }
      clearTimers(); disarmQuiet(); stopVoice(); pauseEar(); live.current.breathing = false; setBreath(null); setUi('idle'); return; }
    if (live.current.open && live.current.call) hearNow();
    else if (live.current.open && talk.current) armQuiet();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hold]);

  // A hidden page (another tab, a locked phone) cannot listen: close the ear, and open it again when the page is back.
  useEffect(() => {
    const onVisible = () => {
      if (document.hidden) { pauseEar(); return; }
      if (live.current.call && live.current.open && !live.current.hold) hearNow();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => () => { clearTimers(); disarmQuiet(); stopVoice(); hangEar(); }, []);

  return {
    open, lines, ui, mood, chips, helpHint, offerBreathing, breath, waving, interim, notice, prefs, callOn, muted, callAt,
    canListen: canListen(), canSpeak: canSpeak(),
    start, autoStart, finish, end, send, startCall, hangUp, toggleMute, hush, setVoice, setAuto, breathe, stopBreathing,
  };
}
