// CrimeRadar demo: a map-first stand-in UI for the CrimeRadar API (Explore, Directions, Parking, the trip
// assistant, Alerts and Safe places) plus map-first survival mode.

import { useCallback, useEffect, useRef, useState } from 'react';
import { api, type RiskMeta } from './api';
import { AppContext, requestGps, type AppServices, type ToastOpts, type UserLocation } from './context';
import AlertsView from './components/alerts/AlertsView';
import AssistantView, { initialChat, type ChatState } from './components/assistant/AssistantView';
import DirectionsView, { initialDir, type DirState } from './components/directions/DirectionsView';
import ExploreView from './components/explore/ExploreView';
import { Boot, MapButtons, PickBanner, ServerBanner, Toast, type ToastState } from './components/Overlays';
import Panel, { TABS, type View } from './components/Panel';
import ParkingView, { initialPark, type ParkState } from './components/parking/ParkingView';
import PlacesView from './components/places/PlacesView';
import SurvivalView from './components/survival/SurvivalView';
import { useActiveAlerts, useAlertsStatus, useHazards, useNearestPlaces, useOutlook, useSafeAreas } from './hooks/safety';
import { useMapBoot } from './hooks/useMapBoot';
import { useOverlays } from './hooks/useOverlays';
import { useSurvival } from './hooks/useSurvival';
import { isDarkHour, seattleClock } from './lib/clock';
import { DEMO_START, inSeattle, type LatLng } from './lib/geo';

const VIEWS = TABS.map((t) => t.key);
const viewFromHash = (): View => {
  const v = location.hash.replace(/^#\/?/, '') as View;
  return VIEWS.includes(v) ? v : 'explore';
};

export default function App() {
  const mapEl = useRef<HTMLDivElement>(null);
  const { booted, error, retry } = useMapBoot(mapEl);
  const ctrl = booted?.ctrl ?? null;

  // ---- API meta (lens labels, data window); retried by the client while the server wakes up ----
  const [meta, setMeta] = useState<RiskMeta | null>(null);
  useEffect(() => {
    const c = new AbortController();
    api.health(c.signal).catch(() => undefined);
    api.riskMeta(c.signal).then(setMeta).catch(() => undefined);
    return () => c.abort();
  }, []);

  // ---- toast, pick mode, 3D ----
  const [toast, setToast] = useState<ToastState | null>(null);
  const showToast = useCallback((message: string, opts: ToastOpts = {}) => setToast({ id: Date.now(), message, duration: opts.duration ?? 5000, ...opts }), []);
  const closeToast = useCallback(() => setToast(null), []);
  const [pickLabel, setPickLabel] = useState<string | null>(null);
  const [threeD, setThreeDState] = useState(true);
  const setThreeD = useCallback((on: boolean) => { setThreeDState(on); ctrl?.set3D(on); }, [ctrl]);
  const startPick = useCallback((label: string, cb: (p: LatLng) => void) => {
    if (!ctrl) return;
    setPickLabel(label);
    ctrl.pick((p) => { setPickLabel(null); cb(p); });
  }, [ctrl]);
  const cancelPick = () => { ctrl?.pick(null); setPickLabel(null); };

  // ---- location ----
  const [userLocation, setUserLocation] = useState<UserLocation | null>(null);
  useEffect(() => { ctrl?.setMe(userLocation); }, [ctrl, userLocation]);
  const locate = useCallback(async () => {
    const l = await requestGps();
    setUserLocation(l);
    return l;
  }, []);
  useEffect(() => {
    if (!ctrl) return;
    ctrl.onContext = (p) => {
      setUserLocation({ ...p, source: 'map' });
      showToast('Location set here. Alerts and safe places use this point.');
    };
    ctrl.intro(true);
  }, [ctrl, showToast]);

  // ---- views ----
  const [view, setViewState] = useState<View>(viewFromHash);
  const setView = useCallback((v: View) => { setViewState(v); if (location.hash !== `#/${v}`) location.hash = `#/${v}`; }, []);
  useEffect(() => {
    const on = () => setViewState(viewFromHash());
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  const [dir, setDir] = useState<DirState>(initialDir);
  const [park, setPark] = useState<ParkState>(initialPark);
  const [chat, setChat] = useState<ChatState>(initialChat);
  const [focusTo, setFocusTo] = useState(0);

  // ---- alerts, safe places and survival ----
  const hazards = useHazards();
  const alertsState = useActiveAlerts(userLocation);
  const { status, error: statusError } = useAlertsStatus(view === 'alerts');
  const survival = useSurvival(alertsState.data, hazards);
  const outlook = useOutlook(view === 'alerts' ? userLocation : null);
  const [placesHazard, setPlacesHazard] = useState<string | null>(null);
  const shownPlacesHazard = placesHazard ?? survival.topHazard ?? 'other';
  const nearest = useNearestPlaces(view === 'places' && !survival.on ? userLocation : null, shownPlacesHazard, 5);
  const safeAreas = useSafeAreas(view === 'places' && !survival.on ? userLocation : null, shownPlacesHazard);
  const [showPlaces, setShowPlaces] = useState(true);
  const [showAreas, setShowAreas] = useState(true);
  const [hazardLayer, setHazardLayer] = useState<string | null>(null);
  const safetyView = view === 'alerts' || view === 'places';
  const overlays = useOverlays(ctrl, {
    placesMinZoom: view === 'places' || survival.on ? 11.5 : 14.5,
    showPlaces: showPlaces && (safetyView || survival.on), showAreas: (showAreas && safetyView) || survival.on,
    hazardLayer: safetyView ? hazardLayer : null,
    alertsKey: survival.alerts.map((a) => String(a.id)).join(','),
  });

  // Announce new alerts to screen readers.
  const [seen] = useState(() => new Set<string | number>());
  const [announcement, setAnnouncement] = useState('');
  useEffect(() => {
    const fresh = survival.alerts.filter((a) => !seen.has(a.id));
    survival.alerts.forEach((a) => seen.add(a.id));
    if (fresh.length) setAnnouncement(`New alert${fresh.length > 1 ? 's' : ''}: ${fresh.map((a) => `${a.demo ? 'Demo. ' : ''}${a.event}. ${a.headline ?? ''}`).join(' ')}`);
  }, [survival.alerts, seen]);

  // Alerts, Safe places and the assistant follow the Seattle clock for the palette (the other views set their own).
  useEffect(() => {
    if (ctrl && !survival.on && (safetyView || view === 'assistant')) ctrl.setDark(isDarkHour(seattleClock().hour));
  }, [ctrl, view, safetyView, survival.on]);

  const routeTo = (to: LatLng & { name: string; detail?: string; safeKind?: string }) => {
    setDir((d) => ({
      ...d,
      from: d.from ?? (userLocation ? { name: 'My location', detail: 'Your location', lat: userLocation.lat, lng: userLocation.lng, kind: 'gps' } : null),
      to: { name: to.name, detail: to.detail, lat: to.lat, lng: to.lng, kind: to.safeKind ? 'safe' : 'pin', safeKind: to.safeKind },
    }));
    setView('directions');
  };

  const onDemo = (h: string) => {
    if (!userLocation) {
      setUserLocation({ lat: DEMO_START.lat, lng: DEMO_START.lng, source: 'demo' });
      showToast('DEMO: using Pike Place Market as your location. Set your own with My location or a tap on the map.', { duration: 7000 });
    }
    survival.demo(h);
  };

  const onLocateBtn = () => {
    locate().then((l) => {
      if (!inSeattle(l.lat, l.lng)) showToast('You are outside Seattle. Crime data covers Seattle only; alerts and safe places still work.');
      ctrl?.flyTo(l.lat, l.lng, 15);
    }).catch((e: Error) => showToast(e.message, { actionLabel: 'Pick on map', onAction: () => startPick('Tap the map where you are', (p) => setUserLocation({ ...p, source: 'map' })) }));
  };

  const services: AppServices | null = booted && ctrl ? {
    ctrl, meta, landmarks: booted.landmarks, hazards, toast: showToast,
    location: userLocation, setLocation: setUserLocation, locate, startPick, threeD, setThreeD,
  } : null;

  return (
    <>
      <div ref={mapEl} className="map" role="region" aria-label="Map of Seattle. Long-press or right-click to set your location." />
      <div className="map-vignette" aria-hidden="true" />
      <div className="sr-only" aria-live="assertive" aria-atomic="true">{announcement}</div>
      {!services && <Boot error={error} onRetry={retry} />}
      {services && (
        <AppContext.Provider value={services}>
          <div className={`app${survival.on ? ' in-survival' : ''}`}>
            {survival.on ? (
              <SurvivalView hazard={survival.hazard} hazardLabel={survival.label} alert={survival.alert}
                otherAlerts={survival.alerts.filter((a) => a.id !== survival.alert?.id)} onExit={survival.exit} />
            ) : (
              <Panel view={view} onView={setView} alerts={survival.alerts}>
                {view === 'explore' && <ExploreView onWhereTo={() => { setView('directions'); setFocusTo((n) => n + 1); }} />}
                {view === 'directions' && <DirectionsView dir={dir} setDir={setDir} focusTo={focusTo} />}
                {view === 'parking' && <ParkingView park={park} setPark={setPark} />}
                {view === 'assistant' && <AssistantView chat={chat} setChat={setChat} />}
                {view === 'alerts' && (
                  <AlertsView alerts={survival.alerts} incidents={alertsState.data?.incidents ?? []} state={alertsState}
                    status={status} statusError={statusError} defaultHazard={survival.topHazard ?? hazards[0]?.key ?? 'other'}
                    demoActive={survival.demoActive} onSurvival={survival.start} onDemo={onDemo} onClearDemo={survival.clearDemo}
                    outlook={outlook} hazardLayer={hazardLayer} onHazardLayer={setHazardLayer} layerState={overlays.layerState}
                    showAreas={showAreas} onShowAreas={setShowAreas} />
                )}
                {view === 'places' && (
                  <PlacesView hazard={shownPlacesHazard} onHazard={setPlacesHazard} nearest={nearest} areas={safeAreas}
                    onRoute={routeTo} showPlaces={showPlaces} onShowPlaces={setShowPlaces} placesNote={overlays.placesNote}
                    attribution={nearest.attribution ?? overlays.placesAttribution} />
                )}
              </Panel>
            )}
            <MapButtons threeD={threeD} onThreeD={() => setThreeD(!threeD)} onLocate={onLocateBtn} />
            <PickBanner label={pickLabel} onCancel={cancelPick} />
            <Toast toast={toast} onClose={closeToast} />
          </div>
        </AppContext.Provider>
      )}
      <ServerBanner />
    </>
  );
}
