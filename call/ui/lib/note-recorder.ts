import type { NoteCamera, noteCamera } from './note-camera';
import type { NoteKind } from './outbox';

export const HOLD_MS = 190;
const minimumHeldMs = { voice: 500, video: 1000 };
const SLIP_MS = 3000; // (Escape this soon takes a slip back; a longer take waits for Retry or Discard, as behind a call)
// A 450 s movie at 720 + 48 kb/s targets 43.2 MB. Check the actual bytes too.
export const noteSeconds = { video: 450, voice: 1740 };
export type NoteReview = 'pause' | 'limit';
const release = (stream?: MediaStream) => stream?.getTracks().forEach((track) => track.stop());

// A single preview frame covers the time before WebKit has a playable movie.
// It belongs only to this stream and its local File. It never enters the outbox.
export const videoCovers = new WeakMap<MediaStream | File, string>();
export function coverVideo(video: HTMLVideoElement) {
  const { srcObject: stream, videoWidth: w, videoHeight: h } = video;
  if (!(stream instanceof MediaStream) || !w || !h || videoCovers.has(stream)) return;
  try {
    const canvas = document.createElement('canvas');
    const s = Math.min(w, h);
    const size = (canvas.width = canvas.height = Math.min(396, s));
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.drawImage(video, (w - s) / 2, (h - s) / 2, s, s, 0, 0, size, size);
    videoCovers.set(stream, canvas.toDataURL('image/jpeg', 0.82));
  } catch {
    // A missing first frame must never cost the recording.
  }
}

// Bright sounds change faster between samples. Normalize by energy and sample
// rate so gain alone doesn't change the character of the light.
export function noteFrame(samples: Float32Array, rate: number) {
  let energy = 0,
    change = 0,
    peak = 0,
    previous = samples[0];
  for (let i = 0; i < samples.length; i++) {
    const value = samples[i];
    peak = Math.max(peak, Math.abs(value));
    energy += value * value;
    change += (value - previous) ** 2;
    previous = value;
  }
  if (!samples.length || !Number.isFinite(energy)) return { peak: 0, level: 0, brightness: 0 };
  return {
    peak,
    level: Math.min(1, Math.sqrt(energy / samples.length) * 6),
    brightness: energy > 1e-8 ? Math.min(1, (rate * Math.sqrt(change / energy)) / 11000) : 0,
  };
}

export function noteLevel(meter: AnalyserNode, spectrum?: Float32Array) {
  meter.fftSize = 512;
  const samples = new Float32Array(meter.fftSize);
  return () => {
    meter.getFloatTimeDomainData(samples);
    const frame = noteFrame(samples, meter.context?.sampleRate ?? 0);
    if (spectrum) {
      spectrum.copyWithin(0, 1);
      spectrum[spectrum.length - 1] = frame.brightness;
    }
    return frame.level;
  };
}

/** A private recording, never a published call track. Only a deliberate finish may hand its last chunk to the outbox. */
export function recordNote(
  kind: NoteKind,
  limit: number,
  started: (stream: MediaStream, meter?: AnalyserNode, camera?: NoteCamera) => void,
  done: (file?: File, problem?: string, review?: NoteReview) => void,
  nativePlayer = false,
  forOpus?: (
    stream: MediaStream
  ) => { input: MediaStream; meter: AnalyserNode; close: () => void } | undefined,
  prepareCamera?: typeof noteCamera
) {
  const video = kind === 'video';
  const page = document.documentElement.dataset;
  const id = crypto.randomUUID();
  // WebKit may reuse a recent microphone grant. Tell the Mac which capture must stop on blur.
  const mac = (
    globalThis as {
      webkit?: { messageHandlers?: { appearance?: { postMessage: (value: string) => void } } };
    }
  ).webkit?.messageHandlers?.appearance;
  // The native phone shell owns foreground checks, including the first permission sheet.
  const away = () =>
    window.vivCallActive || document.hidden || ((!nativePlayer || !!mac) && !document.hasFocus());
  page.vivNote = kind;
  page.vivNoteId = id;
  const chunks: Blob[] = [];
  let bytes = 0;
  let recorder: MediaRecorder | undefined;
  let stream: MediaStream | undefined;
  let camera: NoteCamera | undefined;
  let graph: ReturnType<NonNullable<typeof forOpus>>;
  let stopped = false;
  let startedAt: number | undefined;
  let finish: 'send' | NoteReview | undefined;
  let timer: number | undefined;
  const clear = () => {
    window.clearTimeout(timer);
    camera?.close();
    camera = undefined;
    release(stream);
    if (page.vivNoteId === id) {
      delete page.vivNote;
      delete page.vivNoteId;
      try {
        mac?.postMessage('note ended');
      } catch {
        // The closing view can remove its handler while the final bytes are pending.
      }
    }
  };
  const disconnect = () => {
    graph?.close();
    graph = undefined;
  };
  const stopEncoder = () => {
    const active = recorder;
    recorder = undefined;
    try {
      if (active && active.state !== 'inactive') active.stop();
      return true;
    } catch {
      // Even a failed encoder must release the camera and microphone.
      return false;
    }
  };
  const fail = (why?: string) => {
    if (stopped) return;
    stopped = true;
    stopEncoder();
    clear();
    disconnect();
    done(undefined, why);
  };
  let format = '';
  const lost = () => fail('Recording stopped. Nothing was sent.');
  const saveTake = (result: 'send' | NoteReview) => {
    if (stopped) return;
    if (!bytes) return lost();
    stopped = true;
    clear();
    disconnect();
    const type = (chunks[0].type || format).split(';')[0];
    const ext = type.includes('webm') ? 'webm' : video ? 'mp4' : 'm4a';
    const file = new File(chunks, (video ? 'Video' : 'Voice') + ' note.' + ext, { type });
    const cover = video && stream && videoCovers.get(stream);
    if (cover) videoCovers.set(file, cover);
    done(file, undefined, result === 'send' ? undefined : result);
  };
  const inputEnded = () => stream?.getTracks().some((track) => track.readyState === 'ended');
  const complete = (why: 'send' | NoteReview, releasedAt?: number) => {
    if (stopped) return;
    // A call or focus loss can arrive between release and the last recorder event.
    if (finish === 'send' && why === 'pause') finish = 'pause';
    if (finish) return;
    if (!recorder) return fail(why === 'pause' ? undefined : 'Hold to record.');
    // WebKit can stop either track or the whole recorder before the shell's pause arrives.
    finish =
      inputEnded() || stream?.getTracks().some((t) => t.muted) || recorder.state === 'inactive'
        ? 'pause'
        : why;
    // Count only live capture up to the lift. Permissions, a queued event and the
    // encoder's last write must never turn a slow tap into a send.
    if (finish === 'send' && startedAt === undefined) finish = 'pause';
    if (finish === 'send' && releasedAt !== undefined && startedAt !== undefined) {
      const elapsed = Math.min(releasedAt, performance.now()) - startedAt;
      if (!(elapsed >= minimumHeldMs[kind])) return fail('Hold to record.');
    }
    const finalize = () => {
      if (!stopEncoder()) return saveTake('pause');
      if (stopped) return;
      if (graph) disconnect();
      else clear();
      // An interrupted encoder can disappear without its final event.
      timer = window.setTimeout(() => saveTake('pause'), 15000);
    };
    if (!graph) return finalize();
    // Stop every input immediately. Let silence complete the last 60 ms Opus frame.
    clear();
    timer = window.setTimeout(() => {
      if (finish === 'send' && away()) finish = 'pause';
      finalize();
    }, 90);
  };
  async function open() {
    try {
      mac?.postMessage('note started');
      const media = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1 },
        video: video && {
          facingMode: 'user',
          width: { ideal: 480 },
          height: { ideal: 480 },
          frameRate: { ideal: 24 },
        },
      });
      if (stopped || page.vivNoteId !== id || away()) {
        release(media);
        return fail();
      }
      stream = media;
      if (inputEnded()) return lost();
      const interrupted = () => complete('pause');
      if (video && prepareCamera) {
        const current = () => !stopped && !finish && page.vivNoteId === id && !away();
        timer = window.setTimeout(interrupted, 5000);
        camera = await prepareCamera(media, current, interrupted).catch(() => undefined);
        window.clearTimeout(timer);
        if (!current()) {
          camera?.close();
          return fail();
        }
        stream = camera?.input ?? media;
        if (inputEnded()) return lost();
      }
      for (const track of stream.getTracks()) {
        track.addEventListener('ended', interrupted, { once: true });
        track.addEventListener('mute', interrupted, { once: true });
      }
      // WebKit silences buffered Web Audio on input loss. Record the native tracks directly.
      const opus = video ? 'video/webm;codecs=vp8,opus' : 'audio/webm;codecs=opus';
      const mp4 = video ? ['video/mp4;codecs=avc1.42E01E,mp4a.40.2', 'video/mp4'] : ['audio/mp4'];
      const formats = nativePlayer ? [...mp4, opus] : [opus, ...mp4];
      const mimeType = formats.find((type) => MediaRecorder.isTypeSupported(type));
      const browserOpus = !nativePlayer && mimeType === opus;
      const input = stream;
      if (browserOpus) graph = forOpus?.(input);
      const making = new MediaRecorder(graph?.input ?? input, {
        mimeType,
        audioBitsPerSecond: 48000,
        videoBitsPerSecond: 720000,
      });
      recorder = making;
      format = making.mimeType;
      making.onstart = () => {
        if (stopped || finish || making.state !== 'recording') return;
        startedAt = performance.now();
        timer = window.setTimeout(() => complete('limit'), noteSeconds[kind] * 1000);
        started(input, graph?.meter, camera);
      };
      making.onerror = interrupted;
      making.ondataavailable = ({ data }) => {
        if (stopped || !data.size) return;
        if ((bytes += data.size) > limit) return fail('This note is too large. Try a shorter one.');
        chunks.push(data);
        if (browserOpus && bytes + Math.max(1_000_000, data.size * 3) >= limit) complete('limit');
      };
      making.onstop = () => {
        if (stopped) return;
        if (!finish) complete('pause');
        saveTake(finish === 'send' && away() ? 'pause' : (finish ?? 'pause'));
      };
      // WebKit 328266: a pending timeslice can swallow the final write, including speech.
      // Let stop() own that write. Keep incremental size checks for browser Opus.
      if (browserOpus) making.start(1000);
      else making.start();
    } catch (error) {
      const what = video ? 'camera and microphone' : 'microphone';
      const name = (error as Error | undefined)?.name; // (OverconstrainedError is no DOMException in WebKit)
      const missing = name === 'NotFoundError' || name === 'OverconstrainedError';
      fail(
        name === 'NotAllowedError'
          ? 'Allow the ' + what + ' to record a note.'
          : !missing
            ? 'Could not start the ' + what + '. Try again.'
            : video
              ? 'A video note needs a camera and a microphone. Connect them, then try again.'
              : 'No microphone was found. Connect one, then try again.'
      );
    }
  }
  queueMicrotask(() => {
    if (away()) return fail();
    if (!stopped) void open();
  });
  return (keep: boolean | 'pause' | 'release' | 'escape', at = performance.now()) => {
    if (keep === 'escape') keep = startedAt !== undefined && at - startedAt >= SLIP_MS && 'pause';
    if (!keep) return fail();
    complete(keep === 'pause' || away() ? 'pause' : 'send', keep === 'release' ? at : undefined);
  };
}
