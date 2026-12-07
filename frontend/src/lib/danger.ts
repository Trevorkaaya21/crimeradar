// Danger alerts: a warning before the traveller enters a high-score block, with a tip for the way of travel.
// On a trip the high blocks come from the route (its high stretches, from POST /api/routes). With no trip they come from the
// block under the person's position (the heatmap of the hour). The banner itself is a React component (components/Overlays.tsx).

import type { Mode } from '../api';
import type { LevelSpan } from './trip';

const TIPS: Record<Mode, string> = {
  walk: 'Stay on busy, well-lit streets and keep your phone out of sight.',
  bike: 'Stay on main streets and keep moving; lock your bike where people can see it.',
  car: 'Keep the doors locked, and park where people can see your car.',
};

/** The warning comes this many meters before a high stretch begins. */
export const WARN_AHEAD_M = 120;

export interface DangerNotice { id: number; title: string; text: string; area: string; ahead: boolean }
export interface Cooldowns { areaCooldown?: number; globalCooldown?: number }

export class DangerAlerts {
  private warned = new Map<string, number>();
  private lastAt = 0;
  private ctx: AudioContext | null = null;
  private seq = 0;
  sound = true;
  private show: (n: DangerNotice) => void;

  // No "private show" in the parameter list: Node strips types for the tests and does not accept that form.
  constructor(show: (n: DangerNotice) => void) {
    this.show = show;
  }

  reset() {
    this.warned.clear();
    this.lastAt = 0;
  }

  /** On a trip: is the traveller inside a high stretch, or less than 120 m before one? `d` is the distance from the start of the route. */
  onRoute(d: number, high: readonly LevelSpan[], mode: Mode, cooldowns: Cooldowns = {}): DangerNotice | null {
    for (let i = 0; i < high.length; i++) {
      const span = high[i];
      if (d > span.to) continue;                       // behind the traveller
      if (span.from - d > WARN_AHEAD_M) break;         // the stretches are in order along the route: the rest are farther
      return this.warn(`stretch${i}`, span.from > d ? 'ahead' : 'inside', `High block ${i + 1}`, mode, cooldowns);
    }
    return null;
  }

  /** With no trip: the block under the person is high at this hour. `cell` is the number of the block. */
  here(cell: number, mode: Mode, cooldowns: Cooldowns = {}): DangerNotice | null {
    return this.warn(`cell${cell}`, 'inside', 'This block', mode, cooldowns);
  }

  /** Show the alert unless this place was announced recently. */
  private warn(key: string, kind: 'ahead' | 'inside', area: string, mode: Mode, { areaCooldown = 120000, globalCooldown = 15000 }: Cooldowns): DangerNotice | null {
    const now = Date.now();
    const last = this.warned.get(key);
    if (last !== undefined && now - last < areaCooldown) return null;
    if (this.lastAt && now - this.lastAt < globalCooldown) return null;
    this.warned.set(key, now);
    this.lastAt = now;
    const ahead = kind === 'ahead';
    const notice: DangerNotice = {
      id: ++this.seq,
      title: ahead ? 'High-score block ahead' : 'You are in a high-score block',
      text: `Crime reports on ${ahead ? 'the next block are' : 'this block are'} high for this hour. ${TIPS[mode]}`,
      area, ahead,
    };
    this.show(notice);
    const activated = !('userActivation' in navigator) || (navigator as Navigator & { userActivation: { hasBeenActive: boolean } }).userActivation.hasBeenActive;
    if (navigator.vibrate && activated) navigator.vibrate([180, 90, 180]);
    if (this.sound) this.beep();
    return notice;
  }

  private beep() {
    try {
      const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.ctx = this.ctx ?? new AC();
      const ctx = this.ctx;
      const t = ctx.currentTime;
      [880, 660].forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.frequency.value = freq;
        gain.gain.setValueAtTime(0.0001, t + i * 0.16);
        gain.gain.exponentialRampToValueAtTime(0.12, t + i * 0.16 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t + i * 0.16 + 0.14);
        osc.connect(gain).connect(ctx.destination);
        osc.start(t + i * 0.16);
        osc.stop(t + i * 0.16 + 0.15);
      });
    } catch {
      // sound is optional
    }
  }
}
