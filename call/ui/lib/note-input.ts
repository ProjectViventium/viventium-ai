import type { NoteCamera } from './note-camera';
import { wavHeader } from './wav.js';

// The native microphone starts only on a press. It has no route to a speaker.
// A tap can collect a few samples in memory but only a hold starts an encoder.
type Port = { postMessage: (command: string[]) => Promise<unknown> };
export const notePort = () =>
  (globalThis as { webkit?: { messageHandlers?: { vivNoteInput?: Port } } }).webkit?.messageHandlers
    ?.vivNoteInput;

export type NoteMeter = Pick<AnalyserNode, 'fftSize' | 'getFloatTimeDomainData'> & {
  context: { sampleRate: number };
};
export type NoteInput = ReturnType<typeof appInput>;
type Writer = {
  add: (data: Uint8Array) => Promise<void>;
  done: () => Promise<Blob>;
  close: () => void;
};

let encoder: Promise<typeof import('./note-writer')> | undefined;
// Fetched as soon as the page is up, so the first hold works even if the link has gone since.
export const noteEncoder = () =>
  (encoder ??= import('./note-writer').catch((error) => {
    encoder = undefined;
    throw error;
  }));

export function appInput(
  port: Port,
  id: string,
  interrupted: () => void,
  create: (lens?: NoteCamera, firstAt?: number) => Promise<Writer> = async (lens, at) =>
    (await noteEncoder()).noteWriter(lens, at),
  video = false
) {
  const ask = (what: string) => port.postMessage([id, what]);
  let ended = false;
  let closed = false;
  let writer: Writer | undefined;
  let writing: Promise<void> | undefined;
  // Keep each microphone packet until the container is complete. An encoder can fail on its last write.
  const samples: Blob[] = [];
  let packet = '';
  let signal = false;
  let incomplete = false;
  let firstAt: number | undefined;
  let recent = new Int16Array();
  const meter: NoteMeter = {
    fftSize: 512,
    context: { sampleRate: 24000 },
    getFloatTimeDomainData(samples) {
      const start = recent.length - samples.length;
      for (let i = 0; i < samples.length; i++) samples[i] = (recent[start + i] || 0) / 32768;
    },
  };
  const stop = () => {
    if (ended) return;
    ended = true;
    return ask('stop');
  };
  const ready = (async () => {
    const opened = await ask(video ? 'video' : 'start');
    if (ended || opened === 'ask' || (video && opened === false)) return;
    if (opened !== true)
      throw new DOMException('', opened === 'denied' ? 'NotAllowedError' : 'NotReadableError');
    const initial = await ask('read');
    if (closed || (ended && !initial)) return;
    const first = Array.isArray(initial) ? initial[0] : initial;
    if (Array.isArray(initial) && Number.isFinite(initial[1])) firstAt = initial[1];
    if (typeof first !== 'string' || !first) throw new Error('No samples');
    packet = first;
    return true;
  })();
  const add = async (part: string) => {
    const bytes = Uint8Array.from(atob(part), (ch) => ch.charCodeAt(0));
    recent = new Int16Array(bytes.buffer);
    if (!signal) signal = recent.some((value) => value !== 0);
    samples.push(new Blob([bytes]));
    if (writer) {
      try {
        await writer.add(bytes);
      } catch {
        writer.close();
        writer = undefined;
      }
    }
  };
  return {
    ready,
    meter,
    async samples() {
      const pcm = new Int16Array(await new Blob(samples).arrayBuffer());
      return Float32Array.from(pcm, (value) => value / 32768);
    },
    get firstAt() {
      return firstAt;
    },
    get incomplete() {
      return incomplete;
    },
    async lenses() {
      const list = await ask('cameras');
      return Array.isArray(list) && list.every((s) => typeof s === 'string') ? list : undefined;
    },
    play(lens?: NoteCamera) {
      writing = (async () => {
        writer = await create(lens, firstAt).catch(() => undefined);
        if (closed) {
          writer?.close();
          return;
        }
        await add(packet);
        while (!ended) {
          const sound = await ask('read').catch(() => false);
          if (closed) return;
          if (typeof sound !== 'string' || !sound) {
            if (!ended) interrupted();
            return;
          }
          await add(sound);
        }
      })();
      void writing.catch(() => {
        if (!ended) interrupted();
      });
    },
    async finish() {
      const last = await stop()?.catch(() => false);
      await writing;
      if (closed) return;
      // If the camera never produced a frame, only an audio draft can survive.
      const picture = video && !!writing;
      incomplete = typeof last !== 'string' || (video && !picture);
      // An unsolicited stop can still hand back a final packet. Its bytes
      // belong in this draft, never in a later recording.
      const tail = last && typeof last === 'object' && 'partial' in last ? last.partial : last;
      // Hands-free Send may beat the first packet. Stop immediately, then drain
      // just this press. Never wait with a live device for more words to arrive.
      if (!writing) {
        await ready.catch(() => {});
        if (closed || (!packet && !tail)) return;
        writer = await create().catch(() => undefined);
        if (closed) {
          writer?.close();
          return;
        }
        if (packet) await add(packet);
      }
      if (typeof tail === 'string' && tail) await add(tail);
      if (!signal && !picture) return;
      const file = await writer?.done().catch(() => undefined);
      if (file?.size) return file;
      if (!samples.length || closed) return;
      incomplete = true;
      const audio = new Blob(samples);
      return new Blob([wavHeader(audio.size / 2, 24000), audio], { type: 'audio/wav' });
    },
    close() {
      if (closed) return;
      closed = true;
      samples.length = 0;
      void stop()?.catch(() => {});
      writer?.close();
    },
  };
}
