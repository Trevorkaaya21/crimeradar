// Juno's natural voice: Kokoro-82M (Apache-2.0), run on the person's own device with kokoro-js. Free, no account and no
// key, and no text leaves the device: only the model files are downloaded, once, from Hugging Face (326 MB with a
// graphics chip, 92 MB without, then kept in the browser's cache). Until the model is ready, or where it cannot run fast enough, Juno uses
// the device's own voice (lib/speech.ts).
//
// Kokoro is loaded with a dynamic import, so the app's first load does not grow.

export type KokoroStatus = 'off' | 'loading' | 'ready' | 'failed' | 'slow';

const MODEL = 'onnx-community/Kokoro-82M-v1.0-ONNX';
/** "Heart": the voice the Kokoro authors grade highest (an American woman's voice). */
export const KOKORO_VOICE = 'af_heart';
const ENGINE_KEY = 'crimeradar.juno.engine';

interface RawAudioLike { audio: Float32Array; sampling_rate: number }
interface TtsLike { generate: (text: string, o: { voice: string; speed?: number }) => Promise<RawAudioLike> }

let status: KokoroStatus = 'off';
let progress = 0;
let loading: Promise<TtsLike | null> | null = null;
let tts: TtsLike | null = null;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((fn) => fn());

export const kokoroStatus = () => status;
/** Download progress of the model, 0-100. */
export const kokoroProgress = () => progress;
export function onKokoro(fn: () => void): () => void { listeners.add(fn); return () => { listeners.delete(fn); }; }

/** Can this browser run Kokoro at all (WebAssembly, Web Audio)? */
export function kokoroSupported(): boolean {
  return typeof window !== 'undefined' && typeof WebAssembly === 'object' && ('AudioContext' in window || 'webkitAudioContext' in window);
}

/**
 * Should Juno use the natural voice? The person's own choice wins. Otherwise: yes on a laptop or desktop, and no on a
 * phone (a download of 100 MB or more on mobile data, and a phone may be too slow to speak without gaps). Phones can
 * turn it on.
 */
export function naturalWanted(): boolean {
  if (!kokoroSupported()) return false;
  try {
    const saved = localStorage.getItem(ENGINE_KEY);
    if (saved === 'natural') return true;
    if (saved === 'device') return false;
  } catch { /* private window */ }
  const coarse = window.matchMedia?.('(pointer: coarse)').matches ?? false;
  const memory = (navigator as Navigator & { deviceMemory?: number }).deviceMemory;
  return !coarse && (memory === undefined || memory >= 4);
}
export function setNaturalWanted(on: boolean) {
  try { localStorage.setItem(ENGINE_KEY, on ? 'natural' : 'device'); } catch { /* private window */ }
  if (on) void loadKokoro();
  tell();
}

type Backend = { device: 'webgpu' | 'wasm'; dtype: 'fp16' | 'fp32' | 'q8'; mb: number };
let backend: Backend | null = null;
/** The size of the download for this device, in MB (once known). */
export const kokoroDownloadMb = () => backend?.mb ?? 326;

/**
 * The fastest clean way this device can run Kokoro. The graphics chip (WebGPU, full precision) speaks about 10 times
 * faster than real time. Without WebGPU, the CPU (WebAssembly, one thread on a static site, the 8-bit model) is used,
 * which can be slower than real time: `loadKokoro` checks that and keeps the device voice when it is too slow.
 */
async function chooseBackend(): Promise<Backend> {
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
  status = 'loading'; progress = 0; tell();
  loading = (async () => {
    try {
      backend = await chooseBackend(); tell();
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
      if (backend.device === 'wasm' && took > length * 0.8) {
        console.info(`Juno: the natural voice is too slow on this device (${took.toFixed(1)} s for ${length.toFixed(1)} s); using the device voice.`);
        status = 'slow'; tell();
        return null;
      }
      tts = engine;
      status = 'ready'; progress = 100; tell();
      return tts;
    } catch (e) {
      console.warn('Juno: the natural voice could not load; using the device voice.', e);
      status = 'failed'; loading = null; tell();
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

  void (async () => {
    for (let i = 0; i < parts.length; i += 1) {
      let out: RawAudioLike;
      try {
        out = await engine.generate(parts[i], { voice: KOKORO_VOICE, speed: 1 });
      } catch (e) {
        console.warn('Juno: natural voice failed mid-line; using the device voice.', e);
        if (!cancelled) o.onFail(parts.slice(i));
        return;
      }
      if (cancelled) return;
      const buf = ac.createBuffer(1, out.audio.length, out.sampling_rate);
      buf.copyToChannel(level(out.audio), 0);
      const src = ac.createBufferSource();
      src.buffer = buf;
      src.connect(ac.destination);
      const when = Math.max(ac.currentTime + 0.02, at);
      at = when + buf.duration + 0.12; // a short breath between sentences
      if (!started) { started = true; o.onStart?.(); }
      if (i === parts.length - 1) src.onended = () => { if (!cancelled) o.onEnd(); };
      sources.push(src);
      src.start(when);
    }
  })();

  return {
    cancel: () => {
      cancelled = true;
      sources.forEach((s) => { try { s.onended = null; s.stop(); } catch { /* already stopped */ } });
    },
  };
}
