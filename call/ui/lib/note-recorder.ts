import type { NoteCamera, macLens, noteCamera } from './note-camera';
import type { Take } from './note-fact';
import type { NoteInput, NoteMeter } from './note-input';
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

export function noteLevel(meter: NoteMeter, spectrum?: Float32Array) {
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

// Look for sustained voice in the same frames the recording light uses.
// A click straddles two frames. Low rumble and hiss fall outside the voice band.
function shortVoiceHeard(samples: Float32Array, rate: number) {
  const size = Math.round(rate * 0.02);
  let run = 0;
  for (let i = 0; i + size <= samples.length; i += size) {
    const { peak, brightness } = noteFrame(samples.subarray(i, i + size), rate);
    run = peak > 3 / 32768 && brightness > 0.04 && brightness < 1 ? run + 1 : 0;
    if (run === 3) return true;
  }
  return false;
}

/** A private recording, never a published call track. Only a deliberate finish may hand its last chunk to the outbox. */
export function recordNote(
  kind: NoteKind,
  limit: number,
  started: (
    stream: MediaStream,
    meter?: NoteMeter,
    camera?: NoteCamera,
    encode?: () => void
  ) => void,
  done: (file?: File, problem?: string, review?: NoteReview) => void,
  nativePlayer = false,
  forOpus?: (
    stream: MediaStream
  ) => { input: MediaStream; meter: AnalyserNode; close: () => void } | undefined,
  prepareCamera?: typeof noteCamera,
  microphone?: (id: string, interrupted: () => void) => NoteInput | undefined,
  held?: Promise<boolean>,
  desktopLens?: typeof macLens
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
  // A hands-free take in a visible Mac window belongs to the person even while a
  // system menu owns the keyboard. Hiding the page or starting a call still wins.
  let locked = false;
  let opening = false;
  // A covered Mac window can be "hidden" to WebKit. The shell sends an
  // explicit pause for a real hide, minimize or close.
  const covered = () => !!mac && locked;
  const away = () =>
    window.vivCallActive ||
    (!covered() && (document.hidden || ((!nativePlayer || !!mac) && !document.hasFocus())));
  page.vivNote = kind;
  page.vivNoteId = id;
  const chunks: Blob[] = [];
  let bytes = 0;
  let recorder: MediaRecorder | undefined;
  let stream: MediaStream | undefined;
  let camera: NoteCamera | undefined;
  let sound: NoteInput | undefined;
  let graph: ReturnType<NonNullable<typeof forOpus>>;
  let stopped = false;
  let startedAt: number | undefined;
  let firstAt: number | undefined;
  let endedAt: number | undefined;
  let reason: Take['why'] = 'cancel';
  let shortVoice = false;
  let finish: 'send' | NoteReview | undefined;
  let timer: number | undefined;
  let problem: string | undefined;
  const muted = new Map<MediaStreamTrack, number>();
  const clear = () => {
    window.clearTimeout(timer);
    muted.forEach((id) => window.clearTimeout(id));
    muted.clear();
    camera?.close();
    camera = undefined;
    firstAt ??= sound?.firstAt;
    sound?.close();
    sound = undefined;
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
  const fail = (why?: string, code: Take['why'] = why ? 'failed' : 'cancel') => {
    if (stopped) return;
    reason = code;
    endedAt ??= performance.now();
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
    if (result !== 'send') reason = result === 'limit' ? 'limit' : 'interrupted';
    stopped = true;
    clear();
    disconnect();
    const type = (chunks[0].type || format).split(';')[0];
    const picture = video && !type.startsWith('audio/');
    const ext =
      type === 'audio/wav' ? 'wav' : type.includes('webm') ? 'webm' : picture ? 'mp4' : 'm4a';
    const file = new File(chunks, (picture ? 'Video' : 'Voice') + ' note.' + ext, { type });
    const cover = picture && stream && videoCovers.get(stream);
    if (cover) videoCovers.set(file, cover);
    done(file, problem, result === 'send' ? undefined : result);
  };
  const inputEnded = () => stream?.getTracks().some((track) => track.readyState === 'ended');
  const complete = (why: 'send' | NoteReview, releasedAt?: number) => {
    // The first decision owns the take. A call or hide during the encoder's
    // final write cannot revoke Send, just as returning cannot publish a draft.
    if (stopped || finish) return;
    endedAt = performance.now();
    reason = releasedAt === undefined ? 'send' : 'release';
    const sendNow = why === 'send' && locked && releasedAt === undefined;
    if (!recorder && !(sound && (startedAt !== undefined || sendNow || releasedAt !== undefined)))
      return fail(
        why === 'pause' ? undefined : sendNow ? 'No sound recorded.' : 'Hold to record.',
        why === 'pause' ? 'interrupted' : sendNow ? 'noInput' : 'short'
      );
    // WebKit can stop either track or the whole recorder before the shell's pause arrives.
    finish =
      inputEnded() ||
      stream?.getTracks().some((t) => t.muted && !muted.has(t)) ||
      recorder?.state === 'inactive'
        ? 'pause'
        : why;
    // Count only live capture up to the lift. Permissions, a queued event and the
    // encoder's last write must never turn a slow tap into a send.
    if (finish === 'send' && startedAt === undefined && !sendNow) finish = 'pause';
    if (finish === 'send' && releasedAt !== undefined && startedAt !== undefined) {
      const elapsed = Math.min(releasedAt, performance.now()) - startedAt;
      if (elapsed < minimumHeldMs[kind]) {
        if (video) finish = 'pause';
        else shortVoice = true;
      }
    }
    // The file does not exist until the encoder flushes. Protect this gap as
    // well as the write itself, but never block Quit for a tap or a live mic.
    if (finish === 'send' || releasedAt !== undefined) {
      try {
        mac?.postMessage('note writing');
      } catch {
        // The old window may already have gone. Still finish the local copy.
      }
    }
    const finalize = () => {
      if (!stopEncoder()) return saveTake('pause');
      if (stopped) return;
      if (graph) disconnect();
      else clear();
      // An interrupted encoder can disappear without its final event.
      timer = window.setTimeout(() => saveTake('pause'), 15000);
    };
    if (sound) {
      // Draining the last encoded frame needs no live camera.
      camera?.close();
      camera = undefined;
      release(stream);
      window.clearTimeout(timer);
      void sound.finish().then(async (file) => {
        if (stopped) return;
        if (!file?.size && shortVoice) return fail('Hold to record.', 'short');
        if (!file?.size) return fail(problem ?? 'No sound recorded.', 'noInput');
        if (file.size > limit && !sound?.incomplete)
          return fail('This note is too large. Try a shorter one.');
        bytes = file.size;
        chunks.push(file);
        if (shortVoice && !sound?.incomplete && finish === 'send') {
          const samples = await sound?.samples().catch(() => undefined);
          if (samples && !shortVoiceHeard(samples, 24000)) return fail('Hold to record.', 'short');
          return saveTake('pause');
        }
        saveTake(sound?.incomplete ? 'pause' : finish!);
      }, lost);
      return;
    }
    if (!graph) return finalize();
    // Stop every input immediately. Let silence complete the last 60 ms Opus frame.
    clear();
    timer = window.setTimeout(() => {
      finalize();
    }, 90);
  };
  async function open() {
    try {
      mac?.postMessage('note started');
      opening = true;
      if (locked) mac?.postMessage('note locked');
      const interrupted = () => complete('pause');
      if (!video || held) sound = microphone?.(id, interrupted);

      if (sound) {
        timer = window.setTimeout(() => fail('Could not start the microphone.'), 4000);
        const heard = await sound.ready;
        if (stopped || finish) return;
        window.clearTimeout(timer);
        if (heard) {
          if (page.vivNoteId !== id || away()) return fail();
          startedAt = performance.now();
          if (!video) {
            stream = new MediaStream();
            timer = window.setTimeout(() => complete('limit'), noteSeconds[kind] * 1000);
            return started(stream, sound.meter, undefined, sound.play);
          }
        } else {
          sound.close();
          sound = undefined;
        }
      }
      const current = () => !stopped && !finish && page.vivNoteId === id && !away();
      // Camera requests belong only to a confirmed hold. While waiting for
      // that decision an allowed microphone buffers in memory, without a file.
      if (video && held && (!(await held) || !current())) {
        if (!finish) fail();
        return;
      }
      // A permission panel may outlive the native input's four-second watchdog.
      // End on time and keep the opening speech private even without a frame.
      if (sound) timer = window.setTimeout(interrupted, 4000);
      const media =
        sound && desktopLens
          ? await desktopLens(current, sound.lenses)
          : await navigator.mediaDevices.getUserMedia({
              audio: sound ? false : { channelCount: 1 },
              video: video && {
                facingMode: 'user',
                width: { ideal: 480 },
                height: { ideal: 480 },
                frameRate: { ideal: 24 },
              },
            });
      if (!current()) {
        release(media);
        if (!finish) fail();
        return;
      }
      stream = media;
      if (inputEnded()) return sound ? interrupted() : lost();
      if (video && prepareCamera) {
        if (!sound) timer = window.setTimeout(interrupted, 5000);
        camera = await prepareCamera(media, current, interrupted, !!sound, !!desktopLens).catch(
          () => undefined
        );
        if (!current()) {
          camera?.close();
          if (!finish) fail();
          return;
        }
        window.clearTimeout(timer);
        stream = camera?.input ?? media;
        if (inputEnded()) return sound ? interrupted() : lost();
      }
      if (sound) {
        if (!camera) return interrupted();
        timer = window.setTimeout(() => complete('limit'), noteSeconds.video * 1000);
        return started(stream, sound.meter, camera, () => sound?.play(camera));
      }
      for (const track of stream.getTracks()) {
        track.addEventListener('ended', interrupted, { once: true });
        track.addEventListener('mute', () => {
          if (finish || stopped || muted.has(track)) return;
          if (!covered() || !video || track.kind === 'audio') return interrupted();
          muted.set(
            track,
            window.setTimeout(() => {
              muted.delete(track);
              if (track.muted) interrupted();
            }, 1500)
          );
        });
        track.addEventListener('unmute', () => {
          window.clearTimeout(muted.get(track));
          muted.delete(track);
        });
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
      making.onerror = () => {
        if (finish === 'send') finish = 'pause'; // An encoder failure can leave a partial file.
        interrupted();
      };
      making.ondataavailable = ({ data }) => {
        if (stopped || !data.size) return;
        if ((bytes += data.size) > limit) return fail('This note is too large. Try a shorter one.');
        chunks.push(data);
        if (browserOpus && bytes + Math.max(1_000_000, data.size * 3) >= limit) complete('limit');
      };
      making.onstop = async () => {
        if (stopped) return;
        if (!finish) complete('pause');
        // Native input already checks every sample. Browser encoders write bytes even in silence.
        if (shortVoice && finish === 'send') {
          if (!bytes) return fail('Hold to record.', 'short');
          try {
            const audio = await new OfflineAudioContext(1, 1, 16000).decodeAudioData(
              await new Blob(chunks).arrayBuffer()
            );
            for (let i = 0; i < audio.numberOfChannels; i++)
              if (shortVoiceHeard(audio.getChannelData(i), 16000)) return saveTake('pause');
            return fail('Hold to record.', 'short');
          } catch {
            return saveTake('pause');
          }
        }
        saveTake(finish ?? 'pause');
      };
      // WebKit 328266: a pending timeslice can swallow the final write, including speech.
      // Let stop() own that write. Keep incremental size checks for browser Opus.
      if (browserOpus) making.start(1000);
      else making.start();
    } catch (error) {
      if (finish || stopped) return;
      const hasVoice = video && sound && startedAt !== undefined;
      const what = hasVoice ? 'camera' : video ? 'camera and microphone' : 'microphone';
      const name = (error as Error | undefined)?.name; // (OverconstrainedError is no DOMException in WebKit)
      const missing = name === 'NotFoundError' || name === 'OverconstrainedError';
      problem =
        name === 'NotAllowedError'
          ? 'Allow the ' + what + ' to record a note.'
          : !video && name === 'NotReadableError'
            ? 'Could not start the microphone. If another app is using it, try again when it’s free.'
            : !missing
              ? 'Could not start the ' + what + '. Try again.'
              : video
                ? 'A video note needs a camera and a microphone. Connect them, then try again.'
                : 'No microphone was found. Connect one, then try again.';
      if (hasVoice) complete('pause');
      else fail(problem);
    }
  }
  queueMicrotask(() => {
    if (away()) return fail();
    if (!stopped) void open();
  });
  const stop = (keep: boolean | 'pause' | 'release' | 'escape', at = performance.now()) => {
    if (finish === 'pause' && keep === false) return fail();
    if (finish || stopped) return;
    if (keep === 'escape') keep = startedAt !== undefined && at - startedAt >= SLIP_MS && 'pause';
    if (!keep) return fail();
    complete(keep === 'pause' || away() ? 'pause' : 'send', keep === 'release' ? at : undefined);
  };
  stop.timing = (press: number) => {
    const first =
      firstAt === undefined
        ? null
        : Math.max(0, Math.round(firstAt - performance.timeOrigin - press));
    const length = Math.max(0, Math.round((endedAt ?? performance.now()) - press) - (first ?? 0));
    return { media: kind, first, length, why: reason };
  };
  stop.covered = covered;
  stop.lock = () => {
    if (stopped || finish || locked) return;
    locked = true;
    if (opening && page.vivNoteId === id) {
      try {
        mac?.postMessage('note locked');
      } catch {
        complete('pause');
      }
    }
  };
  return stop;
}
