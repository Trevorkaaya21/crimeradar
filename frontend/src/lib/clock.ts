// Seattle clock: the crime data and the API use Seattle local time.

/** The four parts of a day: 0 night (12 AM to 6 AM), 1 morning, 2 afternoon, 3 evening. */
export type Band = 0 | 1 | 2 | 3;

const SEATTLE_FMT = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/Los_Angeles', hour: 'numeric', minute: 'numeric', weekday: 'short', hourCycle: 'h23',
});

export function seattleClock(date = new Date()): { hour: number; minute: number; weekend: boolean } {
  const parts = SEATTLE_FMT.formatToParts(date);
  const hour = Number(parts.find((p) => p.type === 'hour')?.value ?? 0) % 24;
  const minute = Number(parts.find((p) => p.type === 'minute')?.value ?? 0);
  const day = parts.find((p) => p.type === 'weekday')?.value ?? '';
  return { hour, minute, weekend: day === 'Sat' || day === 'Sun' };
}

export const bandOfHour = (hour: number): Band => Math.floor((((hour % 24) + 24) % 24) / 6) as Band;
/** Evening and night (6 PM to 6 AM) use the dusk palette of the map. */
export const isDarkHour = (hour: number) => hour < 6 || hour >= 18;

export function clockLabel(hour: number, minute = 0): string {
  const h12 = ((hour + 11) % 12) + 1;
  return `${h12}:${String(minute).padStart(2, '0')} ${hour < 12 ? 'AM' : 'PM'}`;
}

/** "9 PM" */
export const hourLabel = (hour: number): string => {
  const h12 = ((hour + 11) % 12) + 1;
  return `${h12} ${hour < 12 ? 'AM' : 'PM'}`;
};

/** The Home greeting. It changes at the same hours as the four parts of the day, so it never disagrees with them. */
export function greeting(hour: number): string {
  if (hour < 6) return 'Hello';
  if (hour < 12) return 'Good morning';
  if (hour < 18) return 'Good afternoon';
  return 'Good evening';
}

/** Today's (or a later day's) date in Seattle as YYYY-MM-DD. */
export function seattleDate(addDays = 0, now = new Date()): string {
  // Today's date in Seattle, then whole calendar days (adding 24 hours gave the wrong date around midnight on the two
  // nights a year the clocks change).
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'America/Los_Angeles', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(now);
  const get = (t: string) => Number(parts.find((p) => p.type === t)?.value ?? 0);
  const day = new Date(Date.UTC(get('year'), get('month') - 1, get('day') + addDays));
  return day.toISOString().slice(0, 10);
}

/**
 * A departure for the API: "now", or the next occurrence of HH:MM in Seattle as a local ISO date-time
 * (today if it is still ahead, otherwise tomorrow).
 */
export function leaveAtIso(time: string | null): string {
  if (!time) return 'now';
  const [h, m] = time.split(':').map(Number);
  const now = seattleClock();
  const later = h * 60 + m >= now.hour * 60 + now.minute - 1;
  return `${seattleDate(later ? 0 : 1)}T${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
}

/** The next quarter hour in Seattle, as HH:MM (the default for "Leave at"). */
export function nextQuarter(): string {
  const { hour, minute } = seattleClock();
  const total = (hour * 60 + Math.ceil((minute + 1) / 15) * 15) % 1440;
  return `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
}

/** "HH:MM" from an API local ISO date-time like 2026-11-28T21:30. */
export const timeOfIso = (iso: string) => iso.slice(11, 16);
