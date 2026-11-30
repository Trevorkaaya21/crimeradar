// The note about where the data comes from when it is not live: "Waking up the server…" while the free API host starts (the requests
// retry by themselves), "The API is not answering", and the note of the saved demo answers. Used by the app and by the simulator page.

import { useEffect, useState } from 'react';
import { DEMO_FORCED, loadDemoIndex, useServerState } from '../api';
import { Icon } from './ui';

export function ServerBanner() {
  const { state, since } = useServerState();
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (state !== 'waking' && state !== 'down') return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [state]);
  const [recorded, setRecorded] = useState<string | null>(null);
  useEffect(() => {
    if (state === 'demo') void loadDemoIndex().then((i) => setRecorded(i ? i.recordedAt.slice(0, 10) : null));
  }, [state]);
  if (state === 'demo') {
    return (
      <div className="server-banner is-demo" role="status" aria-live="polite">
        <Icon name="alert" className="icon-sm" />
        <span><b>Saved demo answers:</b> real answers saved from the CrimeRadar API{recorded ? ` on ${recorded}` : ''}, for the scripted demo (Pike Place to Capitol
          Hill, parking at Lumen Field, the simulator presets).{DEMO_FORCED ? ' Open the page without ?demo=1 for live data.' : ' Live data comes back when the server answers.'}</span>
      </div>
    );
  }
  if (state !== 'waking' && state !== 'down') return null;
  const secs = Math.max(0, Math.round((now - since) / 1000));
  return (
    <div className={`server-banner${state === 'down' ? ' is-down' : ''}`} role="status" aria-live="polite">
      {state === 'waking' ? <span className="spinner" aria-hidden="true" /> : <Icon name="alert" className="icon-sm" />}
      <span>
        {state === 'waking'
          ? <><b>Waking up the server…</b> The free CrimeRadar API sleeps when idle and takes about a minute to start. Trying again ({secs} s).</>
          : <><b>The CrimeRadar API is not answering.</b> Check the connection; the next action will try again.</>}
      </span>
    </div>
  );
}
