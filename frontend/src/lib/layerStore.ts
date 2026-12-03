// One layer at a time over the map: the Layers menu, the You menu, or the Help sheet.
// Opening one closes the other, so two layers never stack. Escape closes the open one.
// A layer also gives focus back to the control that opened it (useReturnFocus).

import { useEffect, useRef, useSyncExternalStore } from 'react';

export type LayerName = 'layers' | 'account' | 'help' | 'report';

let current: LayerName | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

export function openLayer(name: LayerName) {
  if (current !== name) { current = name; emit(); }
}

/** Close the open layer (only when it is `name`, if a name is given). */
export function closeLayer(name?: LayerName) {
  if (current && (!name || current === name)) { current = null; emit(); }
}

export function toggleLayer(name: LayerName) {
  if (current === name) closeLayer(name); else openLayer(name);
}

export function useLayer(): LayerName | null {
  return useSyncExternalStore(
    (cb) => { listeners.add(cb); return () => { listeners.delete(cb); }; },
    () => current,
    () => null,
  );
}

if (typeof document !== 'undefined') {
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && current) closeLayer(); });
}

/** When a layer closes, put focus back on the control that was focused when it opened. */
export function useReturnFocus(open: boolean) {
  const from = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (open) { from.current = document.activeElement as HTMLElement | null; return; }
    const el = from.current;
    from.current = null;
    if (el && el !== document.body && document.contains(el)) el.focus({ preventScroll: true });
  }, [open]);
}
