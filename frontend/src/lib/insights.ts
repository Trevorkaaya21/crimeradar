// The highlights of the crime map: a few plain sentences about what the numbers say for the lens, the day type and the hour that are
// chosen, plus the honest labels the data needs ("a low score means fewer reports, not that a place is safe"). Pure functions, so they
// can be tested (tests/insights.test.ts). The cards are drawn in components/explore/Highlights.tsx.
//
// The words never rank or label a neighborhood: scores describe reported crime at a place and a time.

import type { DayType, Lens, Level, RiskMeta } from '../api';
import { bandOfHour, hourLabel, type Band } from './clock.ts';

export type InsightIcon = { kind: 'band'; band: Band } | { kind: 'name'; name: string };
export type Visual =
  | { kind: 'level'; level: Level }
  | { kind: 'meters'; rows: { label: string; value: number; on: boolean }[] };
export type InsightAction = { kind: 'hour'; hour: number } | { kind: 'lens'; lens: Lens } | { kind: 'about' };

export interface Insight {
  id: string;
  icon: InsightIcon;
  /** A small label above the title. */
  kicker: string;
  title: string;
  body: string;
  /** What a tap does, in two or three words. */
  hint: string;
  visual?: Visual;
  action: InsightAction;
}

export interface InsightInput {
  meta: RiskMeta;
  lens: Lens;
  dayType: DayType;
  hour: number;
  /** The blocks on the map at this hour (null until the map has loaded). */
  blocks: { high: number; elevated: number } | null;
}

export const LENS_NAME: Record<Lens, string> = { walk: 'Walk', park: 'Park', home: 'Home' };
const NEXT_LENS: Record<Lens, Lens> = { walk: 'park', park: 'home', home: 'walk' };
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const daysWord = (d: DayType) => (d === 'weekend' ? 'weekends' : 'weekdays');

/** "Nov 2024" from an ISO date. */
export function monthYear(iso: string): string {
  const [y, m] = iso.slice(0, 7).split('-').map(Number);
  return `${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][(m || 1) - 1]} ${y}`;
}

export function makeInsights({ meta, lens, dayType, hour, blocks }: InsightInput): Insight[] {
  const here = meta.lenses.find((l) => l.key === lens);
  if (!here) return [];
  const out: Insight[] = [];
  const peak = here.peakHour[dayType];

  out.push({
    id: 'peak', icon: { kind: 'band', band: bandOfHour(peak) }, kicker: 'Busiest hour',
    title: `${hourLabel(peak)} is the busiest hour`,
    body: `${cap(here.label)} are reported most around ${hourLabel(peak)} on ${daysWord(dayType)}.`,
    hint: hour === peak ? 'You are looking at it' : `Show ${hourLabel(peak)}`,
    action: { kind: 'hour', hour: peak },
  });

  if (blocks) {
    const n = blocks.high;
    out.push({
      id: 'blocks', icon: { kind: 'name', name: 'octagon' }, kicker: `At ${hourLabel(hour)}`,
      title: n === 0 ? 'No high-score blocks' : `${n} high-score ${n === 1 ? 'block' : 'blocks'}`,
      body: n === 0
        ? `At this hour no block reaches the high level for ${here.label.toLowerCase()}. ${blocks.elevated} ${blocks.elevated === 1 ? 'block is' : 'blocks are'} elevated.`
        : `${blocks.elevated} more ${blocks.elevated === 1 ? 'block is' : 'blocks are'} elevated. A block is about 220 m wide.`,
      visual: { kind: 'level', level: n === 0 ? 'low' : 'high' },
      hint: 'How the score works', action: { kind: 'about' },
    });
  }

  if (here.redactedShare >= 0.05) {
    const pct = Math.round(here.redactedShare * 100);
    out.push({
      id: 'hidden', icon: { kind: 'name', name: 'info' }, kicker: 'What the data cannot show',
      title: `${pct}% of these reports have no place`,
      body: 'The city hides where these crimes happened, to protect victims, so they are not on this map.',
      visual: { kind: 'meters', rows: [{ label: 'Hidden', value: here.redactedShare, on: true }, { label: 'On the map', value: 1 - here.redactedShare, on: false }] },
      hint: 'About the numbers', action: { kind: 'about' },
    });
  }

  out.push({
    id: 'lowscore', icon: { kind: 'name', name: 'shield' }, kicker: 'Read it right',
    title: 'A low score is not a safe place',
    body: 'It means fewer reports. The map shows crime that was reported, not all crime.',
    hint: 'About the numbers', action: { kind: 'about' },
  });

  const other = meta.lenses.find((l) => l.key === NEXT_LENS[lens]);
  if (other) {
    out.push({
      id: `lens-${other.key}`, icon: { kind: 'band', band: bandOfHour(other.peakHour[dayType]) }, kicker: 'Try another view',
      title: `${LENS_NAME[other.key]} crimes peak at ${hourLabel(other.peakHour[dayType])}`,
      body: `${cap(other.label)}, on ${daysWord(dayType)}.`,
      hint: `Show ${LENS_NAME[other.key].toLowerCase()}`, action: { kind: 'lens', lens: other.key },
    });
  }

  out.push({
    id: 'window', icon: { kind: 'name', name: 'history' }, kicker: 'Where it comes from',
    title: `${meta.history.years} years of police reports`,
    body: `Seattle Police, ${monthYear(meta.history.from)} to ${monthYear(meta.history.to)}. The newest 14 days are left out: reports are still arriving.`,
    hint: 'About the numbers', action: { kind: 'about' },
  });
  return out;
}
