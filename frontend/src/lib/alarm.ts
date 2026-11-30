// Sounds for "Are you OK?" and for an alert, made with the Web Audio API (no sound files).
// A browser only lets sound play after a tap, so call prime() from the tap that starts a walk.

type AudioCtor = typeof AudioContext;

export class Alarm {
  private ctx: AudioContext | null = null;
  private timer: number | null = null;

  /** Call from a tap or click. Without it the browser keeps the sound muted. */
  prime() {
    try {
      const Ctor: AudioCtor | undefined = window.AudioContext
        ?? (window as unknown as { webkitAudioContext?: AudioCtor }).webkitAudioContext;
      if (!Ctor) return;
      this.ctx ??= new Ctor();
      if (this.ctx.state === 'suspended') void this.ctx.resume();
    } catch {
      // sound is optional: the screen and the vibration still work
    }
  }

  private tone(freq: number, after: number, length: number, volume: number, wave: OscillatorType = 'sine') {
    const ctx = this.ctx;
    if (!ctx || ctx.state !== 'running') return;
    const t0 = ctx.currentTime + after;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = wave;
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.exponentialRampToValueAtTime(volume, t0 + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + length);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(t0);
    osc.stop(t0 + length + 0.05);
  }

  /** Two soft notes every 2.5 seconds: "Are you OK?" */
  chime() {
    this.stop();
    const play = () => { this.tone(660, 0, 0.25, 0.18); this.tone(880, 0.3, 0.35, 0.18); };
    play();
    this.timer = window.setInterval(play, 2500);
  }

  /** A two-tone siren until stop(). Quiet in a practice walk, loud in a real alert. */
  siren(loud: boolean) {
    this.stop();
    const volume = loud ? 0.5 : 0.12;
    const play = () => { for (let i = 0; i < 4; i++) this.tone(i % 2 ? 700 : 950, i * 0.35, 0.33, volume, 'square'); };
    play();
    this.timer = window.setInterval(play, 1500);
  }

  stop() {
    if (this.timer !== null) window.clearInterval(this.timer);
    this.timer = null;
  }
}

/** Buzz the phone (Android; iPhone ignores it). */
export function buzz(pattern: number[]) {
  try { navigator.vibrate?.(pattern); } catch { /* not supported */ }
}
