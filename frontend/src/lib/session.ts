// The demo sign-in. CrimeRadar has no accounts on a server: this screen only gates the demo and gives
// reports a name to show. The demo account is filled in on the sign-in page. Signing in lasts for this
// browser tab (sessionStorage), or on this device with "Keep me signed in" (localStorage).

export const DEMO_ACCOUNT = { username: 'admin', password: 'crimeradar-demo' } as const;
const KEY = 'crimeradar.session.v1';

export interface Session { name: string; signedInAt: number }

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
function stores(): { tab: Store | null; device: Store | null } {
  const pick = (f: () => Storage) => { try { return typeof window === 'undefined' ? null : f(); } catch { return null; } };
  return { tab: pick(() => window.sessionStorage), device: pick(() => window.localStorage) };
}

/** null when the details match the demo account, otherwise what to tell the person. */
export function checkSignIn(username: string, password: string): string | null {
  if (!username.trim() || !password) return 'Enter the username and the password.';
  if (username.trim().toLowerCase() !== DEMO_ACCOUNT.username || password !== DEMO_ACCOUNT.password) {
    return 'That is not the demo account. Tap "Use the demo account" to fill it in again.';
  }
  return null;
}

function parse(raw: string | null): Session | null {
  if (!raw) return null;
  try {
    const s = JSON.parse(raw) as Session;
    return typeof s.name === 'string' && s.name && typeof s.signedInAt === 'number' ? s : null;
  } catch { return null; }
}

export function loadSession(s = stores()): Session | null {
  try { return parse(s.tab?.getItem(KEY) ?? null) ?? parse(s.device?.getItem(KEY) ?? null); } catch { return null; }
}

export function saveSession(name: string, remember: boolean, s = stores(), now = Date.now()): Session {
  const session: Session = { name: name.trim().slice(0, 40) || DEMO_ACCOUNT.username, signedInAt: now };
  try {
    s.tab?.setItem(KEY, JSON.stringify(session));
    if (remember) s.device?.setItem(KEY, JSON.stringify(session)); else s.device?.removeItem(KEY);
  } catch { /* storage blocked: signed in until the page closes */ }
  return session;
}

export function clearSession(s = stores()): void {
  try { s.tab?.removeItem(KEY); s.device?.removeItem(KEY); } catch { /* ignore */ }
}
