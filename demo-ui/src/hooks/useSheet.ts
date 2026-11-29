// A draggable bottom sheet for phones: drag the handle or header up and down, or flick it, and it snaps to
// small, half or full height. When the sheet is not full, swiping the content up grows the sheet first; when
// the content is scrolled to the top, swiping down shrinks it. Tapping the handle steps through the sizes.
// The current height is published as --sheet-h on <html> so the map buttons and toasts can sit above it.

import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';

export type SheetSize = 'min' | 'peek' | 'full';

const PHONE_QUERY = '(max-width: 760px)';
const TAP_SLOP = 8; // px a finger can move and still count as a tap
const FLICK = 0.45; // px per ms that counts as a flick

export function useIsPhone() {
  const [phone, setPhone] = useState(() => window.matchMedia(PHONE_QUERY).matches);
  useEffect(() => {
    const mq = window.matchMedia(PHONE_QUERY);
    const on = () => setPhone(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  return phone;
}

interface Options {
  /** Height of the small sheet in px; by default the space above the scrolling body. */
  minHeight?: number;
  /** Gap kept above the full sheet, in px. */
  topGap?: number;
  /** Share of the screen the half sheet covers. */
  peekShare?: number;
}

export function useSheet(
  sheetRef: RefObject<HTMLElement | null>,
  bodyRef: RefObject<HTMLElement | null>,
  initial: SheetSize = 'peek',
  opts: Options = {},
) {
  const phone = useIsPhone();
  const [size, setSizeState] = useState<SheetSize>(initial);
  const sizeRef = useRef(size);
  const justDragged = useRef(false);
  const { topGap = 64, peekShare = 0.5 } = opts;
  const minOpt = opts.minHeight;

  const heights = useCallback(() => {
    const vh = window.innerHeight;
    const sheet = sheetRef.current;
    const body = bodyRef.current;
    const measured = sheet && body ? body.getBoundingClientRect().top - sheet.getBoundingClientRect().top + 10 : 150;
    const min = Math.round(minOpt ?? Math.min(Math.max(measured, 110), vh * 0.4));
    const full = Math.round(vh - topGap);
    const peek = Math.round(Math.min(Math.max(vh * peekShare, min + 120), full));
    return { min, peek, full };
  }, [sheetRef, bodyRef, minOpt, topGap, peekShare]);

  const publish = useCallback((h: number | null) => {
    const root = document.documentElement;
    if (h == null) root.style.removeProperty('--sheet-h');
    else root.style.setProperty('--sheet-h', `${Math.round(h)}px`);
  }, []);

  // Apply the snapped height (inline, so it follows the real screen height) and publish it.
  const apply = useCallback((s: SheetSize) => {
    const sheet = sheetRef.current;
    if (!sheet) return;
    if (!phone) { sheet.style.height = ''; publish(null); return; }
    const h = heights()[s];
    sheet.style.height = `${h}px`;
    publish(h);
  }, [sheetRef, phone, heights, publish]);

  const setSize = useCallback((s: SheetSize) => {
    sizeRef.current = s;
    setSizeState(s);
  }, []);

  useEffect(() => { apply(size); }, [apply, size]);
  useEffect(() => {
    const on = () => apply(sizeRef.current);
    window.addEventListener('resize', on);
    return () => { window.removeEventListener('resize', on); publish(null); };
  }, [apply, publish]);

  /** Choose the size to snap to from where the drag ended and how fast it was moving. */
  const snapFor = useCallback((h: number, velocity: number): SheetSize => {
    const hs = heights();
    const order: SheetSize[] = ['min', 'peek', 'full'];
    if (Math.abs(velocity) > FLICK) {
      // velocity < 0 means the finger moved up (the sheet grows).
      const bigger = order.find((s) => hs[s] > h + 4);
      const smaller = [...order].reverse().find((s) => hs[s] < h - 4);
      return velocity < 0 ? (bigger ?? 'full') : (smaller ?? 'min');
    }
    return order.reduce((best, s) => (Math.abs(hs[s] - h) < Math.abs(hs[best] - h) ? s : best), 'peek' as SheetSize);
  }, [heights]);

  // Shared drag state for the handle (pointer events) and the body (touch events).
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
    const dt = Math.max(1, now - d.lastT);
    d.v = 0.7 * ((y - d.lastY) / dt) + 0.3 * d.v;
    d.lastY = y;
    d.lastT = now;
  }, [sheetRef, heights, publish]);

  const end = useCallback(() => {
    const d = drag.current;
    const sheet = sheetRef.current;
    drag.current = null;
    if (!d || !sheet) return;
    sheet.classList.remove('is-dragging');
    const moved = Math.abs(d.lastY - d.startY) > TAP_SLOP;
    if (!moved) return;
    justDragged.current = true;
    window.setTimeout(() => { justDragged.current = false; }, 50);
    const next = snapFor(sheet.getBoundingClientRect().height, d.v);
    if (next === sizeRef.current) apply(next);
    setSize(next);
  }, [sheetRef, snapFor, apply, setSize]);

  // Handle + header: pointer events (they have touch-action: none, so the browser never scrolls them).
  const grabProps = phone ? {
    onPointerDown: (e: React.PointerEvent) => {
      if (e.button !== 0) return;
      // Links and buttons in the header keep working as taps.
      if (e.target instanceof Element && e.target.closest('a, button:not(.sheet-handle)')) return;
      (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
      begin(e.clientY);
    },
    onPointerMove: (e: React.PointerEvent) => { if (drag.current) move(e.clientY); },
    onPointerUp: () => end(),
    onPointerCancel: () => end(),
  } : {};

  /** Tap on the handle or header: step min → peek → full → peek. */
  const toggle = useCallback(() => {
    if (justDragged.current) return;
    const s = sizeRef.current;
    setSize(s === 'min' ? 'peek' : s === 'peek' ? 'full' : 'peek');
  }, [setSize]);

  // Body: grow the sheet on an upward swipe until it is full; shrink it on a downward swipe at the top.
  useEffect(() => {
    const body = bodyRef.current;
    if (!phone || !body) return;
    let startX = 0;
    let startY = 0;
    let mode: 'undecided' | 'sheet' | 'scroll' = 'scroll';
    const skip = (t: EventTarget | null) =>
      t instanceof Element && Boolean(t.closest('input, textarea, select, [data-no-sheet-drag], .chat-form'));
    const onStart = (e: TouchEvent) => {
      if (e.touches.length !== 1 || skip(e.target)) { mode = 'scroll'; return; }
      startX = e.touches[0].clientX;
      startY = e.touches[0].clientY;
      mode = 'undecided';
    };
    const onMove = (e: TouchEvent) => {
      const t = e.touches[0];
      if (mode === 'undecided') {
        const dx = t.clientX - startX;
        const dy = t.clientY - startY;
        if (Math.abs(dy) < TAP_SLOP && Math.abs(dx) < TAP_SLOP) return;
        if (Math.abs(dx) > Math.abs(dy)) { mode = 'scroll'; return; }
        const growing = dy < 0 && sizeRef.current !== 'full';
        const shrinking = dy > 0 && body.scrollTop <= 0;
        if (growing || shrinking) { mode = 'sheet'; begin(startY); } else { mode = 'scroll'; return; }
      }
      if (mode === 'sheet') {
        e.preventDefault();
        move(t.clientY);
      }
    };
    const onEnd = () => { if (mode === 'sheet') end(); mode = 'scroll'; };
    body.addEventListener('touchstart', onStart, { passive: true });
    body.addEventListener('touchmove', onMove, { passive: false });
    body.addEventListener('touchend', onEnd);
    body.addEventListener('touchcancel', onEnd);
    return () => {
      body.removeEventListener('touchstart', onStart);
      body.removeEventListener('touchmove', onMove);
      body.removeEventListener('touchend', onEnd);
      body.removeEventListener('touchcancel', onEnd);
    };
  }, [phone, bodyRef, begin, move, end]);

  return { phone, size, setSize, toggle, grabProps };
}
