// "Are you OK?": a full-screen question with a countdown, a soft sound and one big button.
// In a practice walk you can also type a word: the check-in word, or the secret help word.

import { useEffect, useRef, useState, type FormEvent } from 'react';
import type { Walk } from '../../hooks/useWalk';
import { clockText, secondsLeft, type AskWhy } from '../../lib/walk';
import { Floating, Icon, Ring } from '../ui';

const WHY: Record<AskWhy, string> = {
  timer: 'It is time to check in. Tap the green button so we know you are OK.',
  stopped: 'You stopped for a while. Tap the green button if you are OK.',
  manual: 'CrimeRadar is checking on you. Tap the green button if you are OK.',
};

export default function CheckInOverlay({ walk }: { walk: Walk }) {
  const { state, now, rules, practice } = walk;
  const asking = state.phase === 'asking';
  const [text, setText] = useState('');
  const [hint, setHint] = useState('');
  const ok = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (asking) { ok.current?.focus(); setText(''); setHint(''); }
  }, [asking]);
  if (!asking) return null;

  const left = secondsLeft(state.askUntil, now);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const result = walk.word(text);
    setText('');
    // The secret help word answers like a normal word, so nothing on the screen gives it away.
    if (result === 'none') setHint('That is not one of your words. Tap the green button instead.');
  };

  return (
    <Floating>
      <div className="ez-overlay ez-checkin" role="alertdialog" aria-modal="true" aria-labelledby="ez-ask-title" aria-describedby="ez-ask-why">
        <div className="ez-card">
          {practice && <span className="ez-badge is-practice">PRACTICE</span>}
          <h2 id="ez-ask-title">Are you OK?</h2>
          <Ring value={(left / rules.countdownSec) * 100} size={132} stroke={11} color="var(--high)" text={clockText(left)} className="ez-ring" />
          <p id="ez-ask-why" className="ez-lead">{WHY[state.askWhy ?? 'timer']}</p>
          <button ref={ok} type="button" className="btn btn-ok btn-block ez-big" onClick={walk.ok}><Icon name="check" />I'm OK</button>
          <button type="button" className="btn btn-danger btn-block ez-big" onClick={walk.sos}><Icon name="octagon" />I need help</button>
          {practice && (
            <form className="ez-word" onSubmit={submit}>
              <label htmlFor="ez-word-input">Or type a word (practice)</label>
              <div>
                <input id="ez-word-input" className="input" type="password" autoComplete="off" value={text}
                  onChange={(e) => { setText(e.target.value); setHint(''); }} />
                <button className="btn btn-secondary" type="submit">Send</button>
              </div>
              <p className="hint" aria-live="polite">{hint || 'Practice words: sunshine (OK) and pineapple (secret help).'}</p>
            </form>
          )}
        </div>
      </div>
    </Floating>
  );
}
