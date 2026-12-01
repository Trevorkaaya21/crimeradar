// The alert screen. In a practice walk it shows what the full version would do, step by step.
// In a real walk it makes noise and shows big buttons, because a web page cannot text or call by itself.

import { useEffect, useRef } from 'react';
import type { Walk } from '../../hooks/useWalk';
import { Floating, Icon } from '../ui';
import { PersonLinks } from './WalkView';

export default function AlertScreen({ walk }: { walk: Walk }) {
  const { state, practice, people, steps, texts, alarmOn } = walk;
  const a = state.alert;
  const shown = state.phase === 'alerting' && !!a && !a.silent;
  // Focus moves to "Call 911" when the screen opens: it is a modal dialog, and focus used to stay behind it.
  const call = useRef<HTMLAnchorElement>(null);
  useEffect(() => { if (shown) call.current?.focus(); }, [shown, a?.id]);
  // A silent alert (secret help word) never shows this screen.
  if (!shown || !a) return null;

  const why = a.cause === 'sos' ? 'You pressed the help button.'
    : a.why === 'stopped' ? 'You stopped moving and did not answer.'
      : 'You did not answer "Are you OK?"';

  return (
    <Floating>
      <div className="ez-overlay ez-alert" role="alertdialog" aria-modal="true" aria-labelledby="ez-alert-title">
        <div className="ez-card">
          <span className="ez-alert-ico" aria-hidden="true"><Icon name="octagon" /></span>
          <h2 id="ez-alert-title">{practice ? 'Practice alert' : 'Get help now'}</h2>
          <p className="ez-lead">{why}</p>

          {practice ? (
            <>
              <p className="ez-note"><b>PRACTICE:</b> nothing real is sent. In the full version, CrimeRadar does this for you:</p>
              <ul className="ez-timeline">
                {steps.map((s) => (
                  <li key={s.key} className={`is-${s.status}`}><Icon name={s.status === 'done' ? 'check' : 'clock'} className="icon-sm" />{s.label}{s.status === 'done' ? ' (done)' : s.status === 'doing' ? '…' : ''}</li>
                ))}
              </ul>
            </>
          ) : (
            <>
              <a ref={call} className="btn btn-danger btn-block ez-big" href="tel:911"><Icon name="phone" />Call 911</a>
              {people.length > 0 ? (
                <>
                  <p className="ez-note">Your phone cannot send these by itself yet. Tap each button to tell your people:</p>
                  <PersonLinks people={people} text={texts.alert ?? ''} />
                </>
              ) : (
                <p className="ez-note">You have no people saved yet. Add them in <b>Walk with me</b>, so next time you can tell them from here.</p>
              )}
            </>
          )}

          {alarmOn && <button type="button" className="btn btn-secondary btn-block" onClick={walk.alarmOff}><Icon name="mute" className="icon-sm" />Stop the alarm sound</button>}
          <button type="button" className="btn btn-ok btn-block ez-big" onClick={walk.cancelAlert}><Icon name="check" />{practice ? 'Back to my practice walk' : "I'm OK, it was a mistake"}</button>
          {state.walking && <button type="button" className="btn btn-ghost btn-block" onClick={() => walk.end('stopped')}>End my walk</button>}
        </div>
      </div>
    </Floating>
  );
}
