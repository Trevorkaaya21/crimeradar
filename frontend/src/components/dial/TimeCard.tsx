// The time as a card. At the top are four keys with a name and a color: Morning, Afternoon, Evening and Night. Under them the Day Dial
// shows the chosen hour as a picture (it can be tapped, dragged and moved with the arrow keys), and the words say which hour it is,
// whether it is the busiest one, and whether the day is a weekday or a weekend. The keys and the dial are linked: point at one and the
// other lights up. Home and the crime map both use this card. The screen owns the choice.

import { useEffect, useId, useState } from 'react';
import type { DayType } from '../../api';
import { bandOfHour, hourLabel, seattleClock, type Band } from '../../lib/clock';
import { BAND_HOURS, BAND_LABEL, BAND_PICK_HOUR, DIAL_ORDER } from '../../lib/dial';
import { BAND_ICON, Icon } from '../ui';
import DayDial from './DayDial';

/** Seattle time. It looks every 20 seconds and changes only when the minute changes. */
function useSeattleNow() {
  const [t, setT] = useState(seattleClock);
  useEffect(() => {
    const id = window.setInterval(() => setT((p) => { const n = seattleClock(); return n.hour === p.hour && n.minute === p.minute && n.weekend === p.weekend ? p : n; }), 20000);
    return () => window.clearInterval(id);
  }, []);
  return t;
}

interface Props {
  hour: number;
  dayType: DayType;
  onHour: (hour: number) => void;
  onDayType: (d: DayType) => void;
  /** Back to the hour and day type of right now. */
  onNow: () => void;
  /** The busiest hour for the chosen lens and day type (null until the API has said). */
  peak: number | null;
  /** "Play the day" shows only when the screen gives both of these. */
  playing?: boolean;
  onPlaying?: (on: boolean) => void;
}

export default function TimeCard({ hour, dayType, onHour, onDayType, onNow, peak, playing = false, onPlaying }: Props) {
  const now = useSeattleNow();
  const group = useId();
  const dayGroup = useId();
  // The part of the day under the pointer (or the keyboard focus), in the keys or on the dial. Both show it.
  const [hot, setHot] = useState<Band | null>(null);

  const band = bandOfHour(hour);
  const nowBand = bandOfHour(now.hour);
  const nowDay: DayType = now.weekend ? 'weekend' : 'weekday';
  const isNow = hour === now.hour && dayType === nowDay;

  return (
    <section className="timecard" aria-label="Time" data-band={band}>
      <div className="tc-keys" role="radiogroup" aria-label="Choose a time of day" onPointerLeave={() => setHot(null)}>
        {DIAL_ORDER.map((b) => {
          const isNowBand = b === nowBand;
          return (
            <label key={b} className={`tc-key${hot === b ? ' is-hot' : ''}`} data-band={b} title={isNowBand ? `Now: Seattle ${hourLabel(now.hour)}` : BAND_HOURS[b]}
              onPointerEnter={(e) => { if (e.pointerType === 'mouse') setHot(b); }}>
              <input type="radio" name={group} checked={band === b} aria-label={`${BAND_LABEL[b]}, ${BAND_HOURS[b]}${isNowBand ? ', now' : ''}`}
                onChange={() => onHour(isNowBand ? now.hour : BAND_PICK_HOUR[b])}
                onFocus={(e) => setHot(e.currentTarget.matches(':focus-visible') ? b : null)} onBlur={() => setHot(null)} />
              <span className="tc-face">
                <span className="tc-ico"><Icon name={BAND_ICON[b]} className="icon-sm" /></span>
                <span className="tc-name">{BAND_LABEL[b]}</span>
              </span>
              {/* The honey dot of "now" is the same dot as the one on the rim of the dial. */}
              {isNowBand && <i className="tc-now" aria-hidden="true">Now</i>}
            </label>
          );
        })}
      </div>

      <DayDial hour={hour} onHour={onHour} now={now} peak={peak} hot={hot} onHot={setHot} />

      <div className="timecard-live">
        <div className="timecard-says" role="status">
          <span className="timecard-top">
            <b className="timecard-name">{hourLabel(hour)}</b>
            {!isNow && (
              <button type="button" className="tc-nowlink" onClick={onNow} title={`Back to now: Seattle ${hourLabel(now.hour)}`}>
                <i className="now-dot" aria-hidden="true" />Now
              </button>
            )}
          </span>
          <span className="timecard-hours"><span>{BAND_LABEL[band]}</span><span className="sr-only">, </span><span>{BAND_HOURS[band]}</span></span>
          {peak !== null && (hour === peak
            ? <span className="timecard-tag is-busiest"><Icon name="alert" className="icon-sm" />Busiest hour</span>
            : <button type="button" className="tc-pill tc-busiest" onClick={() => onHour(peak)} title="Jump to the busiest hour">
              <Icon name="alert" className="icon-sm" />Busiest: {hourLabel(peak)}
            </button>)}
        </div>
      </div>

      {/* The foot is a row under the dial, so that the day choice and "Play the day" have the full width of the card. */}
      <div className="timecard-foot">
        <div className="tc-days" role="radiogroup" aria-label="Day of the week">
          {(['weekday', 'weekend'] as const).map((d) => (
            <label key={d} className="tc-day">
              <input type="radio" name={dayGroup} checked={dayType === d} onChange={() => onDayType(d)} />
              <span>{d === 'weekday' ? 'Weekday' : 'Weekend'}</span>
            </label>
          ))}
        </div>

        {onPlaying
          ? (
            <button type="button" className="tc-pill tc-play" aria-pressed={playing} title="Play the day: watch the crime map move through 24 hours" onClick={() => onPlaying(!playing)}>
              <Icon name={playing ? 'pause' : 'play'} className="icon-sm" />{playing ? 'Stop' : 'Play the day'}
            </button>
          )
          : <span className="timecard-hint">Tap the clock or a key to choose the hour</span>}
      </div>
    </section>
  );
}
