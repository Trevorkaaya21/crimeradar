// Juno's ear on a call: the microphone, a simple voice detector, and Whisper (tiny, English, MIT license) run on the
// person's own device with Transformers.js. It works the same in every browser (Safari, iPhone and iPad home-screen apps
// included, where the browser's own recognizer often hears nothing), and the voice never leaves the device: only the model
// (about 40 MB) is downloaded once from Hugging Face and kept in the browser's cache.
//
// How a turn works: the voice detector waits for speech, keeps it while the person talks, and ends the turn after a short
// pause. Whisper then turns that stretch into words, and the turn is handed over. While Juno talks, the ear is paused
// (nothing is kept), so she never hears herself; the microphone also uses echo cancellation.

import type { LiveEar, LiveOptions } from './speech.ts';

const MODEL = 'onnx-community/whisper-tiny.en';
const RATE = 16000;

interface Asr { (audio: Float32Array): Promise<{ text: string } | { text: string }[]> }
let asr: Promise<Asr | null> | null = null;

/** Can this browser run the on-device ear (a microphone, Web Audio, WebAssembly)? */
export function whisperSupported(): boolean {
  return typeof window !== 'undefined' && typeof WebAssembly === 'object' && !!navigator.mediaDevices?.getUserMedia
    && ('AudioContext' in window || 'webkitAudioContext' in window);
}

/** Load Whisper once. Resolves to null when it cannot load. */
export function loadWhisper(): Promise<Asr | null> {
  if (asr) return asr;
  asr = (async () => {
    try {
      const { pipeline } = await import('@huggingface/transformers');
      const pipe = await pipeline('automatic-speech-recognition', MODEL, { dtype: 'q8', device: 'wasm' });
      return pipe as unknown as Asr;
    } catch (e) {
      console.warn('Juno: the on-device ear could not load.', e);
      asr = null;
      return null;
    }
  })();
  return asr;
}

/** Whisper writes these for silence, noise or music: they are not words the person said. */
export function notSpeech(text: string): boolean {
  const t = text.trim();
  return !t || /^[[(].*[\])]$/.test(t) || /^[.!?,\s-]+$/.test(t) || /^(you\.?|thanks for watching!?)$/i.test(t);
}

/** Make 16 kHz mono from the microphone's rate (simple averaging, enough for speech). */
export function resample(input: Float32Array, from: number, to = RATE): Float32Array {
  if (from === to) return input;
  const ratio = from / to;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i += 1) {
    const a = Math.floor(i * ratio);
    const b = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = a; j < b; j += 1) sum += input[j];
    out[i] = sum / Math.max(1, b - a);
  }
  return out;
}

/** A test can give a stream instead of the real microphone. */
type MicSource = () => Promise<MediaStream>;
const w = () => window as Window & { __junoMic?: MicSource; __junoEarLog?: unknown[] };
/** A test can read what the ear did in `window.__junoEarLog` (an array it creates). */
const trace = (...e: unknown[]) => { w().__junoEarLog?.push(e); };

export function listenWhisper(o: LiveOptions): LiveEar {
  let active = false;
  let dead = false;
  let busy = false; // Whisper is turning a stretch into words
  let ctx: AudioContext | null = null;
  let stream: MediaStream | null = null;
  let node: ScriptProcessorNode | null = null;
  let source: MediaStreamAudioSourceNode | null = null;
  let opening: Promise<void> | null = null;

  // The voice detector's state.
  let floor = 0.004; // the room's noise, learned while nobody speaks
  let speaking = false;
  let loudRun = 0;
  let quietMs = 0;
  let kept: Float32Array[] = [];
  let preroll: Float32Array[] = [];
  let keptMs = 0;

  const fail = (why: 'denied' | 'error') => { if (dead) return; dead = true; active = false; close(); o.onWords(''); o.onProblem(why); };

  const close = () => {
    try { node?.disconnect(); source?.disconnect(); } catch { /* already gone */ }
    stream?.getTracks().forEach((t) => t.stop());
    void ctx?.close().catch(() => undefined);
    node = null; source = null; stream = null; ctx = null; opening = null;
  };

  const resetTurn = () => { speaking = false; loudRun = 0; quietMs = 0; kept = []; keptMs = 0; };

  const finishTurn = async () => {
    const rate = ctx?.sampleRate ?? 48000;
    const pieces = [...preroll, ...kept];
    const talkedMs = keptMs; // read before the reset below
    resetTurn();
    preroll = [];
    trace('turn', Math.round(talkedMs), pieces.length);
    if (talkedMs < 300) { o.onWords(''); return; } // a click or a cough
    let length = 0; pieces.forEach((p) => { length += p.length; });
    const all = new Float32Array(length);
    let at = 0; pieces.forEach((p) => { all.set(p, at); at += p.length; });
    busy = true;
    try {
      const pipe = await loadWhisper();
      if (!pipe) { fail('error'); return; }
      const res = await pipe(resample(all, rate));
      const text = (Array.isArray(res) ? res.map((r) => r.text).join(' ') : res.text).replace(/\s+/g, ' ').trim();
      trace('text', text, active, dead);
      if (!active || dead) return; // paused or hung up meanwhile
      if (notSpeech(text)) { o.onWords(''); return; }
      active = false;
      o.onWords('');
      o.onTurn(text);
    } catch (e) {
      console.warn('Juno: could not turn speech into words.', e);
      o.onWords('');
    } finally {
      busy = false;
    }
  };

  const onAudio = (e: AudioProcessingEvent) => {
    if (!active || dead || busy) return;
    const chunk = new Float32Array(e.inputBuffer.getChannelData(0));
    const ms = (chunk.length / e.inputBuffer.sampleRate) * 1000;
    let sum = 0; for (let i = 0; i < chunk.length; i += 1) sum += chunk[i] * chunk[i];
    const rms = Math.sqrt(sum / chunk.length);
    const loud = rms > Math.max(0.012, floor * 3);
    if (!speaking) {
      if (!loud) floor = 0.95 * floor + 0.05 * rms;
      preroll.push(chunk); if (preroll.length > 4) preroll.shift(); // keep the start of the first word
      loudRun = loud ? loudRun + 1 : 0;
      if (loudRun >= 2) { speaking = true; quietMs = 0; o.onWords('…'); }
      return;
    }
    kept.push(chunk); keptMs += ms;
    quietMs = loud ? 0 : quietMs + ms;
    // The turn ends after a pause (longer for a short start, like "well…"), or after 15 seconds of talk.
    const pause = keptMs < 1200 ? 1100 : 850;
    if (quietMs >= pause || keptMs >= 15000) void finishTurn();
  };

  const open = () => {
    if (opening) return opening;
    opening = (async () => {
      try {
        const mic = w().__junoMic;
        stream = mic ? await mic() : await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
        });
      } catch (e) {
        const name = (e as { name?: string }).name;
        fail(name === 'NotAllowedError' || name === 'SecurityError' ? 'denied' : 'error');
        return;
      }
      // Hung up while the browser asked for the microphone: let it go at once.
      if (dead) { stream.getTracks().forEach((t) => t.stop()); stream = null; opening = null; return; }
      const Ctor = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      ctx = new Ctor();
      if (ctx.state === 'suspended') await ctx.resume().catch(() => undefined);
      if (dead || !stream) { close(); return; }
      source = ctx.createMediaStreamSource(stream);
      node = ctx.createScriptProcessor(4096, 1, 1);
      node.onaudioprocess = onAudio;
      source.connect(node);
      node.connect(ctx.destination); // a processor only runs when connected; it writes silence
      void loadWhisper(); // get the model ready while the person starts to talk
    })();
    return opening;
  };

  return {
    resume: () => { if (dead) return; resetTurn(); preroll = []; active = true; void open(); },
    pause: () => { active = false; resetTurn(); preroll = []; o.onWords(''); },
    stop: () => { dead = true; active = false; resetTurn(); close(); },
  };
}
