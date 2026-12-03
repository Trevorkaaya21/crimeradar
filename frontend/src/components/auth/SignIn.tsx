// The sign-in page, shown when CrimeRadar opens. The demo account is already filled in: tap Sign in.
// The map loads behind it, so the app is ready the moment you are in.

import { useEffect, useRef, useState, type FormEvent } from 'react';
import { DEMO_ACCOUNT, checkSignIn, saveSession, type Session } from '../../lib/session';
import RadarMark from '../art/RadarMark';
import { Icon } from '../ui';

export default function SignIn({ onSignedIn }: { onSignedIn: (s: Session) => void }) {
  const [username, setUsername] = useState<string>(DEMO_ACCOUNT.username);
  const [password, setPassword] = useState<string>(DEMO_ACCOUNT.password);
  const [show, setShow] = useState(false);
  const [remember, setRemember] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => { button.current?.focus(); }, []);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const problem = checkSignIn(username, password);
    setError(problem);
    if (!problem) onSignedIn(saveSession(username.trim().toLowerCase(), remember));
  };
  const fillDemo = () => { setUsername(DEMO_ACCOUNT.username); setPassword(DEMO_ACCOUNT.password); setError(null); };

  return (
    <div className="signin" role="dialog" aria-modal="true" aria-labelledby="signin-title">
      <form className="signin-card" onSubmit={submit} noValidate>
        <div className="signin-brand"><RadarMark size={44} /><span className="wordmark">Crime<b>Radar</b></span></div>
        <h1 id="signin-title">Sign in</h1>
        <p className="signin-lede">Safer routes, live crime alerts and someone to walk with, for Seattle.</p>
        <div className="signin-demo" role="note">
          <Icon name="info" className="icon-sm" />
          <span><b>Demo account.</b> The username and password are filled in for you. Tap <b>Sign in</b>.</span>
        </div>
        <label className="field">
          <span>Username</span>
          <input className="input" id="signin-user" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false}
            value={username} onChange={(e) => setUsername(e.target.value)} />
        </label>
        <label className="field">
          <span>Password</span>
          <div className="signin-pass">
            <input className="input" id="signin-pass" name="password" type={show ? 'text' : 'password'} autoComplete="current-password"
              value={password} onChange={(e) => setPassword(e.target.value)} />
            <button className="link" type="button" aria-pressed={show} onClick={() => setShow(!show)}>{show ? 'Hide' : 'Show'}</button>
          </div>
        </label>
        <label className="signin-remember">
          <input type="checkbox" id="signin-remember" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          <span>Keep me signed in on this device</span>
        </label>
        {error && <p className="form-error" role="alert">{error}</p>}
        <button ref={button} className="btn btn-primary signin-go" type="submit">Sign in</button>
        <button className="link signin-fill" type="button" onClick={fillDemo}>Use the demo account</button>
        <p className="hint signin-note">This is a demo sign-in: there are no accounts on a server. Your places, contacts and trips stay in this browser.</p>
      </form>
    </div>
  );
}
