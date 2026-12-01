// Walk with me: set up, walk, and finish. CrimeRadar checks on you while you walk. The rules are in lib/walk.ts.
// Honest limit of the web version: a web page cannot send texts or make calls by itself. A practice walk
// shows what the full version will do; a real walk makes noise, shows big buttons and keeps the screen on.

import { useState } from 'react';
import { useApp } from '../../context';
import type { Walk } from '../../hooks/useWalk';
import { INTERVAL_CHOICES, STOPPED_CHOICES, type Contact, type WalkDest } from '../../lib/storage';
import { WALK_LINE } from '../../lib/taglines';
import { clockText, secondsLeft, smsHref, telHref } from '../../lib/walk';
import Companion from '../companion/Companion';
import type { Juno } from '../companion/useCompanion';
import Fold from '../Fold';
import { Icon, KIND_ICON, Ring } from '../ui';
import Contacts from './Contacts';

/** One Text button and one Call button for each person. These are real links: the person taps them. */
export function PersonLinks({ people, text }: { people: Contact[]; text: string }) {
  return (
    <ul className="ez-links">
      {people.map((c) => (
        <li key={c.id}>
          <b>{c.name}</b>
          <a className="btn btn-secondary btn-sm" href={smsHref(c.phone, text)}><Icon name="message" className="icon-sm" />Text</a>
          <a className="btn btn-secondary btn-sm" href={telHref(c.phone)}><Icon name="phone" className="icon-sm" />Call</a>
        </li>
      ))}
    </ul>
  );
}

function Setup({ walk, juno }: { walk: Walk; juno: Juno }) {
  const { places, startPick, toast } = useApp();
  const [dest, setDest] = useState<WalkDest | null>(null);
  const { prefs, setPrefs, contacts } = walk;
  const canStart = contacts.length > 0 && prefs.understood;
  const pick = () => startPick('Tap the map where you are going', (p) => setDest({ name: 'the spot on the map', lat: p.lat, lng: p.lng }));
  // One fold at a time. With nobody saved, "My people" opens first: a real walk cannot start without one person.
  const [open, setOpen] = useState<'people' | 'walk' | null>(contacts.length ? null : 'people');
  const toggle = (key: 'people' | 'walk') => setOpen((o) => (o === key ? null : key));

  return (
    <div className="ez-walk">
      <div className="ez-titlebar">
        <span className="view-badge" aria-hidden="true"><Icon name="walk" /></span>
        <h2 className="ez-title">Walk with me</h2>
      </div>
      <p className="ez-tagline">{WALK_LINE}</p>
      <Companion juno={juno} />
      <p className="ez-lead">CrimeRadar checks on you while you walk. If you do not answer, your people get a message with a map.</p>
      <ol className="steps3" aria-label="How a walk works">
        <li><span className="st-ico"><Icon name="play" /><b className="st-num">1</b></span>You start a walk.</li>
        <li><span className="st-ico"><Icon name="bell" /><b className="st-num">2</b></span>We ask "Are you OK?" every few minutes.</li>
        <li><span className="st-ico is-alarm"><Icon name="alert" /><b className="st-num">3</b></span>No answer? A loud alarm and big buttons.</li>
      </ol>

      <button type="button" className="btn btn-secondary btn-block ez-big" onClick={() => walk.start({ practice: true, dest: null })}>
        <Icon name="play" />Try a practice walk
      </button>
      <p className="hint">Nothing real happens. No texts and no calls. You see what CrimeRadar would do.</p>

      <div className="folds">
        <Fold level={3} icon="users" title="My people" flag={contacts.length ? undefined : 'Needed'} open={open === 'people'} onToggle={() => toggle('people')}
          summary={contacts.length ? `${contacts.length} saved: ${contacts.map((c) => c.name).join(', ')}` : 'Add at least one person to start a walk'}>
          <Contacts contacts={contacts} onChange={walk.setContacts} />
        </Fold>
        <Fold level={3} icon="route" title="My walk" open={open === 'walk'} onToggle={() => toggle('walk')}
          summary={`${dest ? `to ${dest.name}` : 'Just keep me company'} · every ${prefs.intervalMin} min${prefs.alarm ? ' · alarm on' : ''}`}>
          <div className="section-title"><span>Where are you going?</span></div>
          <div className="ez-chips" role="group" aria-label="Where are you going?">
            <button type="button" className="ez-chip" aria-pressed={!dest} onClick={() => setDest(null)}>Just keep me company</button>
            {places.map((p) => (
              <button key={p.id} type="button" className="ez-chip" aria-pressed={dest?.lat === p.lat && dest?.lng === p.lng}
                onClick={() => setDest({ name: p.label, lat: p.lat, lng: p.lng })}>
                <Icon name={KIND_ICON[p.kind] ?? 'star'} className="icon-sm" />{p.label}
              </button>
            ))}
            <button type="button" className="ez-chip" aria-pressed={dest?.name === 'the spot on the map'} onClick={pick}>
              <Icon name="crosshair" className="icon-sm" />Pick on the map
            </button>
          </div>
          {!places.length && <p className="hint">Tip: save Home or Work in "Go somewhere", and they show up here.</p>}

          <div className="section-title"><span>Check on me every</span></div>
          <div className="seg" role="radiogroup" aria-label="Check on me every">
            {INTERVAL_CHOICES.map((m) => (
              <label key={m}>
                <input type="radio" name="walk-every" checked={prefs.intervalMin === m} onChange={() => setPrefs({ ...prefs, intervalMin: m })} />
                <span>{m} min</span>
              </label>
            ))}
          </div>
          <div className="section-title"><span>Ask me if I stop for</span></div>
          <div className="seg" role="radiogroup" aria-label="Ask me if I stop moving for">
            {STOPPED_CHOICES.map((m) => (
              <label key={m}>
                <input type="radio" name="walk-stopped" checked={prefs.stoppedMin === m} onChange={() => setPrefs({ ...prefs, stoppedMin: m })} />
                <span>{m === 0 ? 'Off' : `${m} min`}</span>
              </label>
            ))}
          </div>
          <div className="menu-section switch-row">
            <div><b>Loud alarm</b><p className="hint" style={{ margin: '2px 0 0' }}>If you do not answer, the phone makes a loud sound so people nearby can help.</p></div>
            <label className="toggle"><input type="checkbox" checked={prefs.alarm} aria-label="Loud alarm" onChange={(e) => setPrefs({ ...prefs, alarm: e.target.checked })} /><span /></label>
          </div>
        </Fold>
      </div>

      <div className="ez-warn">
        <b>Important</b>
        <p>This version cannot send texts or make calls by itself. If you cannot tap your phone, nobody is told. Tell a friend when you start, and keep your phone awake.</p>
        <label className="ez-check">
          <input type="checkbox" checked={prefs.understood} onChange={(e) => setPrefs({ ...prefs, understood: e.target.checked })} />
          <span>I understand</span>
        </label>
      </div>
      <button type="button" className="btn btn-primary btn-block ez-big" disabled={!canStart}
        onClick={() => { walk.start({ practice: false, dest }); toast('Your walk started. Keep this phone awake.'); }}>
        <Icon name="heart" />Start my walk
      </button>
      {!canStart && <p className="hint">{contacts.length === 0 ? 'Add at least one person first.' : 'Tick "I understand" to start.'}</p>}
    </div>
  );
}

function Active({ walk, juno }: { walk: Walk; juno: Juno }) {
  const { state, now, rules, practice, people, texts, dest, tracking, steps, fix } = walk;
  const left = secondsLeft(state.nextCheckAt, now);
  const quiet = practice && state.alert?.silent;
  return (
    <div className="ez-walk">
      <div className="ez-status">
        <span className={`ez-badge${practice ? ' is-practice' : ''}`}>{practice ? 'PRACTICE WALK' : 'WALK IS ON'}</span>
        {dest && <span className="hint">to {dest.name}</span>}
      </div>
      <Companion juno={juno} />
      <div className="ez-timer">
        <Ring value={(left / rules.intervalSec) * 100} size={118} stroke={10} color="var(--ring)" text={clockText(left)} className="ez-ring" />
        <div className="ez-timer-text"><b>Next check-in</b><span>in {clockText(left)}</span><small>You have checked in {state.checkIns} {state.checkIns === 1 ? 'time' : 'times'}.</small></div>
      </div>
      <button type="button" className="btn btn-primary btn-block ez-big" onClick={walk.ok}><Icon name="check" />I'm OK</button>
      <button type="button" className="btn btn-danger btn-block ez-big" onClick={walk.sos}><Icon name="octagon" />I need help</button>

      {practice && (
        <div className="ez-practice">
          <button type="button" className="btn btn-secondary btn-block" onClick={walk.askNow}><Icon name="bell" className="icon-sm" />Check on me now</button>
          <p className="hint">
            Try the words when asked: <b>sunshine</b> means "I'm OK". <b>pineapple</b> is the secret help word. It looks like OK on the screen,
            but your people get a quiet alert.
          </p>
        </div>
      )}
      {quiet && (
        <div className="ez-quiet" role="status">
          <b>PRACTICE: a quiet alert was sent</b>
          <p>In a real walk, nothing would show on the screen. Here is what the full version does:</p>
          <ul className="ez-timeline">
            {steps.map((s) => (
              <li key={s.key} className={`is-${s.status}`}><Icon name={s.status === 'done' ? 'check' : 'clock'} className="icon-sm" />{s.label}{s.status === 'done' ? ' (done)' : ''}</li>
            ))}
          </ul>
        </div>
      )}
      {!practice && (
        <details className="ez-details">
          <summary>Tell my people I am starting</summary>
          <p className="hint">Tap Text to open your messages with the words ready. Then tap Send.</p>
          <PersonLinks people={people} text={texts.start} />
        </details>
      )}

      <p className="hint">
        {practice ? 'The practice walk uses a pretend spot (Pike Place Market).'
          : tracking === 'on' && fix ? 'CrimeRadar sees where you are. The location stays on this phone, and goes only into a message you send.'
            : tracking === 'off' ? 'CrimeRadar cannot see your location. Allow location in your browser, so your people get a map.'
              : 'Looking for your location…'}
      </p>
      <button type="button" className="btn btn-secondary btn-block" onClick={() => walk.end('stopped')}>End my walk</button>
    </div>
  );
}

function Finished({ walk }: { walk: Walk }) {
  const { state, practice, people, texts } = walk;
  return (
    <div className="ez-walk">
      <h2 className="ez-title">{state.endReason === 'arrived' ? 'You made it!' : 'Your walk is over.'}</h2>
      <p className="ez-lead">
        {practice ? 'That was a practice walk. In a real walk, you would tell your people you are safe.' : 'Tell your people that you are safe.'}
      </p>
      {!practice && people.length > 0 && <PersonLinks people={people} text={texts.safe} />}
      <button type="button" className="btn btn-primary btn-block ez-big" onClick={walk.reset}><Icon name="check" />Done</button>
    </div>
  );
}

export default function WalkView({ walk, juno }: { walk: Walk; juno: Juno }) {
  const { phase } = walk.state;
  if (phase === 'idle') return <Setup walk={walk} juno={juno} />;
  if (phase === 'done') return <Finished walk={walk} />;
  return <Active walk={walk} juno={juno} />;
}
