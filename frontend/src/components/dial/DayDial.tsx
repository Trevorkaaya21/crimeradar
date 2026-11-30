// The Day Dial: a 24-hour clock face. Noon is at the top and midnight at the bottom, like the sun. The four parts of the day are four wedges,
// the rim has a tick for each hour, and a pointer shows the chosen hour. A honey dot is "now"; a red mark on the rim is the busiest hour
// for the chosen lens. Tap or drag round the dial to choose an hour. It is also a slider for the keyboard (arrow keys, 1 hour each) and
// for screen readers. The keys above it (components/dial/TimeCard.tsx) choose the part of the day; a wedge lights up when its key is under
// the pointer, and the other way round. The shapes are in lib/dial.ts. Styles: styles/dial.css.

import { useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { bandOfHour, hourLabel, type Band } from '../../lib/clock';
import {
  BAND_HOURS, BAND_LABEL, DIAL_ORDER, angleOfHour, bandMidAngle, bandStartAngle, hourAtAngle, polar, turnTo, wedgePath,
} from '../../lib/dial';
import { BAND_ICON, SvgIcon } from '../ui';

// The board is 240 x 240 and its middle is (120, 120). The numbers below are in board units.
const BOARD = 240;
const C = BOARD / 2;
const HUB = 32;      // the inner edge of the wedges
const REACH = 68;    // the outer edge of the wedges
const RIM = 106;     // the edge of the paper disc
const GAP = 4;       // degrees of paper between two wedges
const ROUND = 6;     // the radius of the rounded corners of a wedge
const ICON = 22;
const LABEL_R = 85;  // where the hour names (12 PM, 6 PM, 12 AM, 6 AM) are written

/** One tick for each hour round the rim, longer at 6, 12, 18 and 24 hours: the bezel of the radar. */
const TICKS = Array.from({ length: 24 }, (_, h) => {
  const a = angleOfHour(h);
  const [x0, y0] = polar(C, C, RIM - 2 - (h % 6 === 0 ? 7 : h % 3 === 0 ? 5 : 3), a);
  const [x1, y1] = polar(C, C, RIM - 2, a);
  return { h, big: h % 6 === 0, d: `M ${x0.toFixed(1)} ${y0.toFixed(1)} L ${x1.toFixed(1)} ${y1.toFixed(1)}` };
});

const CARDINALS = [12, 18, 0, 6].map((h) => {
  const [x, y] = polar(C, C, LABEL_R, angleOfHour(h));
  return { h, x, y, text: hourLabel(h) };
});

function Wedge({ b, on, hot, onHot }: { b: Band; on: boolean; hot: boolean; onHot?: (on: boolean) => void }) {
  const start = bandStartAngle(b);
  const [ix, iy] = polar(C, C, (HUB + REACH) / 2 - 1, bandMidAngle(b));   // the icon sits in the middle of the wedge
  return (
    <g className={`dial-wedge${on ? ' is-on' : ''}${hot ? ' is-hot' : ''}`} data-band={b} data-dial-band={b}
      onPointerEnter={(e) => { if (e.pointerType === 'mouse') onHot?.(true); }} onPointerLeave={() => onHot?.(false)}>
      <title>{`${BAND_LABEL[b]}, ${BAND_HOURS[b]}. Tap to choose a time.`}</title>
      <path d={wedgePath(C, C, HUB, REACH, start + GAP / 2, start + 90 - GAP / 2, ROUND)} />
      <SvgIcon name={BAND_ICON[b]} x={ix - ICON / 2} y={iy - ICON / 2} size={ICON} className="dial-ico" />
    </g>
  );
}

interface Props {
  /** The chosen hour, 0 to 23. */
  hour: number;
  onHour: (hour: number) => void;
  /** Seattle time now: the honey dot on the rim. */
  now: { hour: number; minute: number };
  /** The busiest hour for the chosen lens and day type: a red mark on the rim (null when it is not known). */
  peak: number | null;
  /** The part of the day under the pointer or the keyboard focus on its key: its wedge lights up. */
  hot?: Band | null;
  /** The pointer is on a wedge (or has left it: null). */
  onHot?: (b: Band | null) => void;
  className?: string;
}

export default function DayDial({ hour, onHour, now, peak, hot = null, onHot, className }: Props) {
  const [dragging, setDragging] = useState(false);
  const band = bandOfHour(hour);

  // The pointer turns to the middle of the chosen hour (to the exact time when it is the hour it is now). It keeps its own turn
  // count, so it takes the short way round. The number it gets is the same every time it is drawn.
  const nowAngle = angleOfHour(now.hour + now.minute / 60);
  const aim = hour === now.hour ? nowAngle : angleOfHour(hour + 0.5);
  const turned = useRef(aim);
  turned.current = turnTo(turned.current, aim);

  // A tap or a drag on the dial chooses the hour under the finger. The hub in the middle is not an hour.
  const pick = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const dx = e.clientX - (box.left + box.width / 2);
    const dy = e.clientY - (box.top + box.height / 2);
    if (Math.hypot(dx, dy) < HUB * (box.width / BOARD)) return;
    const h = hourAtAngle((Math.atan2(dx, -dy) * 180) / Math.PI);
    if (h !== hour) onHour(h);
  };

  // The keyboard: the arrow keys move one hour, Page Up and Page Down six, Home and End go to the first and the last hour.
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 6, PageDown: -6 }[e.key];
    if (step !== undefined) onHour((((hour + step) % 24) + 24) % 24);
    else if (e.key === 'Home') onHour(0);
    else if (e.key === 'End') onHour(23);
    else return;
    e.preventDefault();
  };

  const [bx, by] = polar(C, C, RIM, nowAngle);
  const peakStart = peak === null ? null : angleOfHour(peak);
  return (
    <div className={`dial${dragging ? ' is-dragging' : ''}${className ? ` ${className}` : ''}`} role="slider" tabIndex={0}
      aria-label="Hour of the day" aria-orientation="horizontal" aria-valuemin={0} aria-valuemax={23} aria-valuenow={hour}
      aria-valuetext={`${hourLabel(hour)}, ${BAND_LABEL[band].toLowerCase()}${hour === now.hour ? ', now' : ''}`} onKeyDown={onKey}>
      <svg viewBox={`0 0 ${BOARD} ${BOARD}`} aria-hidden="true" focusable="false"
        onPointerDown={(e) => {
          // The dial keeps the drag even when the finger leaves it. If the browser cannot do that, a drag on the dial still works.
          try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* no capture */ }
          setDragging(true);
          pick(e);
        }}
        onPointerMove={(e) => { if (e.buttons === 1) pick(e); }}
        onPointerUp={() => setDragging(false)} onPointerCancel={() => setDragging(false)}>
        <circle className="dial-disc" cx={C} cy={C} r={RIM} />
        <path className="dial-dusk" d={wedgePath(C, C, 0, RIM, 90, 270)} />
        {TICKS.map((t) => <path key={t.h} className={`dial-tick${t.big ? ' is-big' : ''}`} d={t.d} />)}
        {/* The busiest hour of the chosen lens is a red part of the bezel. */}
        {peakStart !== null && (
          <path className="dial-peak" d={wedgePath(C, C, RIM - 10, RIM - 2, peakStart, peakStart + 15)}>
            <title>{`Busiest hour: ${hourLabel(peak ?? 0)}`}</title>
          </path>
        )}
        {DIAL_ORDER.map((b) => (
          <Wedge key={b} b={b} on={band === b} hot={hot === b} onHot={(on) => onHot?.(on ? b : null)} />
        ))}
        {CARDINALS.map((c) => <text key={c.h} className="dial-hour" x={c.x} y={c.y}>{c.text}</text>)}
        <g data-band={band}>
          <circle className="dial-hub" cx={C} cy={C} r={HUB} />
          <SvgIcon name={BAND_ICON[band]} x={C - 13} y={C - 13} size={26} className="dial-hub-ico" />
        </g>
        <circle className="dial-blip-halo" cx={bx} cy={by} r={6} />
        <circle className="dial-blip" cx={bx} cy={by} r={5.6} />
        <g className="dial-pointer" style={{ transform: `rotate(${turned.current}deg)`, transformOrigin: `${C}px ${C}px` }}>
          {/* On the first look the pointer swings a little, once, to show that the dial can be turned. */}
          {/* It sits outside the rim, beyond the honey dot, so the two never cover each other when the chosen hour is now. */}
          <g className="dial-nudge"><path d={`M ${C} ${C - RIM - 8} L ${C - 7} ${C - RIM - 20} L ${C + 7} ${C - RIM - 20} Z`} /></g>
        </g>
      </svg>
    </div>
  );
}
