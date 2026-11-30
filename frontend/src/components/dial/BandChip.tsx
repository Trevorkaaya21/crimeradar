// A small colored label for a part of the day. It has the color and the icon of that part of the day on the Day Dial, so the map
// legend visibly belongs to the dial that chose it.

import type { Band } from '../../lib/clock';
import { BAND_ICON, Icon } from '../ui';

export default function BandChip({ band, label }: { band: Band; label: string }) {
  return (
    <span className="band-chip" data-band={String(band)}>
      <Icon name={BAND_ICON[String(band)]} className="icon-sm" />{label}
    </span>
  );
}
