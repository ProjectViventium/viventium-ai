type Facing = 'user' | 'environment';
const selection = 'viv.note-lens';
const bounds = { width: { ideal: 480 }, height: { ideal: 480 }, frameRate: { ideal: 24 } };
type Lens = Pick<MediaDeviceInfo, 'kind' | 'deviceId' | 'label'>;

export function chooseLens(devices: Lens[], physical: string[], chosen?: string) {
  const lenses = devices.filter((d) => d.kind === 'videoinput' && d.deviceId);
  return (
    lenses.find((d) => d.deviceId === chosen) ?? lenses.find((d) => physical.includes(d.label))
  )?.deviceId;
}

// WebKit can conceal device IDs until the first camera grant. In that case
// use the first stream only for discovery, before displaying or encoding it.
export async function macLens(live: () => boolean, physical: () => Promise<string[] | undefined>) {
  let chosen: string | undefined;
  try {
    chosen = localStorage.getItem(selection) ?? undefined;
  } catch {}
  const pick = async () => {
    const [devices, real] = await Promise.all([
      navigator.mediaDevices.enumerateDevices(),
      physical(),
    ]);
    const id = real && chooseLens(devices, real, chosen);
    if (
      real &&
      !id &&
      ((!real.length && !chosen) || devices.some((d) => d.kind === 'videoinput' && d.label))
    )
      throw new DOMException('', 'NotFoundError');
    return id;
  };
  const start = async (id?: string) => {
    if (!live()) throw new Error();
    return navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { ...bounds, ...(id ? { deviceId: { exact: id } } : { facingMode: 'user' }) },
    });
  };
  const known = await pick();
  if (known) return start(known);
  const first = await start();
  try {
    const id = live() && (await pick());
    if (!id || !live()) throw new DOMException('', 'NotFoundError');
    if (first.getVideoTracks()[0]?.getSettings().deviceId === id) return first;
    first.getTracks().forEach((t) => t.stop());
    return start(id);
  } catch (error) {
    first.getTracks().forEach((t) => t.stop());
    throw error;
  }
}
export type NoteCamera = {
  input: MediaStream;
  canvas: HTMLCanvasElement;
  frame?: () => void;
  desktop: boolean;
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
  interrupted: () => void,
  direct = false,
  desktop = false
): Promise<NoteCamera | undefined> {
  const first = media.getVideoTracks()[0];
  const initial = first?.getSettings?.();
  const facing = desktop ? 'user' : initial?.facingMode;
  let device = initial?.deviceId;
  if (facing !== 'user' && facing !== 'environment') return;
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 480;
  const ctx = canvas.getContext('2d', { alpha: false });
  if (!canvas.captureStream || !ctx || !HTMLVideoElement.prototype.requestVideoFrameCallback)
    return;
  // Discovery can take longer than the first frame. Only the switch needs its answer.
  let single = false;
  let choices: string[] = [];
  const alternate = navigator.mediaDevices.enumerateDevices().then(
    (devices) => {
      choices = devices.filter((d) => d.kind === 'videoinput').map((d) => d.deviceId);
      return choices.length > 1;
    },
    () => false
  );
  void alternate.then((ok) => (single = !ok));

  let active: HTMLVideoElement | undefined;
  let opening: HTMLVideoElement | undefined;
  let cancelFlip: (() => void) | undefined;
  let closed = false;
  let muted: number | undefined;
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
    if (s && !track.muted && video.readyState >= 2) {
      ctx.drawImage(video, (w - s) / 2, (h - s) / 2, s, s, 0, 0, canvas.width, canvas.height);
      camera.frame?.();
    }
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
      (!direct && single) ||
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
      if (video === active && !cancelFlip && usable()) interrupted();
    };
    window.clearTimeout(muted);
    track.addEventListener('mute', () => {
      if (video !== active || !usable() || cancelFlip) return;
      window.clearTimeout(muted);
      muted = window.setTimeout(() => {
        if (track.muted) lost();
      }, 1500);
    });
    track.addEventListener('unmute', () => {
      if (video === active) window.clearTimeout(muted);
    });
    track.addEventListener('ended', lost);
    draw(video, track);
    detach(previous);
  }

  const output = canvas.captureStream();
  const camera: NoteCamera = {
    canvas,
    desktop,
    input: new MediaStream([...media.getAudioTracks(), ...output.getVideoTracks()]),
    facing,
    alternate,
    close() {
      closed = true;
      cancelFlip?.();
      camera.frame = undefined;
      window.clearTimeout(muted);
      detach(active);
      detach(opening);
      output.getTracks().forEach((track) => track.stop());
    },
    async flip() {
      if (cancelFlip || !usable()) return false;
      const other = choices[(choices.indexOf(device ?? '') + 1) % choices.length];
      if (desktop && (!other || other === device)) return false;
      const next = camera.facing === 'user' ? 'environment' : 'user';
      let cancelled = false;
      const expired = new Promise<never>((_, reject) => {
        cancelFlip = () => {
          cancelled = true;
          reject(new Error());
        };
      });
      const timeout = window.setTimeout(cancelFlip!, 4000);
      const swap = async () => {
        const source = await navigator.mediaDevices.getUserMedia({
          audio: false,
          video: {
            ...bounds,
            ...(desktop ? { deviceId: { exact: other } } : { facingMode: { exact: next } }),
          },
        });
        const track = source.getVideoTracks()[0];
        const mode = track?.getSettings().facingMode;
        if (cancelled || !usable() || !track || (!desktop && mode && mode !== next)) {
          source.getTracks().forEach((t) => t.stop());
          throw new Error();
        }
        await attach(track);
      };
      try {
        await Promise.race([swap(), expired]);
        if (desktop) {
          device = other;
          try {
            localStorage.setItem(selection, other);
          } catch {}
        }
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
        cancelFlip = undefined;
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
