// Loaded only for MP4 notes. The recorder, upload and voice player never wait for this module.
import {
  BlobSource,
  BufferTarget,
  EncodedAudioPacketSource,
  type EncodedPacket,
  EncodedPacketSink,
  EncodedVideoPacketSource,
  Input,
  type InputTrack,
  MP4,
  Mp4OutputFormat,
  Output,
} from 'mediabunny';

// A plausible browser clock can hide a wrapped final frame. Read timing without decoding media.
export async function videoDuration(file: Blob) {
  const input = new Input({
    source: new BlobSource(file, { maxCacheSize: 256 * 1024, useStreamReader: false }),
    formats: [MP4],
  });
  try {
    const tracks = await input.getVideoTracks();
    return tracks.length === 1 ? await tracks[0].computeDuration({ metadataOnly: true }) : 0;
  } finally {
    input.dispose();
  }
}

// WebKit can drop a fragment of the sound it re-records. Keep exact packets, including AAC priming.
async function copy(
  track: InputTrack,
  write: (packet: EncodedPacket, first: boolean) => Promise<void>,
  signal: AbortSignal
) {
  const video = track.isVideoTrack();
  const hz = await track.getTimeResolution();
  let start: number | undefined,
    end = 0;
  for await (const packet of new EncodedPacketSink(track).packets()) {
    signal.throwIfAborted();
    const first = start === undefined;
    start ??= packet.timestamp;
    // Normalize the first frame. As in chat_notes._retime_mp4, WebKit sometimes
    // writes a tiny negative final hold as an unsigned 32-bit count of ticks.
    const timestamp = packet.timestamp - (video ? start : 0);
    const remaining = 2 ** 32 - Math.round(packet.duration * hz);
    const duration = video && remaining > 0 && remaining <= hz ? 1 / hz : packet.duration;
    end = Math.max(end, timestamp + duration);
    await write(video ? packet.clone({ timestamp, duration }) : packet, first);
  }
  if (!Number.isFinite(end) || end <= 0) throw Error();
  return end;
}

export async function noteMovie(movie: Blob, speech: Blob, signal: AbortSignal) {
  signal.throwIfAborted();
  if (movie.size > 24_000_000 || speech.size > 2_400_000) throw Error();
  const read = (blob: Blob) => new Input({ source: new BlobSource(blob), formats: [MP4] });
  const picture = read(movie),
    voice = read(speech);
  const target = new BufferTarget();
  const out = new Output({ format: new Mp4OutputFormat({ fastStart: false }), target });
  try {
    const [v, a] = await Promise.all([
      picture.getPrimaryVideoTrack(),
      voice.getPrimaryAudioTrack(),
    ]);
    if (!v || !a || (await v.getCodec()) !== 'avc' || (await a.getCodec()) !== 'aac') throw Error();
    const [video, audio] = await Promise.all([v.getDecoderConfig(), a.getDecoderConfig()]);
    if (!video || !audio) throw Error();
    const frames = new EncodedVideoPacketSource('avc');
    const sound = new EncodedAudioPacketSource('aac');
    out.addVideoTrack(frames);
    out.addAudioTrack(sound);
    out.setMetadataTags({ creationTime: null });
    await out.start();
    const [shown, spoken] = await Promise.all([
      copy(
        v,
        (p, first) => frames.add(p, first ? { decoderConfig: video } : undefined),
        signal
      ).finally(() => frames.close()),
      copy(
        a,
        (p, first) => sound.add(p, first ? { decoderConfig: audio } : undefined),
        signal
      ).finally(() => sound.close()),
    ]);
    // Allow recorder pre-roll and the last canvas refresh, never a partial movie.
    if (shown < spoken * 0.8 || Math.abs(shown - spoken) > 0.25) throw Error();
    await out.finalize();
    signal.throwIfAborted();
    return new Blob([target.buffer!], { type: 'video/mp4' });
  } finally {
    picture.dispose();
    voice.dispose();
    if (out.state !== 'finalized') await out.cancel();
  }
}
