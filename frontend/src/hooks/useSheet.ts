// The panel on a phone is a bottom sheet you drag (like the card in Apple Maps): swipe up and it goes full screen, swipe down and it collapses to a
// strip so the map shows. It snaps to three sizes: a strip (the handle and the brand), half the screen, and full.
// The whole sheet scrolls as one (the brand, the alert and the title scroll away), so almost all of it is room for the
// screen. Swiping the content up grows the sheet first; once it is full the content scrolls. Swiping down at the top of
// the content shrinks it. The handle stays at the top and can be dragged or tapped.
// The height is published as --sheet-h on <html>, so the toasts and banners on the map sit just above the sheet.

import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';

export type SheetSize = 'min' | 'peek' | 'full';

const PHONE = '(max-width: 760px)';
const TAP_SLOP = 8; // px a finger may move and still be a tap
const FLICK = 0.45; // px per ms that counts as a flick
const MIN_PX = 112; // the strip: the handle and the brand row

export function useIsPhone() {
  const [phone, setPhone] = useState(() => typeof window !== 'undefined' && window.matchMedia(PHONE).matches);
  useEffect(() => {
    const mq = window.matchMedia(PHONE);
    const on = () => setPhone(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  return phone;
}

/** Is the touch inside something that scrolls by itself (a chat log, a list), and not at its top? Then it scrolls, not the sheet. */
function innerScroller(target: EventTarget | null, sheet: HTMLElement, down: boolean): boolean {
  let el = target instanceof Element ? target : null;
  while (el && el !== sheet) {
    const st = getComputedStyle(el);
    if (/(auto|scroll)/.test(st.overflowY) && el.scrollHeight > el.clientHeight + 1) {
      if (down ? el.scrollTop > 0 : el.scrollTop + el.clientHeight < el.scrollHeight - 1) return true;
    }
    el = el.parentElement;
  }
  return false;
}

export function useSheet(sheetRef: RefObject<HTMLElement | null>, initial: SheetSize) {
  const phone = useIsPhone();
  const [size, setSizeState] = useState<SheetSize>(initial);
  const sizeRef = useRef(size);
  const justDragged = useRef(false);

  const heights = useCallback(() => {
    const sheet = sheetRef.current;
    // The sheet ends on top of the tab bar. Full goes up to just under the bar at the top of the map, so the Help button
    // stays in view and is never covered.
    const bottom = sheet ? window.innerHeight - sheet.getBoundingClientRect().bottom : 0;
    const bar = document.querySelector('.topbar');
    const top = bar ? Math.max(0, bar.getBoundingClientRect().bottom + 6) : 0;
    const full = Math.round(window.innerHeight - bottom - top);
    const peek = Math.round(Math.min(Math.max(window.innerHeight * 0.46, MIN_PX + 140), full));
    return { min: MIN_PX, peek, full };
  }, [sheetRef]);

  const publish = useCallback((h: number | null) => {
    const root = document.documentElement;
    if (h == null) root.style.removeProperty('--sheet-h');
    else root.style.setProperty('--sheet-h', `${Math.round(h)}px`);
  }, []);

  const apply = useCallback((s: SheetSize) => {
    const sheet = sheetRef.current;
    if (!sheet) return;
    // Read the width now: a resize can arrive before the phone state updates.
    if (!window.matchMedia(PHONE).matches) { sheet.style.height = ''; publish(null); return; }
    const h = heights()[s];
    sheet.style.height = `${h}px`;
    publish(h);
    if (s !== 'full') sheet.scrollTo({ top: 0 });
  }, [sheetRef, heights, publish]);

  const setSize = useCallback((s: SheetSize) => { sizeRef.current = s; setSizeState(s); }, []);

  useEffect(() => { apply(size); }, [apply, size, phone]);
  useEffect(() => {
    const on = () => apply(sizeRef.current);
    window.addEventListener('resize', on);
    return () => { window.removeEventListener('resize', on); publish(null); };
  }, [apply, publish]);

  const snapFor = useCallback((h: number, v: number): SheetSize => {
    const hs = heights();
    const order: SheetSize[] = ['min', 'peek', 'full'];
    if (Math.abs(v) > FLICK) {
      // v < 0: the finger moved up, the sheet grows.
      const bigger = order.find((s) => hs[s] > h + 4);
      const smaller = [...order].reverse().find((s) => hs[s] < h - 4);
      return v < 0 ? (bigger ?? 'full') : (smaller ?? 'min');
    }
    return order.reduce((best, s) => (Math.abs(hs[s] - h) < Math.abs(hs[best] - h) ? s : best), 'peek' as SheetSize);
  }, [heights]);

  const drag = useRef<{ startY: number; startH: number; lastY: number; lastT: number; v: number } | null>(null);

  const begin = useCallback((y: number) => {
    const sheet = sheetRef.current;
    if (!sheet) return;
    drag.current = { startY: y, startH: sheet.getBoundingClientRect().height, lastY: y, lastT: performance.now(), v: 0 };
    sheet.classList.add('is-dragging');
  }, [sheetRef]);

  const move = useCallback((y: number) => {
    const d = drag.current;
    const sheet = sheetRef.current;
    if (!d || !sheet) return;
    const hs = heights();
    const raw = d.startH - (y - d.startY);
    // A little resistance past the ends.
    const h = raw < hs.min ? hs.min - (hs.min - raw) * 0.25 : raw > hs.full ? hs.full + (raw - hs.full) * 0.15 : raw;
    sheet.style.height = `${h}px`;
    publish(h);
    const now = performance.now();
    d.v = 0.7 * ((y - d.lastY) / Math.max(1, now - d.lastT)) + 0.3 * d.v;
    d.lastY = y; d.lastT = now;
  }, [sheetRef, heights, publish]);

  const end = useCallback(() => {
    const d = drag.current;
    const sheet = sheetRef.current;
    drag.current = null;
    if (!d || !sheet) return;
    sheet.classList.remove('is-dragging');
    if (Math.abs(d.lastY - d.startY) <= TAP_SLOP) { apply(sizeRef.current); return; } // a tiny drag: back to the size
    justDragged.current = true;
    window.setTimeout(() => { justDragged.current = false; }, 50);
    const next = snapFor(sheet.getBoundingClientRect().height, d.v);
    if (next === sizeRef.current) apply(next);
    setSize(next);
  }, [sheetRef, snapFor, apply, setSize]);

  /** The handle: pointer events (it has touch-action: none, so the browser never scrolls it). */
  const handleProps = phone ? {
    onPointerDown: (e: React.PointerEvent) => {
      if (e.button !== 0) return;
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
      begin(e.clientY);
    },
    onPointerMove: (e: React.PointerEvent) => { if (drag.current) move(e.clientY); },
    onPointerUp: () => end(),
    onPointerCancel: () => end(),
  } : {};

  /** A tap on the handle: strip -> half -> full -> half. */
  const toggle = useCallback(() => {
    if (justDragged.current) return;
    const s = sizeRef.current;
    setSize(s === 'min' ? 'peek' : s === 'peek' ? 'full' : 'peek');
  }, [setSize]);

  // The content: an upward swipe grows the sheet until it is full; a downward swipe at the top shrinks it.
  useEffect(() => {
    const sheet = sheetRef.current;
    if (!phone || !sheet) return;
    let x0 = 0; let y0 = 0;
    let mode: 'undecided' | 'sheet' | 'scroll' = 'scroll';
    const skip = (t: EventTarget | null) => t instanceof Element && Boolean(t.closest('input, textarea, select, [data-no-sheet-drag], .sheet-handle'));
    const onStart = (e: TouchEvent) => {
      if (e.touches.length !== 1 || skip(e.target)) { mode = 'scroll'; return; }
      x0 = e.touches[0].clientX; y0 = e.touches[0].clientY;
      mode = 'undecided';
    };
    const onMove = (e: TouchEvent) => {
      const t = e.touches[0];
      if (mode === 'undecided') {
        const dx = t.clientX - x0; const dy = t.clientY - y0;
        if (Math.abs(dy) < TAP_SLOP && Math.abs(dx) < TAP_SLOP) return;
        if (Math.abs(dx) > Math.abs(dy) || innerScroller(e.target, sheet, dy > 0)) { mode = 'scroll'; return; }
        const growing = dy < 0 && sizeRef.current !== 'full';
        const shrinking = dy > 0 && sheet.scrollTop <= 0;
        if (growing || shrinking) { mode = 'sheet'; begin(y0); } else { mode = 'scroll'; return; }
      }
      if (mode === 'sheet') move(t.clientY);
    };
    const onEnd = () => { if (mode === 'sheet') end(); mode = 'scroll'; };
    // Passive listeners: the browser never waits for this code before it scrolls, so scrolling stays smooth. Below full
    // size the sheet does not scroll (sheet.css), so a vertical swipe only moves the sheet; when full, it scrolls natively
    // and a pull down at the top shrinks it.
    sheet.addEventListener('touchstart', onStart, { passive: true });
    sheet.addEventListener('touchmove', onMove, { passive: true });
    sheet.addEventListener('touchend', onEnd);
    sheet.addEventListener('touchcancel', onEnd);
    return () => {
      sheet.removeEventListener('touchstart', onStart);
      sheet.removeEventListener('touchmove', onMove);
      sheet.removeEventListener('touchend', onEnd);
      sheet.removeEventListener('touchcancel', onEnd);
    };
  }, [phone, sheetRef, begin, move, end]);

  return { phone, size, setSize, toggle, handleProps };
}
