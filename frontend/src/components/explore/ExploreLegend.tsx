// The legend on the map, for the crime map and for Home: what the colors mean (the block score, 0 to 100), and the hour they are drawn for.
// The label of the hour pops a little each time the hour changes, so a choice made in the panel is seen on the map too.

import type { ReactNode } from 'react';
import type { DayType } from '../../api';
import { bandOfHour, hourLabel, isDarkHour } from '../../lib/clock';
import { daysWord } from '../../lib/insights';
import { SCORE_DARK, SCORE_LIGHT } from '../../lib/map/style';
import BandChip from '../dial/BandChip';
import { Floating, LevelBadge } from '../ui';

interface Props {
  hour: number;
  dayType: DayType;
  /** What the lens counts, for example "Crimes against people on foot". */
  lensLabel: string;
  /** Replaces the line at the bottom. */
  note?: ReactNode;
}

export default function ExploreLegend({ hour, dayType, lensLabel, note }: Props) {
  const ramp = isDarkHour(hour) ? SCORE_DARK : SCORE_LIGHT;
  const stops = ramp.map(([v, c]) => `${c} ${v}%`).join(', ');
  return (
    <Floating>
      <div className="legend">
        <div className="legend-title">Block score<BandChip key={hour} band={bandOfHour(hour)} label={hourLabel(hour)} /></div>
        <div className="legend-sub">{lensLabel} · {daysWord(dayType)}</div>
        <div className="legend-ramp" style={{ background: `linear-gradient(90deg, ${stops})` }} />
        <div className="legend-scale"><span>0 fewer reports</span><span>100 more</span></div>
        <div className="legend-levels legend-row"><LevelBadge level="elevated" text="Elevated" /><LevelBadge level="high" text="High" /></div>
        <div className="legend-note">{note ?? 'Hover or tap a block for its score. Rings: highest-scoring blocks.'}</div>
      </div>
    </Floating>
  );
}
