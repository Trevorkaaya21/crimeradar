// Walk with me: the rules that decide when CrimeRadar asks "Are you OK?" and when it raises an alert.
//
// These are plain functions with no imports, so the same code runs in the browser and in `node --test`.
// The AI companion (a later step) never decides any of this. Timers, words and buttons do.
//
//   active --(time to check in, or stopped too long)--> asking --(no answer in time)--> alerting
//   asking --(I'm OK)--> active          alerting --(it was a mistake)--> active
//   any --(end)--> done                  secret help word --> a silent alert, and the screen looks normal

export type Phase = 'idle' | 'active' | 'asking' | 'alerting' | 'done';
export type AskWhy = 'timer' | 'stopped' | 'manual';
export type AlertCause = 'no_answer' | 'duress' | 'sos';
export type EndReason = 'arrived' | 'stopped' | 'cancelled';

export interface WalkRules {
  /** Seconds between check-ins. */
  intervalSec: number;
  /** Seconds the person has to answer "Are you OK?". */
  countdownSec: number;
  /** Ask when the phone has not moved for this long (0 = off). */
  stoppedSec: number;
  /** Words typed at the prompt (practice walk only; '' = none). */
  checkWord: string;
  duressWord: string;
}

export interface WalkAlert {
  id: number;
  cause: AlertCause;
  why: AskWhy | null;
  at: number;
  /** A silent alert (secret help word): nothing changes on the screen. */
  silent: boolean;
}

export interface WalkState {
  phase: Phase;
  /** True when the check-in or alert belongs to a walk (false for a stand-alone SOS). */
  walking: boolean;
  startedAt: number | null;
  endedAt: number | null;
  endReason: EndReason | null;
  nextCheckAt: number | null;
  askUntil: number | null;
  askWhy: AskWhy | null;
  /** Last time the phone moved. null = movement is not tracked. */
  lastMoveAt: number | null;
  checkIns: number;
  alert: WalkAlert | null;
}

export const IDLE: WalkState = {
  phase: 'idle', walking: false, startedAt: null, endedAt: null, endReason: null,
  nextCheckAt: null, askUntil: null, askWhy: null, lastMoveAt: null, checkIns: 0, alert: null,
};

export type WalkEvent =
  | { type: 'start'; at: number; tracking: boolean }
  | { type: 'tick'; at: number }
  | { type: 'moved'; at: number }
  | { type: 'untracked'; at: number }
  | { type: 'ok'; at: number }
  | { type: 'word'; at: number; text: string }
  | { type: 'ask'; at: number }
  | { type: 'sos'; at: number }
  | { type: 'cancelAlert'; at: number }
  | { type: 'end'; at: number; reason: EndReason }
  | { type: 'reset' };

export const isRunning = (s: WalkState) => s.phase === 'active' || s.phase === 'asking' || s.phase === 'alerting';

const clean = (text: string) =>
  text.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();

export type WordResult = 'check' | 'duress' | 'none';

/** Does the typed word match the check-in word or the secret help word? */
export function matchWord(rules: WalkRules, text: string): WordResult {
  const word = clean(text);
  if (!word) return 'none';
  const duress = clean(rules.duressWord);
  const check = clean(rules.checkWord);
  if (duress && word === duress) return 'duress';
  if (check && word === check) return 'check';
  return 'none';
}

function ask(s: WalkState, at: number, why: AskWhy, rules: WalkRules): WalkState {
  return { ...s, phase: 'asking', askWhy: why, askUntil: at + rules.countdownSec * 1000 };
}

function checkedIn(s: WalkState, at: number, rules: WalkRules): WalkState {
  return {
    ...s, phase: 'active', askUntil: null, askWhy: null, checkIns: s.checkIns + 1,
    nextCheckAt: at + rules.intervalSec * 1000,
    // Answering gives a fresh "stopped" grace period, so it does not ask again at once.
    lastMoveAt: s.lastMoveAt === null ? null : at,
  };
}

function raise(s: WalkState, at: number, cause: AlertCause, silent: boolean): WalkState {
  const alert: WalkAlert = { id: at, cause, why: s.askWhy, at, silent };
  if (silent) return { ...s, alert };
  return { ...s, phase: 'alerting', askUntil: null, nextCheckAt: null, alert };
}

/** The whole state machine. Pure: the same inputs always give the same state. */
export function walkStep(s: WalkState, ev: WalkEvent, rules: WalkRules): WalkState {
  switch (ev.type) {
    case 'reset':
      return IDLE;
    case 'start':
      if (isRunning(s)) return s;
      return {
        ...IDLE, phase: 'active', walking: true, startedAt: ev.at,
        nextCheckAt: ev.at + rules.intervalSec * 1000, lastMoveAt: ev.tracking ? ev.at : null,
      };
    case 'tick':
      if (s.phase === 'active') {
        if (s.nextCheckAt !== null && ev.at >= s.nextCheckAt) return ask(s, ev.at, 'timer', rules);
        if (rules.stoppedSec > 0 && s.lastMoveAt !== null && ev.at - s.lastMoveAt >= rules.stoppedSec * 1000) {
          return ask(s, ev.at, 'stopped', rules);
        }
      }
      if (s.phase === 'asking' && s.askUntil !== null && ev.at >= s.askUntil) return raise(s, ev.at, 'no_answer', false);
      return s;
    case 'moved':
      return s.phase === 'active' || s.phase === 'asking' ? { ...s, lastMoveAt: ev.at } : s;
    case 'untracked':
      return s.phase === 'active' || s.phase === 'asking' ? { ...s, lastMoveAt: null } : s;
    case 'ok':
      return s.phase === 'active' || s.phase === 'asking' ? checkedIn(s, ev.at, rules) : s;
    case 'word': {
      if (s.phase !== 'active' && s.phase !== 'asking') return s;
      const result = matchWord(rules, ev.text);
      if (result === 'none') return s;
      const next = checkedIn(s, ev.at, rules);
      // The secret help word looks like a normal check-in, but it raises a silent alert.
      return result === 'duress' && !s.alert ? raise(next, ev.at, 'duress', true) : next;
    }
    case 'ask':
      return s.phase === 'active' ? ask(s, ev.at, 'manual', rules) : s;
    case 'sos':
      if (s.phase === 'idle' || s.phase === 'done') return raise({ ...IDLE, startedAt: ev.at }, ev.at, 'sos', false);
      if (s.phase === 'active' || s.phase === 'asking') return raise(s, ev.at, 'sos', false);
      return s;
    case 'cancelAlert':
      if (s.phase !== 'alerting') return s;
      if (!s.walking) return IDLE;
      return { ...s, phase: 'active', alert: null, askUntil: null, askWhy: null, nextCheckAt: ev.at + rules.intervalSec * 1000,
        lastMoveAt: s.lastMoveAt === null ? null : ev.at };
    case 'end':
      if (s.phase === 'idle' || s.phase === 'done') return s;
      return { ...s, phase: 'done', endedAt: ev.at, endReason: ev.reason, askUntil: null, nextCheckAt: null };
  }
}

/** Whole seconds left until `until` (0 when it has passed or is not set). */
export const secondsLeft = (until: number | null, now: number) =>
  until === null ? 0 : Math.max(0, Math.ceil((until - now) / 1000));

/** 245 -> "4:05" */
export function clockText(totalSec: number): string {
  const s = Math.max(0, Math.floor(totalSec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

// ---------- messages to the person's people ----------
// First person, because for now the person sends them from their own phone.

export interface Fix { lat: number; lng: number; at: number }

/** A map link that opens on any phone or computer (OpenStreetMap, no account needed). */
export function mapLink(p: { lat: number; lng: number }): string {
  const lat = p.lat.toFixed(5);
  const lng = p.lng.toFixed(5);
  return `https://www.openstreetmap.org/?mlat=${lat}&mlon=${lng}#map=17/${lat}/${lng}`;
}

export function alertText(a: { cause: AlertCause; why: AskWhy | null }, fix: Fix | null, when: string, fixWhen?: string): string {
  const where = fix
    ? ` My last known location: ${mapLink(fix)}${fixWhen ? ` (at ${fixWhen})` : ''}.`
    : ' I could not get my location.';
  switch (a.cause) {
    case 'duress':
      return `CrimeRadar safety alert at ${when}: I used my secret help word. I may be in danger and may not be able to talk. Please do not call me. Call 911 and give them this location.${where}`;
    case 'sos':
      return `CrimeRadar safety alert at ${when}: I pressed the help button. Please call me now. If I do not answer, call 911.${where}`;
    case 'no_answer':
      return `CrimeRadar safety alert at ${when}: ${a.why === 'stopped' ? 'I stopped moving and did not answer a safety check' : 'I did not answer a safety check'}. Please call me now. If I do not answer, call 911.${where}`;
  }
}

export function startText(dest: string | null, everyMin: number, fix: Fix | null, when: string): string {
  const to = dest ? ` to ${dest}` : '';
  const here = fix ? ` Where I am now: ${mapLink(fix)}.` : '';
  return `I am starting a walk${to} at ${when}. CrimeRadar will check on me every ${everyMin} minutes.${here} If I stop answering, please call me.`;
}

export const safeText = (when: string) => `I am safe. My walk is over (${when}).`;

// ---------- phone numbers ----------

/** Keep digits and a leading plus: "(206) 555-0100" -> "2065550100". */
export function cleanPhone(raw: string): string {
  const trimmed = raw.trim();
  return (trimmed.startsWith('+') ? '+' : '') + trimmed.replace(/\D/g, '');
}

export const validPhone = (raw: string) => {
  const digits = cleanPhone(raw).replace(/^\+/, '');
  return digits.length >= 7 && digits.length <= 15;
};

export const telHref = (phone: string) => `tel:${cleanPhone(phone)}`;

/** `sms:NUMBER?&body=TEXT` opens the messages app with the text ready on both iPhone and Android. */
export const smsHref = (phone: string, body: string) => `sms:${cleanPhone(phone)}?&body=${encodeURIComponent(body)}`;
