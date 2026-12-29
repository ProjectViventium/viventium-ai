type Facing = 'user' | 'environment';
export type NoteCamera = {
  input: MediaStream;
  facing: Facing;
  alternate: Promise<boolean>;
  flip: () => Promise<boolean>;
  close: () => void;
};

// Replacing a MediaRecorder track ends the file. Keep the microphone and one
// video track for the whole take, drawing only when the active lens has a frame.
export async function noteCamera(
  media: MediaStream,
  live: () => boolean,
  interrupted: () => void
): Promise<NoteCamera | undefined> {
  const first = media.getVideoTracks()[0];
  const facing = first?.getSettings?.().facingMode;
  if (facing !== 'user' && facing !== 'environment') return;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 480;
  const ctx = canvas.getContext('2d', { alpha: false });
  if (!canvas.captureStream || !ctx || !HTMLVideoElement.prototype.requestVideoFrameCallback)
    return;
  // Discovery can take longer than the first frame. Only the switch needs its answer.
  let single = false;
  const alternate = navigator.mediaDevices.enumerateDevices().then(
    (devices) => devices.filter((d) => d.kind === 'videoinput').length > 1,
    () => false
  );
  void alternate.then((ok) => (single = !ok));

  let active: HTMLVideoElement | undefined;
  let opening: HTMLVideoElement | undefined;
  let busy = false;
  let closed = false;
  const usable = () => !closed && live();
  function detach(video?: HTMLVideoElement) {
    if (!video) return;
    const stream = video.srcObject as MediaStream | null;
    video.srcObject = null;
    stream?.getVideoTracks().forEach((track) => track.stop());
  }
  const draw = (video: HTMLVideoElement, track: MediaStreamTrack) => {
    // A final callback from a stopped camera can contain an all-black frame.
    if (video !== active || !usable() || track.readyState !== 'live') return;
    const { videoWidth: w, videoHeight: h } = video;
    const s = Math.min(w, h);
    if (s && !track.muted && video.readyState >= 2)
      ctx.drawImage(video, (w - s) / 2, (h - s) / 2, s, s, 0, 0, canvas.width, canvas.height);
    video.requestVideoFrameCallback(() => draw(video, track));
  };
  async function attach(track: MediaStreamTrack) {
    const video = document.createElement('video');
    opening = video;
    video.muted = true;
    video.playsInline = true;
    video.srcObject = new MediaStream([track]);
    // Keep the prior image until a decoded frame from the new lens is available.
    const ready = new Promise<void>((resolve) => video.requestVideoFrameCallback(() => resolve()));
    await Promise.all([video.play(), ready]);
    if (
      single ||
      !usable() ||
      video !== opening ||
      track.readyState !== 'live' ||
      track.muted ||
      !video.videoWidth
    )
      throw new Error();
    const previous = active;
    active = video;
    opening = undefined;
    const lost = () => {
      if (video === active && !busy && usable()) interrupted();
    };
    track.addEventListener('mute', lost);
    track.addEventListener('ended', lost);
    draw(video, track);
    detach(previous);
  }

  const output = canvas.captureStream();
  const camera: NoteCamera = {
    input: new MediaStream([...media.getAudioTracks(), ...output.getVideoTracks()]),
    facing,
    alternate,
    close() {
      closed = true;
      detach(active);
      detach(opening);
      output.getTracks().forEach((track) => track.stop());
    },
    async flip() {
      if (busy || !usable()) return false;
      busy = true;
      const next = camera.facing === 'user' ? 'environment' : 'user';
      const timeout = window.setTimeout(() => {
        if (usable()) interrupted();
      }, 4000);
      try {
        const source = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: {
            facingMode: { exact: next },
            width: { ideal: 480 },
            height: { ideal: 480 },
            frameRate: { ideal: 24 },
          },
        });
        const track = source.getVideoTracks()[0];
        const mode = track?.getSettings().facingMode;
        if (!usable() || !track || (mode && mode !== next)) {
          source.getTracks().forEach((t) => t.stop());
          throw new Error();
        }
        await attach(track);
        camera.facing = next;
        return true;
      } catch {
        detach(opening);
        // Some devices retire the old camera before the replacement starts.
        const old = (active?.srcObject as MediaStream | null)?.getVideoTracks()[0];
        if (usable() && (!old || old.readyState !== 'live' || old.muted)) interrupted();
        return false;
      } finally {
        window.clearTimeout(timeout);
        busy = false;
      }
    },
  };
  try {
    await attach(first);
    return camera;
  } catch {
    // A device without a usable frame callback can still record the raw stream.
    if (opening) opening.srcObject = null;
    camera.close();
  }
}
