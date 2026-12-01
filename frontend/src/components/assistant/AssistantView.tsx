// Ask CrimeRadar: a chat over POST /api/assistant. Each question sends the previous answer's `context`, so follow-ups such as "what if I
// leave at 11?" work. Every answer shows the result of the number checker, and its routes, parking or area are drawn on the map.

import { useEffect, useRef, useState } from 'react';
import { api, errorMessage, type AssistantAnswer, type AssistantStatus } from '../../api';
import { useApp } from '../../context';
import { hourLabel } from '../../lib/clock';
import { isAbort } from '../../lib/format';
import { LEVEL_COLOR, ROLE_COLOR } from '../../lib/map/style';
import { routeCoords } from '../../lib/trip';
import { RouteLevelBadge } from '../directions/RouteCard';
import { Icon, LevelBadge } from '../ui';

export interface ChatMessage { id: number; role: 'user' | 'assistant' | 'error'; text: string; answer?: AssistantAnswer }
export interface ChatState { messages: ChatMessage[]; context: Record<string, unknown> | null }
export const initialChat = (): ChatState => ({ messages: [], context: null });

const EXAMPLES = [
  'Is it safe to walk from Pike Place to Capitol Hill at 10pm?',
  'What if I leave at 11?',
  'By bike?',
  'Best time to walk from Westlake to Volunteer Park?',
  'How is Pioneer Square at night?',
  'Where should I park near Lumen Field?',
];
const METHOD_LABEL: Record<string, string> = {
  model: 'written by the local model',
  template: 'written from a template',
  'template-fallback': 'template (the model draft failed the check)',
};
let seq = 0;

function CheckBadge({ a }: { a: AssistantAnswer }) {
  const ok = a.check.passed;
  return (
    <span className={`check-badge${ok ? '' : ' is-warn'}`} title={`Method: ${a.method}. Numbers checked against the scoring API: ${a.check.checkedNumbers}.`}>
      {ok ? '✓ every number checked' : '⚠ some numbers could not be checked'}
      <small>{a.check.checkedNumbers} number{a.check.checkedNumbers === 1 ? '' : 's'} · {METHOD_LABEL[a.method] ?? a.method}</small>
    </span>
  );
}

function AnswerExtras({ a, onShow }: { a: AssistantAnswer; onShow: () => void }) {
  if (a.plan) {
    return (
      <div className="chat-extra">
        <div className="chat-routes">
          {a.plan.routes.map((r) => (
            <span key={r.id} className="chat-route" style={{ '--route-color': ROLE_COLOR[r.role] } as React.CSSProperties}>
              <b>{r.id}</b> {r.minutes} min <RouteLevelBadge level={r.level} />
            </span>
          ))}
        </div>
        {a.plan.betterTime && <p className="hint">Better time: {a.plan.betterTime.label} ({a.plan.betterTime.exposureDropPercent}% less exposure).</p>}
        <button className="link" type="button" onClick={onShow}>Show on the map</button>
      </div>
    );
  }
  if (a.parking) {
    return (
      <div className="chat-extra">
        <ul className="chat-list">{a.parking.spots.map((s) => <li key={s.id}><b>{s.id}</b> {s.name} · {s.walkMinutes} min walk</li>)}</ul>
        <button className="link" type="button" onClick={onShow}>Show on the map</button>
      </div>
    );
  }
  if (a.area?.known) {
    return (
      <div className="chat-extra">
        <p className="hint"><LevelBadge level={a.area.level} /> score {a.area.score}/100 at {hourLabel(a.area.hour)} ({a.area.dayType}); busiest {hourLabel(a.area.busiestHour)}, quietest {hourLabel(a.area.quietestHour)}.</p>
        <button className="link" type="button" onClick={onShow}>Show on the map</button>
      </div>
    );
  }
  return null;
}

export default function AssistantView({ chat, setChat }: { chat: ChatState; setChat: (fn: (c: ChatState) => ChatState) => void }) {
  const { ctrl } = useApp();
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<AssistantStatus | null>(null);
  const abort = useRef<AbortController | null>(null);
  const listEnd = useRef<HTMLDivElement>(null);
  const lastAnswer = [...chat.messages].reverse().find((m) => m.answer)?.answer ?? null;

  useEffect(() => {
    const c = new AbortController();
    api.assistantStatus(c.signal).then(setStatus).catch(() => undefined);
    return () => c.abort();
  }, []);

  useEffect(() => { listEnd.current?.scrollIntoView({ block: 'end', behavior: 'smooth' }); }, [chat.messages.length, busy]);

  const show = (a: AssistantAnswer | null) => {
    ctrl.clearRoutes();
    ctrl.setParking([]);
    ctrl.setArea(null);
    ctrl.setEndpoints(null, null);
    if (!a) return;
    const from = a.places?.from ?? null;
    const to = a.places?.to ?? null;
    if (a.plan?.routes.length) {
      const routes = a.plan.routes.map((r) => ({
        coords: routeCoords(r), role: r.role, duration: r.durationS, label: r.id, hotspots: r.hotspots, segments: r.segments,
      }));
      const draw = (sel: number) => ctrl.drawRoutes(routes, sel, draw);
      draw(0);
      ctrl.setEndpoints(from, to);
      ctrl.fit(routes.flatMap((r) => [r.coords[0], r.coords[Math.floor(r.coords.length / 2)], r.coords[r.coords.length - 1]]));
    } else if (a.parking?.spots.length) {
      ctrl.setEndpoints(null, to);
      ctrl.setParking(a.parking.spots.map((s) => ({ id: s.id, lat: s.lat, lng: s.lng, title: `${s.id}: ${s.name}` })));
      ctrl.fit([...(to ? [[to.lat, to.lng] as [number, number]] : []), ...a.parking.spots.map((s) => [s.lat, s.lng] as [number, number])], 17);
    } else if (a.area?.known && to) {
      ctrl.setArea(to, a.area.evidence.radiusM || 150, LEVEL_COLOR[a.area.level]);
      ctrl.flyTo(to.lat, to.lng, 15.5);
    }
  };

  // Draw the latest answer when the screen opens; clear the map when it closes.
  useEffect(() => { show(lastAnswer); }, [lastAnswer]);
  useEffect(() => () => { abort.current?.abort(); show(null); }, []);

  const ask = async (message: string) => {
    const q = message.trim();
    if (!q || busy) return;
    setText('');
    setChat((c) => ({ ...c, messages: [...c.messages, { id: ++seq, role: 'user', text: q }] }));
    abort.current?.abort();
    const ctl = new AbortController();
    abort.current = ctl;
    setBusy(true);
    try {
      const a = await api.assistant(q, chat.context, ctl.signal);
      setChat((c) => ({ context: a.context ?? c.context, messages: [...c.messages, { id: ++seq, role: 'assistant', text: a.answer, answer: a }] }));
    } catch (e) {
      if (isAbort(e) || ctl.signal.aborted) return;
      setChat((c) => ({ ...c, messages: [...c.messages, { id: ++seq, role: 'error', text: errorMessage(e, 'the trip assistant') }] }));
    } finally {
      if (abort.current === ctl) setBusy(false);
    }
  };

  return (
    <section aria-label="Ask CrimeRadar" className="assistant">
      <div className="section">
        <div className="section-title">
          <span>Ask in plain words</span>
          {chat.messages.length > 0 && <button className="link" type="button" onClick={() => { setChat(() => initialChat()); show(null); }}>New conversation</button>}
        </div>
        <p className="hint" style={{ marginTop: 0 }}>
          Every number in the answer comes from the scoring API and is checked before you see it.
          {status && ` Answers on this server: ${status.llmAvailable ? `local model ${status.model ?? ''}` : 'templates (no language model running)'}.`}
        </p>
      </div>

      <div className="chat" aria-live="polite">
        {chat.messages.length === 0 && (
          <div className="chat-empty">
            <Icon name="message" />
            <span>Try one of these:</span>
          </div>
        )}
        {chat.messages.map((m) => (
          <div key={m.id} className={`chat-msg chat-${m.role}`}>
            <p>{m.text}</p>
            {m.answer && (
              <>
                <CheckBadge a={m.answer} />
                <AnswerExtras a={m.answer} onShow={() => show(m.answer!)} />
              </>
            )}
          </div>
        ))}
        {busy && <div className="chat-msg chat-assistant chat-typing" aria-label="The assistant is answering"><span /><span /><span /></div>}
        <div ref={listEnd} />
      </div>

      <div className="chips chat-chips" aria-label="Example questions">
        {EXAMPLES.map((q) => (
          <button key={q} className="quick-btn" type="button" disabled={busy} onClick={() => void ask(q)}>{q}</button>
        ))}
      </div>

      <form className="chat-form" onSubmit={(e) => { e.preventDefault(); void ask(text); }}>
        <label className="sr-only" htmlFor="chat-input">Your question</label>
        <input id="chat-input" className="input" type="text" placeholder="Ask about a trip, a place or parking…" maxLength={1000}
          value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" />
        <button className="btn btn-primary" type="submit" disabled={busy || !text.trim()} aria-label="Send"><Icon name="send" className="icon-sm" /></button>
      </form>
      <p className="hint">Questions go to the CrimeRadar server; it may look up place names (never your location) in OpenStreetMap search. Nothing is stored or sent to an AI company.</p>
    </section>
  );
}
