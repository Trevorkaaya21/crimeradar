// Walk with me for the whole app: the walk state, the clock, the phone's location, sounds and the practice walk.
// The rules are in lib/walk.ts. This hook only connects them to the clock, the phone and the screen.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alarm, buzz } from '../lib/alarm';
import { DEMO_START, distM, type LatLng } from '../lib/geo';
import {
  clearWalkSession, loadContacts, loadWalkPrefs, loadWalkSession, saveContacts, saveWalkPrefs, saveWalkSession,
  type Contact, type WalkDest, type WalkPrefs,
} from '../lib/storage';
import {
  IDLE, alertText, isRunning, matchWord, safeText, startText, walkStep,
  type AlertCause, type EndReason, type Fix, type WalkEvent, type WalkRules, type WalkState, type WordResult,
} from '../lib/walk';

const MOVE_M = 20; // a move this big counts as walking
const ARRIVE_M = 50; // this close to the destination counts as arrived
const FUZZY_M = 80; // a location this fuzzy is not used to judge movement

/** The practice walk checks in every 2 minutes and has two words you can try. Nothing real is ever sent. */
export const PRACTICE_RULES: WalkRules = { intervalSec: 120, countdownSec: 15, stoppedSec: 0, checkWord: 'sunshine', duressWord: 'pineapple' };
export const PRACTICE_PEOPLE: Contact[] = [
  { id: 'practice-mom', name: 'Mom (practice)', phone: '5550100' },
  { id: 'practice-friend', name: 'Best friend (practice)', phone: '5550101' },
];

export function rulesFor(practice: boolean, prefs: WalkPrefs): WalkRules {
  if (practice) return PRACTICE_RULES;
  // Secret words need hands-free listening, which comes with the phone app: a real walk has none.
  return { intervalSec: prefs.intervalMin * 60, countdownSec: 15, stoppedSec: prefs.stoppedMin * 60, checkWord: '', duressWord: '' };
}

export interface StepView { key: string; label: string; status: 'wait' | 'doing' | 'done' }

function practiceSteps(cause: AlertCause): StepView[] {
  const [a, b] = PRACTICE_PEOPLE;
  const labels = cause === 'duress'
    ? [`Quietly texting ${a.name}`, `Quietly texting ${b.name}`]
    : [`Texting ${a.name} your map link`, `Calling ${a.name}`, `Texting ${b.name} your map link`, `Calling ${b.name}`];
  return labels.map((label, i) => ({ key: `step-${i}`, label, status: i === 0 ? 'doing' : 'wait' }));
}

const clock = (ms: number) => new Date(ms).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });

export interface Walk {
  state: WalkState;
  now: number;
  practice: boolean;
  dest: WalkDest | null;
  rules: WalkRules;
  prefs: WalkPrefs;
  setPrefs: (p: WalkPrefs) => void;
  contacts: Contact[];
  setContacts: (list: Contact[]) => void;
  /** Who is told: the practice people, or the person's own contacts. */
  people: Contact[];
  fix: Fix | null;
  tracking: 'unknown' | 'on' | 'off';
  /** Practice only: what the full version would do, one step at a time. */
  steps: StepView[];
  texts: { alert: string | null; start: string; safe: string };
  alarmOn: boolean;
  start: (o: { practice: boolean; dest: WalkDest | null }) => void;
  ok: () => void;
  word: (text: string) => WordResult;
  sos: () => void;
  cancelAlert: () => void;
  end: (reason?: EndReason) => void;
  askNow: () => void;
  reset: () => void;
  alarmOff: () => void;
}

export function useWalk({ onFix }: { onFix: (p: LatLng & { accuracyM?: number; practice: boolean }) => void }): Walk {
  const [saved] = useState(loadWalkSession);
  const [state, setState] = useState<WalkState>(() => saved?.state ?? IDLE);
  const [practice, setPractice] = useState(() => saved?.practice ?? false);
  const [dest, setDest] = useState<WalkDest | null>(() => saved?.dest ?? null);
  const [fix, setFix] = useState<Fix | null>(() => saved?.fix ?? null);
  const [prefs, setPrefsState] = useState(loadWalkPrefs);
  const [contacts, setContactsState] = useState(loadContacts);
  const [now, setNow] = useState(() => Date.now());
  const [tracking, setTracking] = useState<'unknown' | 'on' | 'off'>('unknown');
  const [steps, setSteps] = useState<StepView[]>([]);
  const [muted, setMuted] = useState(false);
  const [alarm] = useState(() => new Alarm());

  const rules = useMemo(() => rulesFor(practice, prefs), [practice, prefs]);
  // Event handlers read the newest values from refs, so they never use stale rules.
  const rulesRef = useRef(rules);
  const destRef = useRef(dest);
  const stateRef = useRef(state);
  const onFixRef = useRef(onFix);
  useEffect(() => {
    rulesRef.current = rules;
    destRef.current = dest;
    stateRef.current = state;
    onFixRef.current = onFix;
  });

  const send = useCallback((ev: WalkEvent) => setState((s) => walkStep(s, ev, rulesRef.current)), []);
  const running = isRunning(state);

  // The clock: once a second while a walk runs, and at once when the screen comes back (phones pause timers).
  useEffect(() => {
    if (!running) return;
    const tick = () => { const at = Date.now(); setNow(at); send({ type: 'tick', at }); };
    tick();
    const id = window.setInterval(tick, 1000);
    const visible = () => { if (document.visibilityState === 'visible') tick(); };
    document.addEventListener('visibilitychange', visible);
    return () => { window.clearInterval(id); document.removeEventListener('visibilitychange', visible); };
  }, [running, send]);

  // A walk in progress survives a page reload.
  useEffect(() => {
    if (isRunning(state)) saveWalkSession({ state, practice, dest, fix });
    else clearWalkSession();
  }, [state, practice, dest, fix]);

  // Sounds: a soft chime while asking, a siren while an alert shows. A silent alert makes no sound.
  const alertId = state.alert?.id;
  const alertCause = state.alert?.cause;
  const alertSilent = state.alert?.silent ?? false;
  useEffect(() => {
    if (state.phase === 'asking') {
      alarm.chime();
      buzz([300, 150, 300]);
      return () => alarm.stop();
    }
    if (state.phase === 'alerting' && alertId !== undefined && !alertSilent && !muted && (practice || prefs.alarm)) {
      alarm.siren(!practice);
      buzz([600, 200, 600, 200, 600]);
      return () => alarm.stop();
    }
  }, [state.phase, alertId, alertSilent, muted, practice, prefs.alarm, alarm]);

  // Practice walk: show what the full version would do for each new alert, one step at a time.
  useEffect(() => {
    setMuted(false);
    if (alertId === undefined || alertCause === undefined || !practice) { setSteps([]); return; }
    const list = practiceSteps(alertCause);
    setSteps(list);
    const timers = list.map((_, i) => window.setTimeout(() => {
      setSteps((cur) => cur.map((s, j) => (j === i ? { ...s, status: 'done' } : j === i + 1 ? { ...s, status: 'doing' } : s)));
    }, 1500 * (i + 1)));
    return () => timers.forEach((t) => window.clearTimeout(t));
  }, [alertId, alertCause, practice]);

  // Location: a real walk watches the phone. The practice walk uses a fixed demo spot.
  useEffect(() => {
    if (!running) { setTracking('unknown'); return; }
    if (practice) {
      const f: Fix = { lat: DEMO_START.lat, lng: DEMO_START.lng, at: Date.now() };
      setFix(f);
      setTracking('on');
      onFixRef.current({ lat: f.lat, lng: f.lng, practice: true });
      return;
    }
    if (!('geolocation' in navigator)) { setTracking('off'); return; }
    let lastMove: LatLng | null = null;
    const id = navigator.geolocation.watchPosition(
      (p) => {
        const here = { lat: p.coords.latitude, lng: p.coords.longitude };
        const at = Date.now();
        setFix({ ...here, at });
        setTracking('on');
        onFixRef.current({ ...here, accuracyM: p.coords.accuracy, practice: false });
        if (p.coords.accuracy > FUZZY_M) return;
        if (!lastMove || distM(lastMove, here) >= MOVE_M) { lastMove = here; send({ type: 'moved', at }); }
        const d = destRef.current;
        // Arriving ends a calm walk only: it never silences a check-in that is waiting or an alert that is sounding.
        if (d && distM(here, d) <= ARRIVE_M && stateRef.current.phase === 'active') send({ type: 'end', at, reason: 'arrived' });
      },
      (err) => {
        // Only a refusal turns tracking off. A timeout (a still phone may report nothing for a while) or a moment
        // without a fix keeps the "stopped moving" check working.
        if (err.code !== 1) return;
        setTracking('off'); send({ type: 'untracked', at: Date.now() });
      },
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 30000 },
    );
    return () => navigator.geolocation.clearWatch(id);
  }, [running, practice, send]);

  // A walk restored after a reload: browsers only allow sound after a tap, so the first tap or key press anywhere
  // unlocks the check-in chime and the alarm (they were silent until the person started a new walk).
  useEffect(() => {
    if (!running) return;
    const unlock = () => { alarm.prime(); };
    window.addEventListener('pointerdown', unlock, { once: true, capture: true });
    window.addEventListener('keydown', unlock, { once: true, capture: true });
    return () => {
      window.removeEventListener('pointerdown', unlock, { capture: true });
      window.removeEventListener('keydown', unlock, { capture: true });
    };
  }, [running, alarm]);

  // Keep the screen on during a walk, so the check-in prompt and the sound are not missed.
  useEffect(() => {
    if (!running) return;
    let lock: WakeLockSentinel | null = null;
    let cancelled = false;
    const get = async () => {
      try {
        lock = (await navigator.wakeLock?.request('screen')) ?? null;
        if (cancelled) void lock?.release();
      } catch { /* optional: not every browser allows it */ }
    };
    void get();
    const visible = () => { if (document.visibilityState === 'visible') void get(); };
    document.addEventListener('visibilitychange', visible);
    return () => { cancelled = true; document.removeEventListener('visibilitychange', visible); void lock?.release(); };
  }, [running]);

  const start = useCallback((o: { practice: boolean; dest: WalkDest | null }) => {
    alarm.prime();
    const at = Date.now();
    rulesRef.current = rulesFor(o.practice, prefs);
    setPractice(o.practice);
    setDest(o.dest);
    setFix(null);
    setSteps([]);
    setTracking('unknown');
    setNow(at);
    const canTrack = !o.practice && 'geolocation' in navigator;
    setState((s) => walkStep(s, { type: 'start', at, tracking: canTrack }, rulesRef.current));
  }, [alarm, prefs]);

  const sos = useCallback(() => {
    alarm.prime();
    // Help is real, always: it uses the person's own people, even in the middle of a practice walk.
    rulesRef.current = rulesFor(false, prefs);
    setPractice(false);
    if (!isRunning(stateRef.current)) setDest(null);
    send({ type: 'sos', at: Date.now() });
  }, [alarm, prefs, send]);

  const word = useCallback((text: string): WordResult => {
    const result = matchWord(rulesRef.current, text);
    if (result !== 'none') send({ type: 'word', at: Date.now(), text });
    return result;
  }, [send]);

  const setPrefs = useCallback((p: WalkPrefs) => { setPrefsState(p); saveWalkPrefs(p); }, []);
  const setContacts = useCallback((list: Contact[]) => { setContactsState(list); saveContacts(list); }, []);
  const people = practice ? PRACTICE_PEOPLE : contacts;

  const texts = useMemo(() => {
    const a = state.alert;
    return {
      alert: a ? alertText(a, fix, clock(a.at), fix ? clock(fix.at) : undefined) : null,
      start: startText(dest?.name ?? null, prefs.intervalMin, fix, clock(state.startedAt ?? Date.now())),
      safe: safeText(clock(state.endedAt ?? Date.now())),
    };
  }, [state.alert, state.startedAt, state.endedAt, fix, dest, prefs.intervalMin]);

  return {
    state, now, practice, dest, rules, prefs, setPrefs, contacts, setContacts, people, fix, tracking, steps, texts,
    alarmOn: !muted && (practice || prefs.alarm),
    start,
    ok: () => send({ type: 'ok', at: Date.now() }),
    word,
    sos,
    cancelAlert: () => send({ type: 'cancelAlert', at: Date.now() }),
    end: (reason = 'stopped') => send({ type: 'end', at: Date.now(), reason }),
    askNow: () => send({ type: 'ask', at: Date.now() }),
    reset: () => { setPractice(false); send({ type: 'reset' }); },
    alarmOff: () => { setMuted(true); alarm.stop(); },
  };
}
