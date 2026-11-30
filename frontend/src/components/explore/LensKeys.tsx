// The lens keys: what the crime map shows. Only the crimes that matter for what you are doing: walking (crimes against people on foot),
// parking (car break-ins and thefts) or home (burglary). They are the same kind of key as the time of day, in spruce. Under them one line
// says what the lens counts and when it peaks.

import { useId } from 'react';
import type { DayType, Lens, RiskMeta } from '../../api';
import { hourLabel } from '../../lib/clock';
import { LENSES } from '../../lib/exploreStore';
import { LENS_NAME, daysWord } from '../../lib/insights';
import { Icon } from '../ui';

export const LENS_ICON: Record<Lens, string> = { walk: 'walk', park: 'car', home: 'home' };

interface Props {
  lens: Lens;
  onLens: (l: Lens) => void;
  dayType: DayType;
  meta: RiskMeta | null;
}

export default function LensKeys({ lens, onLens, dayType, meta }: Props) {
  const group = useId();
  const labelOf = (k: Lens) => meta?.lenses.find((l) => l.key === k)?.label ?? null;
  const here = meta?.lenses.find((l) => l.key === lens);
  return (
    <div className="lens-keys">
      {/* The lens keys use the spruce of the app (data-band="all" is the spruce tone of dial.css). */}
      <div className="tc-keys is-three" role="radiogroup" aria-label="What to show on the map">
        {LENSES.map((k) => (
          <label key={k} className="tc-key" data-band="all" title={labelOf(k) ?? LENS_NAME[k]}>
            <input type="radio" name={group} checked={lens === k} onChange={() => onLens(k)} aria-label={`${LENS_NAME[k]}: ${labelOf(k) ?? ''}`.trim()} />
            <span className="tc-face">
              <span className="tc-ico"><Icon name={LENS_ICON[k]} className="icon-sm" /></span>
              <span className="tc-name">{LENS_NAME[k]}</span>
            </span>
          </label>
        ))}
      </div>
      <p className="lens-line" aria-live="polite">
        <b>{here?.label ?? 'Loading the lenses…'}</b>
        {here && ` · busiest around ${hourLabel(here.peakHour[dayType])} on ${daysWord(dayType)}`}
      </p>
    </div>
  );
}
