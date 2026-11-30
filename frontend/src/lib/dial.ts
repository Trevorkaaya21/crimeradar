// The Day Dial (Home and the crime map): the shapes and the numbers of a 24-hour clock face. No React in this file; the tests are in
// tests/dial.test.ts. Noon is at the top and midnight at the bottom, like the sun in the sky. Morning is the top left, afternoon the
// top right, evening the bottom right and night the bottom left. An angle is in degrees, clockwise from the top.

import type { Band } from './clock';

/** The times of day in the order they sit on the dial, clockwise from the top left. */
export const DIAL_ORDER: readonly Band[] = [1, 2, 3, 0];

export const BAND_LABEL: Record<Band, string> = { 0: 'Night', 1: 'Morning', 2: 'Afternoon', 3: 'Evening' };
export const BAND_HOURS: Record<Band, string> = { 0: '12 AM–6 AM', 1: '6 AM–12 PM', 2: '12 PM–6 PM', 3: '6 PM–12 AM' };
/** The hour a key chooses: the middle of its part of the day (the key of the part it is now chooses the hour it is now). */
export const BAND_PICK_HOUR: Record<Band, number> = { 0: 3, 1: 9, 2: 15, 3: 21 };

const turn = (deg: number) => ((deg % 360) + 360) % 360;
const bandOf = (hour: number): Band => Math.floor((((hour % 24) + 24) % 24) / 6) as Band;

/** The angle of an hour of the day: 12 is at the top (0), 18 at the right (90), 24 at the bottom (180) and 6 at the left (270). */
export const angleOfHour = (hour: number): number => turn(((hour - 12) / 24) * 360);
/** The hour (0 to 23) under an angle. */
export const hourAtAngle = (deg: number): number => Math.floor((turn(deg) / 360) * 24 + 12) % 24;
/** The first edge of a time of day (clockwise). */
export const bandStartAngle = (b: Band): number => angleOfHour(b * 6);
/** The middle of a time of day. */
export const bandMidAngle = (b: Band): number => angleOfHour(b * 6 + 3);
/** The time of day under an angle. */
export const bandAtAngle = (deg: number): Band => bandOf(hourAtAngle(deg));

/** A point on a circle. */
export function polar(cx: number, cy: number, r: number, deg: number): [number, number] {
  const a = (deg * Math.PI) / 180;
  return [cx + r * Math.sin(a), cy - r * Math.cos(a)];
}

/**
 * The path of a ring segment between two radii and two angles (the second angle is clockwise from the first).
 * With `round` above 0, the four corners are rounded with that radius.
 */
export function wedgePath(cx: number, cy: number, r0: number, r1: number, a0: number, a1: number, round = 0): string {
  const f = (p: [number, number]) => `${+p[0].toFixed(2)} ${+p[1].toFixed(2)}`;
  const large = a1 - a0 > 180 ? 1 : 0;
  if (!(round > 0)) {
    return `M ${f(polar(cx, cy, r1, a0))} A ${r1} ${r1} 0 ${large} 1 ${f(polar(cx, cy, r1, a1))} L ${f(polar(cx, cy, r0, a1))} A ${r0} ${r0} 0 ${large} 0 ${f(polar(cx, cy, r0, a0))} Z`;
  }
  // A corner circle touches a straight edge and an arc. Its middle is at the distance (r1 - c) from the center of the dial for an outer
  // corner and (r0 + c) for an inner one. These are the angles, and the distances along the edge, where the circles touch.
  const c = Math.min(round, (r1 - r0) / 2 - 0.01);
  const toDeg = (rad: number) => (rad * 180) / Math.PI;
  const dOut = toDeg(Math.asin(c / (r1 - c)));
  const dIn = toDeg(Math.asin(c / (r0 + c)));
  const eOut = Math.sqrt((r1 - c) ** 2 - c ** 2);
  const eIn = Math.sqrt((r0 + c) ** 2 - c ** 2);
  return [
    `M ${f(polar(cx, cy, r1, a0 + dOut))}`,
    `A ${r1} ${r1} 0 ${large} 1 ${f(polar(cx, cy, r1, a1 - dOut))}`,
    `A ${c} ${c} 0 0 1 ${f(polar(cx, cy, eOut, a1))}`,
    `L ${f(polar(cx, cy, eIn, a1))}`,
    `A ${c} ${c} 0 0 1 ${f(polar(cx, cy, r0, a1 - dIn))}`,
    `A ${r0} ${r0} 0 ${large} 0 ${f(polar(cx, cy, r0, a0 + dIn))}`,
    `A ${c} ${c} 0 0 1 ${f(polar(cx, cy, eIn, a0))}`,
    `L ${f(polar(cx, cy, eOut, a0))}`,
    `A ${c} ${c} 0 0 1 ${f(polar(cx, cy, r1, a0 + dOut))}`,
    'Z',
  ].join(' ');
}

/** The angle to turn the pointer to, so that it takes the short way round and never spins nearly a full turn. */
export function turnTo(from: number, to: number): number {
  return from + ((((to - from) % 360) + 540) % 360) - 180;
}
