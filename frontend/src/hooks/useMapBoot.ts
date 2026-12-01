// Start-up: fetch the basemap style, then create the map. API data loads separately (the free server
// may still be waking up), so the map never waits for it.

import { useEffect, useState, type RefObject } from 'react';
import type { StyleSpecification } from 'maplibre-gl';
import type { Landmark } from '../context';
import { isDarkHour, seattleClock } from '../lib/clock';
import { fetchWithTimeout } from '../lib/format';
import { MapController, supportsWebGL } from '../lib/map/controller';
import { STYLE_URL } from '../lib/map/style';
import { STYLE_FRESH_MS, saveStyle, savedStyle } from '../lib/map/bootCache';

export interface Booted { ctrl: MapController; landmarks: Landmark[] }

export function useMapBoot(container: RefObject<HTMLDivElement | null>) {
  const [booted, setBooted] = useState<Booted | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!container.current) return;
    if (!supportsWebGL()) {
      setError('This browser cannot draw the 3D map (WebGL is off). Try another browser.');
      return;
    }
    const abort = new AbortController();
    let ctrl: MapController | null = null;
    setError(null);
    (async () => {
      const fetchStyle = () => fetchWithTimeout(STYLE_URL, { signal: abort.signal }, 15000).then((r) => {
        if (!r.ok) throw new Error(`map style HTTP ${r.status}`);
        return r.json() as Promise<StyleSpecification>;
      }).then((s) => { saveStyle(s); return s; });
      // The style from the last visit starts the map at once; a fresh copy is fetched in the background for next time.
      // An old saved style is used only when the style server cannot be reached.
      const saved = savedStyle();
      const styleReq: Promise<StyleSpecification> = saved && Date.now() - saved.savedAt < STYLE_FRESH_MS
        ? (fetchStyle().catch(() => undefined), Promise.resolve(saved.style))
        : fetchStyle().catch((e) => { if (saved) return saved.style; throw e; });
      const landmarksReq = fetch(`${import.meta.env.BASE_URL}landmarks.json`, { signal: abort.signal })
        .then((r) => (r.ok ? r.json() as Promise<{ places?: Landmark[] }> : { places: [] }))
        .then((d) => d.places ?? [])
        .catch(() => [] as Landmark[]);
      const [style, landmarks] = await Promise.all([styleReq, landmarksReq]);
      if (abort.signal.aborted || !container.current) return;
      ctrl = new MapController(container.current, style, isDarkHour(seattleClock().hour));
      const made = ctrl;
      // Keep the boot screen until the first map frame is ready (no black flash), at most 3.5 s.
      let done = false;
      const show = () => {
        if (done || abort.signal.aborted) return;
        done = true;
        setBooted({ ctrl: made, landmarks });
      };
      made.whenReady(show);
      window.setTimeout(show, 3500);
    })().catch((e) => {
      if (abort.signal.aborted) return;
      console.warn('The map could not start', e);
      setError('Could not load the map. Check the connection, then try again.');
    });
    return () => {
      abort.abort();
      ctrl?.remove();
      setBooted(null);
    };
  }, [container, attempt]);

  return { booted, error, retry: () => setAttempt((n) => n + 1) };
}
