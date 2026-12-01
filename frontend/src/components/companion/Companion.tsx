// Juno on the Walk with me screen: the robot, the talk (a log, answer buttons, a text box), a phone-style call and a
// breathing exercise. Closed, she is a card that invites you to talk or to call. The conversation itself is in useCompanion.

import { useEffect, useRef, useState, type FormEvent } from 'react';
import { openLayer } from '../../lib/layerStore';
import { kokoroDownloadMb, kokoroProgress, kokoroStatus, kokoroSupported, loadKokoro, naturalWanted, onKokoro, setNaturalWanted } from '../../lib/kokoro';
import { onVoicesChanged, setVoiceChoice, voiceChoice, voiceMenu } from '../../lib/speech';
import { Icon } from '../ui';
import JunoAvatar from './JunoAvatar';
import type { Juno } from './useCompanion';

/** "2:05": the length of the call. */
const clock = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
};

/** Pick Juno's voice: the natural voice (Kokoro, made on this device), the best voice the device has, or any English one. */
function VoicePicker() {
  const [menu, setMenu] = useState(voiceMenu);
  const [pick, setPick] = useState(voiceChoice);
  const [natural, setNatural] = useState(naturalWanted);
  const [, redraw] = useState(0);
  useEffect(() => onVoicesChanged(() => setMenu(voiceMenu())), []);
  useEffect(() => onKokoro(() => redraw((n) => n + 1)), []);
  // Get the natural voice ready as soon as Juno's talk is open, so her first lines can use it.
  useEffect(() => { if (natural && kokoroStatus() === 'off') void loadKokoro(); }, [natural]);
  const supported = kokoroSupported();
  if (!menu.length && !supported) return null;
  const choose = (id: string) => {
    if (id === 'kokoro') { setNaturalWanted(true); setNatural(true); return; }
    setNaturalWanted(false); setNatural(false);
    setVoiceChoice(id); setPick(id);
  };
  const k = kokoroStatus();
  const mac = /Mac/.test(navigator.platform) && !/iPhone|iPad/.test(navigator.userAgent);
  const value = natural && supported ? 'kokoro' : menu.some((m) => m.id === pick) ? pick : '';
  return (
    <>
      <label className="juno-voice">
        <span>Voice</span>
        <select value={value} onChange={(e) => choose(e.target.value)} aria-label="Juno's voice">
          {supported && <option value="kokoro">★ Natural voice (free, made on this device)</option>}
          {!!menu.length && <option value="">This device's best voice ({menu[0].label.split(' · ')[0]})</option>}
          {menu.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
        </select>
      </label>
      {natural && k === 'loading' && (
        <p className="hint juno-note" role="status">
          Getting the natural voice ready: {kokoroProgress()}% (about {kokoroDownloadMb()} MB, the first time only). Until then Juno uses this device's voice.
        </p>
      )}
      {natural && k === 'failed' && (
        <p className="hint juno-note" role="status">The natural voice could not load here, so Juno uses this device's voice.</p>
      )}
      {natural && k === 'slow' && (
        <p className="hint juno-note" role="status">This device is too slow for the natural voice to talk without pauses, so Juno uses its own voice.</p>
      )}
      {!natural && !!menu.length && !menu[0].natural && (
        <p className="hint juno-note">
          {supported ? 'For a voice that sounds like a person, pick "Natural voice". ' : 'This device has no natural voice yet. '}
          {!supported && (mac ? 'On a Mac, add one free in System Settings › Accessibility › Spoken Content › System voice › Manage Voices (pick a "Premium" English voice), then reload.'
            : 'Chrome and Edge have natural voices built in; Edge has the most natural ones.')}
        </p>
      )}
    </>
  );
}

/** What the line under her name says: where the call is right now. */
function status(juno: Juno): string {
  if (juno.breath) return 'Breathing together';
  if (juno.callOn && juno.muted) return 'You are muted. I cannot hear you.';
  switch (juno.ui) {
    case 'listening': return juno.interim ? 'I hear you…' : 'I am listening…';
    case 'thinking': return 'One moment…';
    case 'speaking': return juno.callOn ? 'Juno is talking. Tap her to interrupt.' : 'Juno is talking';
    default: return juno.callOn ? 'On the line…' : 'I am here. Tell me anything.';
  }
}

export default function Companion({ juno }: { juno: Juno }) {
  const [text, setText] = useState('');
  const [now, setNow] = useState(() => Date.now());
  const log = useRef<HTMLDivElement>(null);
  useEffect(() => { log.current?.scrollTo({ top: log.current.scrollHeight }); }, [juno.lines.length, juno.interim]);
  // Focus follows the tap. The button that was tapped goes away when the card opens, so the focus would be lost: after "Call"
  // it goes to Hang up, after "Chat" to the text box. When a walk opens the talk by itself, the focus stays where it is.
  const asked = useRef<'call' | 'chat' | null>(null);
  const hangup = useRef<HTMLButtonElement>(null);
  const typing = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const what = asked.current;
    if (!what || !juno.open || (what === 'call' && !juno.callOn)) return;
    asked.current = null;
    (what === 'call' ? hangup.current : typing.current)?.focus({ preventScroll: true });
  }, [juno.open, juno.callOn]);
  const call = () => { asked.current = 'call'; juno.startCall(); };
  const chat = () => { asked.current = 'chat'; juno.start(); };
  // The call timer ticks once a second, and only while a call is on.
  useEffect(() => {
    if (!juno.callOn) return;
    setNow(Date.now());
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [juno.callOn]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    juno.send(text);
    setText('');
  };

  if (!juno.open) {
    return (
      <section className="juno juno-closed" aria-label="Juno, your walking buddy">
        <JunoAvatar state="idle" className="juno-art" />
        <div className="juno-intro">
          <h3>Meet Juno</h3>
          <p>A robot friend who talks with you while you walk, so the walk feels calm.</p>
          <div className="juno-start">
            {juno.canListen && (
              <button type="button" className="btn btn-primary ez-big" onClick={call}><Icon name="phone" />Call Juno</button>
            )}
            <button type="button" className={`btn ez-big ${juno.canListen ? 'btn-secondary' : 'btn-primary'}`} onClick={chat}>
              <Icon name="message" />{juno.canListen ? 'Chat' : 'Talk with Juno'}
            </button>
          </div>
        </div>
        {juno.canListen && <p className="hint juno-how">A call works like a phone call: speak when you like, and Juno answers when you pause. Hang up any time.</p>}
        <label className="juno-auto">
          <span>Juno starts talking when my walk starts</span>
          <span className="toggle"><input type="checkbox" checked={juno.prefs.auto} onChange={(e) => juno.setAuto(e.target.checked)} /><span /></span>
        </label>
      </section>
    );
  }

  const busy = juno.ui === 'thinking' || juno.ui === 'speaking';
  return (
    <section className="juno juno-open" aria-label="Juno, your walking buddy" data-mood={juno.mood} data-call={juno.callOn || undefined}>
      <div className="juno-stage">
        <JunoAvatar state={juno.ui} worried={juno.mood === 'worried'} wave={juno.waving} className="juno-art" />
        {juno.ui === 'speaking' && <button type="button" className="juno-hush" aria-label="Interrupt Juno" title="Tap to interrupt" onClick={juno.hush} />}
      </div>
      <div className="juno-status">
        <b>Juno</b>
        {/* The timer changes every second, so it stays out of the live region: a screen reader would read it out each time. */}
        {juno.callOn && juno.callAt !== null && <span className="juno-timer" aria-hidden="true"><i className="live-dot" />On call · {clock(now - juno.callAt)}</span>}
        <span role="status">{status(juno)}</span>
      </div>

      {juno.callOn && (
        <div className="call-bar" role="group" aria-label="Call controls">
          <button type="button" className="call-btn" aria-pressed={juno.muted} onClick={juno.toggleMute}>
            <span className="call-ico"><Icon name={juno.muted ? 'micoff' : 'mic'} /></span>
            <span>{juno.muted ? 'Unmute' : 'Mute'}</span>
          </button>
          <button type="button" className="call-btn is-hangup" ref={hangup} onClick={juno.hangUp}>
            <span className="call-ico"><Icon name="phone" /></span>
            <span>Hang up</span>
          </button>
        </div>
      )}

      {juno.breath ? (
        <div className="juno-breath" style={{ ['--secs' as string]: `${juno.breath.seconds}s` }}>
          <div className="breath-ring" data-kind={juno.breath.kind} data-big={juno.breath.big} aria-hidden="true" />
          <p className="breath-cue">{juno.breath.cue}</p>
          <small>Round {juno.breath.round} of {juno.breath.rounds}</small>
          <button type="button" className="btn btn-ghost btn-sm" onClick={juno.stopBreathing}>Stop</button>
        </div>
      ) : (
        <>
          <div className="juno-log" role="log" aria-live="polite" ref={log} tabIndex={0} aria-label="What Juno and you said">
            {juno.lines.map((l) => (
              <p key={l.id} className={`juno-line ${l.who === 'juno' ? 'is-juno' : 'is-you'}`}><span className="sr-only">{l.who === 'juno' ? 'Juno: ' : 'You: '}</span>{l.text}</p>
            ))}
            {juno.ui === 'thinking' && <p className="juno-line is-juno is-typing" aria-hidden="true"><i /><i /><i /></p>}
            {juno.interim && <p className="juno-line is-you is-interim">{juno.interim}</p>}
          </div>

          {juno.helpHint && (
            <button type="button" className="btn btn-danger btn-block" onClick={() => openLayer('help')}>
              <Icon name="lifebuoy" className="icon-sm" />Open Help: call 911 or tell my people
            </button>
          )}
          {juno.offerBreathing && (
            <button type="button" className="btn btn-secondary btn-block" onClick={juno.breathe}><Icon name="heart" className="icon-sm" />Breathe with Juno</button>
          )}
          {!!juno.chips.length && !busy && (
            <div className="juno-chips" role="group" aria-label="Quick answers">
              {juno.chips.map((c) => <button key={c} type="button" className="ez-chip" onClick={() => juno.send(c)}>{c}</button>)}
            </div>
          )}
        </>
      )}

      {juno.notice && <p className="juno-notice" role="status">{juno.notice}</p>}
      {juno.callOn && !juno.prefs.voice && juno.canSpeak && (
        <p className="juno-notice" role="status">Juno's voice is off, so she answers in writing. Turn her voice on below to hear her.</p>
      )}

      <form className="juno-input" onSubmit={submit}>
        <input className="input" ref={typing} value={text} onChange={(e) => setText(e.target.value)} placeholder={juno.callOn ? 'Or type here…' : 'Type to Juno…'} aria-label="Type to Juno" autoComplete="off" enterKeyHint="send" />
        {juno.canListen && !juno.callOn && (
          <button type="button" className="juno-dial" onClick={call} aria-label="Call Juno with your voice" title="Call Juno">
            <Icon name="phone" /><span>Call</span>
          </button>
        )}
        <button type="submit" className="juno-send" aria-label="Send" disabled={!text.trim()}><Icon name="send" /></button>
      </form>

      <div className="juno-tools">
        {juno.canSpeak && (
          <button type="button" className="link" aria-pressed={juno.prefs.voice} onClick={() => juno.setVoice(!juno.prefs.voice)}>
            {juno.prefs.voice ? 'Mute Juno' : 'Let Juno talk out loud'}
          </button>
        )}
        {!juno.breath && <button type="button" className="link" onClick={juno.breathe}>Breathe together</button>}
        <button type="button" className="link" onClick={juno.end}>End the talk</button>
      </div>
      {juno.canSpeak && juno.prefs.voice && <VoicePicker />}
      <p className="hint juno-note">
        Juno is a computer program, not a person. She cannot call anyone. In danger, call 911 or tap Help.
        {juno.canListen && ' On a call, your browser may send what you say to its speech service to turn it into words. CrimeRadar does not keep it. Juno stops listening while she talks, so headphones make the call clearer.'}
      </p>
    </section>
  );
}
