import type { WaveSignal } from './note-wave-signal';

let worker: Worker | undefined;
// Keep at most one decoded note in flight. Waiting rows retain only the compressed
// file. A row that leaves before its turn never allocates a PCM buffer.
let ready = Promise.resolve();

export function noteSignal(blob: Blob, signal: AbortSignal) {
  const job = ready.then(() => {
    if (signal.aborted) return;
    // WebKit cannot cancel a decode. Let the next note start and ignore any late samples.
    const drawing = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    return new Promise<WaveSignal | undefined>((resolve, reject) => {
      const cancel = () => {
        drawing.abort();
        worker?.terminate();
        worker = undefined;
        resolve(undefined);
      };
      timer = setTimeout(cancel, 5000);
      signal.addEventListener('abort', cancel, { signal: drawing.signal });
      decode(blob, drawing.signal).then(resolve, reject);
    }).finally(() => {
      clearTimeout(timer);
      drawing.abort();
    });
  });
  ready = job.then(
    () => {},
    () => {}
  );
  return job;
}

function measure(samples: Float32Array<ArrayBuffer>) {
  return new Promise<WaveSignal | undefined>((resolve) => {
    const analyzer = (worker ??= new Worker(new URL('./note-wave-worker.ts', import.meta.url)));
    analyzer.onmessage = ({ data }: MessageEvent<WaveSignal>) => resolve(data);
    analyzer.onerror = analyzer.onmessageerror = () => {
      analyzer.terminate();
      if (worker === analyzer) worker = undefined;
      resolve(undefined);
    };
    analyzer.postMessage(samples, [samples.buffer]);
  });
}

// The native player keeps the original bytes, media clock and audio route.
// Decode a separate, local mono copy only for the drawing.
async function decode(blob: Blob, signal: AbortSignal) {
  if (signal.aborted) return;
  const bytes = await blob.arrayBuffer();
  if (signal.aborted) return;
  const context = new OfflineAudioContext(1, 1, 16000);
  let audio = await context.decodeAudioData(bytes);
  if (!audio.length || signal.aborted) return;
  if (audio.numberOfChannels > 1) {
    const mono = new OfflineAudioContext(1, audio.length, audio.sampleRate);
    const source = mono.createBufferSource();
    source.buffer = audio;
    source.connect(mono.destination);
    source.start();
    audio = await mono.startRendering();
    if (signal.aborted) return;
  }
  return measure(audio.getChannelData(0).slice());
}
