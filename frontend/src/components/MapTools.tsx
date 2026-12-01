// The map tools: one small stack at the top right, under the Help and You buttons.
// Layers (a menu), 3D, my location, and zoom. Nothing else about the map is scattered around the screen.

import { useEffect, useRef, useState } from 'react';
import { useApp } from '../context';
import { setExplore, useExplore, type LayerKey } from '../lib/exploreStore';
import { closeLayer, toggleLayer, useLayer, useReturnFocus } from '../lib/layerStore';
import type { ThemeMode } from '../lib/map/controller';
import { SATELLITE_AVAILABLE } from '../lib/map/style';
import type { View } from '../lib/nav';
import { Floating, Icon } from './ui';

interface Props {
  view: View;
  showAreas: boolean;
  onShowAreas: (on: boolean) => void;
  showPlaces: boolean;
  onShowPlaces: (on: boolean) => void;
  threeD: boolean;
  onThreeD: () => void;
  onLocate: () => void;
}

const CRIME_LAYERS: [LayerKey, string, string][] = [
  ['flat', 'Blocks', 'colored by score'],
  ['3d', '3D columns', 'height = score'],
];

export default function MapTools({ view, showAreas, onShowAreas, showPlaces, onShowPlaces, threeD, onThreeD, onLocate }: Props) {
  const { ctrl, toast, satellite, setSatellite, setThreeD } = useApp();
  const { layer, showLow } = useExplore();
  const open = useLayer() === 'layers';
  const box = useRef<HTMLDivElement>(null);
  const pop = useRef<HTMLDivElement>(null);
  useReturnFocus(open);

  // A tap outside the tools closes the menu (Escape is handled for every layer in lib/layerStore.ts).
  useEffect(() => {
    if (!open) return;
    pop.current?.querySelector<HTMLElement>('input')?.focus();
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) closeLayer('layers'); };
    document.addEventListener('pointerdown', away);
    return () => document.removeEventListener('pointerdown', away);
  }, [open]);

  // The map's own choices: crime hotspots on or off, and the look (auto follows the hour shown).
  const [crimeShown, setCrimeShown] = useState(() => ctrl.crimeShown);
  const [theme, setTheme] = useState<ThemeMode>(() => ctrl.themeMode);
  const toggleCrime = (on: boolean) => { ctrl.setCrimeShown(on); setCrimeShown(on); };
  const pickTheme = (m: ThemeMode) => { ctrl.setThemeMode(m); setTheme(m); };

  const pickLayer = (l: LayerKey) => {
    setExplore({ layer: l });
    if (l !== '3d') return;
    if (!threeD) setThreeD(true);
    ctrl.tilt();
    toast('3D columns: a taller, redder column is a block with a higher score. Drag with two fingers or right-click to tilt.');
  };
  // The Crime map never shows safe places, so the switch says so instead of doing nothing.
  const placesLocked = view === 'explore';

  return (
    <Floating>
      <div className="map-tools" ref={box}>
        <div className="tool-stack" role="toolbar" aria-label="Map tools" aria-orientation="vertical">
          <button className="tool" type="button" aria-haspopup="dialog" aria-expanded={open} aria-label="Map layers" title="Map layers" onClick={() => toggleLayer('layers')}>
            <Icon name="layers" />
          </button>
          <button className="tool tool-3d" type="button" aria-pressed={threeD} aria-label="3D view" title={threeD ? 'Back to 2D' : '3D view'} onClick={onThreeD}>3D</button>
          <button className="tool" type="button" aria-label="Show my location" title="Show my location" onClick={onLocate}>
            <Icon name="locate" />
          </button>
        </div>
        <div className="tool-stack tool-zoom" role="group" aria-label="Zoom">
          <button className="tool" type="button" aria-label="Zoom in" title="Zoom in" onClick={() => ctrl.map.zoomIn()}><Icon name="plus" /></button>
          <button className="tool" type="button" aria-label="Zoom out" title="Zoom out" onClick={() => ctrl.map.zoomOut()}><Icon name="minus" /></button>
        </div>

        {open && (
          <div className="layers-pop" role="dialog" aria-label="Map layers" ref={pop}>
            {/* The satellite view needs a tile URL (see lib/map/style.ts): without one the choice is not offered. */}
            {SATELLITE_AVAILABLE && (
              <>
                <p className="pop-title">Base map</p>
                <div className="seg" role="radiogroup" aria-label="Base map">
                  <label><input type="radio" name="base-map" checked={!satellite} onChange={() => setSatellite(false)} /><span><Icon name="map" className="icon-sm" />Map</span></label>
                  <label><input type="radio" name="base-map" checked={satellite} onChange={() => setSatellite(true)} /><span><Icon name="satellite" className="icon-sm" />Satellite</span></label>
                </div>
                <div className="pop-sep" />
              </>
            )}
            <p className="pop-title">Appearance</p>
            <div className="seg" role="radiogroup" aria-label="Appearance">
              {([['auto', 'Auto', 'follows the hour'], ['day', 'Day', 'light map'], ['night', 'Night', 'dark map']] as [ThemeMode, string, string][]).map(([k, t, sub]) => (
                <label key={k}>
                  <input type="radio" name="map-theme" value={k} checked={theme === k} onChange={() => pickTheme(k)} />
                  <span>{t}<small>{sub}</small></span>
                </label>
              ))}
            </div>
            <div className="pop-sep" />
            <p className="pop-title">On the map</p>
            <label className="pop-row">
              <span>Crime hotspots<small>{crimeShown ? 'Crime blocks, alert and hazard areas' : 'Hidden for a clean map; scores and alerts still work'}</small></span>
              <span className="toggle"><input type="checkbox" checked={crimeShown} onChange={(e) => toggleCrime(e.target.checked)} /><span /></span>
            </label>
            <label className="pop-row">
              <span>Alert areas<small>Official warning zones</small></span>
              <span className="toggle"><input type="checkbox" checked={showAreas} onChange={(e) => onShowAreas(e.target.checked)} /><span /></span>
            </label>
            <label className={`pop-row${placesLocked ? ' is-off' : ''}`}>
              <span>Safe places<small>{placesLocked ? 'Hidden on the crime map' : 'Shelters, hospitals and more'}</small></span>
              <span className="toggle"><input type="checkbox" checked={showPlaces} disabled={placesLocked} onChange={(e) => onShowPlaces(e.target.checked)} /><span /></span>
            </label>

            {view === 'explore' && (
              <>
                <div className="pop-sep" />
                <p className="pop-title">Crime map</p>
                <div className="seg" role="radiogroup" aria-label="Crime map">
                  {CRIME_LAYERS.map(([k, t, s]) => (
                    <label key={k}>
                      <input type="radio" name="crime-layer" value={k} checked={layer === k} onChange={() => pickLayer(k)} />
                      <span>{t}<small>{s}</small></span>
                    </label>
                  ))}
                </div>
                <label className="pop-row">
                  <span>Lower-score blocks<small>Show every block, not only the elevated ones</small></span>
                  <span className="toggle"><input type="checkbox" checked={showLow} onChange={(e) => setExplore({ showLow: e.target.checked })} /><span /></span>
                </label>
              </>
            )}
          </div>
        )}
      </div>
    </Floating>
  );
}
