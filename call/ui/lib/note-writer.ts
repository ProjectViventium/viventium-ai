// Encode the microphone's samples at their own pace. Running them through
// playback first adds its start-up time and a second wait at the end.
import {
  AudioSample,
  AudioSampleSource,
  BufferTarget,
  CanvasSource,
  Mp4OutputFormat,
  Output,
} from 'mediabunny';
import type { NoteCamera } from './note-camera';

export async function noteWriter(lens?: NoteCamera, firstAt?: number) {
  const target = new BufferTarget();
  const out = new Output({ format: new Mp4OutputFormat({ fastStart: false }), target });
  const source = new AudioSampleSource({ codec: 'aac', bitrate: 40000 });
  out.addAudioTrack(source);
  const video = lens && new CanvasSource(lens.canvas, { codec: 'avc', bitrate: 720000 });
  if (video) out.addVideoTrack(video);
  out.setMetadataTags({ creationTime: null });
  await out.start();
  let frame: Promise<void> | undefined;
  let failed = false;
  if (lens && video) {
    // Hold the first real picture over the opening sound. Subsequent frames
    // keep their times across lens switches. At most one frame can be pending.
    const zero = firstAt ?? performance.timeOrigin + performance.now();
    let last = -1;
    lens.frame = () => {
      const t = last < 0 ? 0 : (performance.timeOrigin + performance.now() - zero) / 1000;
      if (failed || frame || t - last < 1 / 30) return;
      last = t;
      frame = video
        .add(t, 1 / 24)
        .catch(() => {
          failed = true;
        })
        .finally(() => {
          frame = undefined;
        });
    };
    lens.frame();
  }
  let bytes = 0;
  return {
    async add(data: Uint8Array) {
      if (failed) throw new Error('Video encoder stopped');
      const sample = new AudioSample({
        data,
        format: 's16',
        sampleRate: 24000,
        numberOfChannels: 1,
        timestamp: bytes / 48000,
      });
      bytes += data.byteLength;
      try {
        await source.add(sample);
      } finally {
        sample.close();
      }
    },
    async done() {
      if (lens) lens.frame = undefined;
      source.close();
      await frame;
      if (failed) throw new Error('Video encoder stopped');
      video?.close();
      await out.finalize();
      return new Blob([target.buffer!], { type: video ? 'video/mp4' : 'audio/mp4' });
    },
    close() {
      if (lens) lens.frame = undefined;
      if (out.state === 'started') void out.cancel().catch(() => {});
    },
  };
}
