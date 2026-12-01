// Juno's voice: Kokoro-82M (Apache-2.0), run on the person's own device with kokoro-js. It is her only voice. Free, no
// account and no key, and no text leaves the device: only the model files are downloaded, once, from Hugging Face (326 MB
// with a graphics chip, 92 MB without), then kept in the browser's cache. Until it is ready, Juno answers in writing.
//
// Kokoro is loaded with a dynamic import, so the app's first load does not grow.

export type KokoroStatus = 'off' | 'loading' | 'ready' | 'failed';
/** Why the voice failed: it could not load, or the page was closed by the browser (out of memory) while it worked. */
export type KokoroFailure = 'error' | 'crash' | null;

const MODEL = 'onnx-community/Kokoro-82M-v1.0-ONNX';
/** "Heart": the voice the Kokoro authors grade highest (an American woman's voice). */
export const KOKORO_VOICE = 'af_heart';

interface RawAudioLike { audio: Float32Array; sampling_rate: number }
interface TtsLike { generate: (text: string, o: { voice: string; speed?: number }) => Promise<RawAudioLike> }

// A crash guard. A page that runs out of memory is closed by the browser (Safari on iPhone and iPad does this), and no
// code runs to say so. So a mark is kept while the voice loads or speaks, and cleared when it is done. A mark left
// over from a few minutes ago means the last page died while Juno spoke: the voice then stays off (she answers in
// writing) until the person taps "Try her voice again".
const BUSY_KEY = 'crimeradar.juno.voicebusy';
const markBusy = () => { try { localStorage.setItem(BUSY_KEY, String(Date.now())); } catch { /* private window */ } };
const clearBusy = () => { try { localStorage.removeItem(BUSY_KEY); } catch { /* private window */ } };
function crashedLastTime(): boolean {
  try {
    const t = Number(localStorage.getItem(BUSY_KEY));
    return !!t && Date.now() - t < 15 * 60 * 1000;
  } catch { return false; }
}

let status: KokoroStatus = 'off';
let failure: KokoroFailure = null;
if (typeof window !== 'undefined' && crashedLastTime()) { status = 'failed'; failure = 'crash'; }
let progress = 0;
let loading: Promise<TtsLike | null> | null = null;
let tts: TtsLike | null = null;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((fn) => fn());

export const kokoroStatus = () => status;
export const kokoroFailure = () => failure;
/** Download progress of the model, 0-100. */
export const kokoroProgress = () => progress;
export function onKokoro(fn: () => void): () => void { listeners.add(fn); return () => { listeners.delete(fn); }; }

/** Can this browser run Kokoro at all (WebAssembly, Web Audio)? */
export function kokoroSupported(): boolean {
  return typeof window !== 'undefined' && typeof WebAssembly === 'object' && ('AudioContext' in window || 'webkitAudioContext' in window);
}

type Backend = { device: 'webgpu' | 'wasm'; dtype: 'fp16' | 'fp32' | 'q8'; mb: number };
let backend: Backend | null = null;
/** The size of the download for this device, in MB (once known). */
export const kokoroDownloadMb = () => backend?.mb ?? 326;

/**
 * The fastest clean way this device can run Kokoro. The graphics chip (WebGPU, full precision) speaks about 10 times
 * faster than real time. Without WebGPU, the CPU (WebAssembly, one thread on a static site, the 8-bit model) is used,
 * which can be slower than real time: `loadKokoro` checks that, and then whole lines are made before they play (a longer
 * pause before she speaks, but no gaps inside a line).
 */
/** True on a device that makes speech more than twice as slowly as it plays: Juno then prepares the whole line first. */
let prebuffer = false;

/** A phone or a tablet (an iPad says it is a Mac, but has a touch screen). */
export function handheld(): boolean {
  if (typeof navigator === 'undefined') return false;
  const ua = navigator.userAgent;
  return /iPhone|iPad|iPod|Android|Mobile/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
}

async function chooseBackend(): Promise<Backend> {
  // Phones and tablets: the small 8-bit model on the CPU. The full model on the graphics chip needs more memory than
  // Safari gives a page on an iPhone or iPad, and the page is closed.
  if (handheld()) return { device: 'wasm', dtype: 'q8', mb: 92 };
  const gpu = (navigator as Navigator & { gpu?: { requestAdapter: () => Promise<{ features: Set<string> } | null> } }).gpu;
  if (gpu) {
    try {
      const adapter = await gpu.requestAdapter();
      // Full precision only: the fp16 model sounds crackly and garbled on WebGPU (measured: about 80% more
      // sample-to-sample noise than fp32, while fp32 on WebGPU matches the CPU at 0.998).
      if (adapter) return { device: 'webgpu', dtype: 'fp32', mb: 326 };
    } catch { /* no usable graphics chip */ }
  }
  return { device: 'wasm', dtype: 'q8', mb: 92 };
}

/** Start loading the model (once). Resolves to null when it cannot load; Juno then keeps the device voice. */
export function loadKokoro(): Promise<TtsLike | null> {
  if (loading) return loading;
  if (failure === 'crash') return Promise.resolve(null); // wait for "Try her voice again"
  status = 'loading'; progress = 0; failure = null; tell();
  loading = (async () => {
    try {
      backend = await chooseBackend(); tell();
      markBusy();
      const { KokoroTTS } = await import('kokoro-js');
      const files = new Map<string, { loaded: number; total: number }>();
      const model = await KokoroTTS.from_pretrained(MODEL, {
        dtype: backend.dtype,
        device: backend.device,
        progress_callback: (p: { status?: string; file?: string; loaded?: number; total?: number }) => {
          if (p.status !== 'progress' || !p.file || !p.total) return;
          files.set(p.file, { loaded: p.loaded ?? 0, total: p.total });
          let loaded = 0; let total = 0;
          files.forEach((f) => { loaded += f.loaded; total += f.total; });
          const pct = Math.min(99, Math.round((loaded / total) * 100));
          if (pct !== progress) { progress = pct; tell(); }
        },
      });
      const engine = model as unknown as TtsLike;
      // Warm up, and check it can keep up with speech: slower than real time means gaps between sentences.
      const t0 = performance.now();
      const test = await engine.generate('Hi, I am here with you.', { voice: KOKORO_VOICE });
      const took = (performance.now() - t0) / 1000;
      const length = test.audio.length / test.sampling_rate;
      prebuffer = took > length * 2; // only a very slow device; otherwise a short pause between sentences is better than a long wait
      clearBusy();
      tts = engine;
      status = 'ready'; progress = 100; tell();
      return tts;
    } catch (e) {
      console.warn('Juno: her voice could not load here; she answers in writing.', e);
      clearBusy();
      status = 'failed'; failure = 'error'; loading = null; tell();
      return null;
    }
  })();
  return loading;
}

let ctx: AudioContext | null = null;
function audio(): AudioContext {
  if (!ctx) {
    const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    ctx = new Ctor();
  }
  if (ctx.state === 'suspended') void ctx.resume();
  return ctx;
}

/** After a crash: forget it and load the voice again (the person asked for it). */
export function retryVoice(): Promise<TtsLike | null> {
  clearBusy();
  failure = null; status = 'off'; loading = null;
  return loadKokoro();
}

/** Unlock audio on the first tap (browsers only play sound after a gesture). Harmless to call often. */
export function primeAudio() {
  if (kokoroSupported()) try { audio(); } catch { /* no audio */ }
}

export interface KokoroSpeaking { cancel: () => void }

/** Keep a clip under 90% of full scale: Kokoro sometimes peaks just over 1.0, which clips and crackles on speakers. */
export function level(samples: ArrayLike<number>, ceiling = 0.9): Float32Array<ArrayBuffer> {
  let peak = 0;
  for (let i = 0; i < samples.length; i += 1) { const a = Math.abs(samples[i]); if (a > peak) peak = a; }
  const out = new Float32Array(samples.length);
  out.set(samples);
  if (peak > ceiling) { const g = ceiling / peak; for (let i = 0; i < out.length; i += 1) out[i] *= g; }
  return out;
}

/**
 * Speak with Kokoro, sentence by sentence: the next sentence is made while the current one plays, so long lines start
 * quickly. `onFail` runs (instead of `onEnd`) if the model fails, with the sentences not yet spoken.
 */
export function kokoroSpeak(parts: string[], o: { onStart?: () => void; onEnd: () => void; onFail: (rest: string[]) => void }): KokoroSpeaking {
  const engine = tts;
  let cancelled = false;
  const sources: AudioBufferSourceNode[] = [];
  if (!engine) { queueMicrotask(() => o.onFail(parts)); return { cancel: () => { cancelled = true; } }; }
  const ac = audio();
  let at = 0; // when the next sentence starts, in AudioContext time
  let started = false;

  const make = (text: string) => engine.generate(text, { voice: KOKORO_VOICE, speed: 1 });
  const play = (out: RawAudioLike, last: boolean) => {
    const buf = ac.createBuffer(1, out.audio.length, out.sampling_rate);
    buf.copyToChannel(level(out.audio), 0);
    const src = ac.createBufferSource();
    src.buffer = buf;
    src.connect(ac.destination);
    const when = Math.max(ac.currentTime + 0.02, at);
    at = when + buf.duration + 0.12; // a short breath between sentences
    if (!started) { started = true; o.onStart?.(); }
    if (last) src.onended = () => { if (!cancelled) o.onEnd(); };
    sources.push(src);
    src.start(when);
  };
  void (async () => {
    markBusy();
    try {
      if (prebuffer) {
        // A slow device makes the whole line first (one sentence at a time, to keep memory low), so it plays without gaps.
        const outs: RawAudioLike[] = [];
        for (const p of parts) { outs.push(await make(p)); if (cancelled) return; }
        outs.forEach((out, i) => play(out, i === outs.length - 1));
      } else {
        // The next sentence is made while the one before it plays.
        for (let i = 0; i < parts.length; i += 1) {
          const out = await make(parts[i]);
          if (cancelled) return;
          play(out, i === parts.length - 1);
        }
      }
    } catch (e) {
      console.warn('Juno: her voice failed mid-line.', e);
      if (!cancelled) o.onFail(parts);
    } finally {
      clearBusy();
    }
  })();

  return {
    cancel: () => {
      cancelled = true;
      sources.forEach((s) => { try { s.onended = null; s.stop(); } catch { /* already stopped */ } });
    },
  };
}
