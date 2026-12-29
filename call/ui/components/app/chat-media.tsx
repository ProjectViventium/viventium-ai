'use client';

import { useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { RpcError } from 'livekit-client';
import { Loader, Pause, Play, X, ZoomIn, ZoomOut } from 'lucide-react';
import { useSessionContext } from '@livekit/components-react';
import * as Dialog from '@radix-ui/react-dialog';
import { gifCredit } from '@/lib/gif-search';
import type { Said } from '@/lib/native-call';
import { continueVideo } from '@/lib/note-playback';
import { noteLevel } from '@/lib/note-recorder';
import { isGif } from '@/lib/outbox';
import { useSoulBody } from '@/lib/soul-choice';
import { closeGraph, openGraph, whenQuiet } from '@/lib/sound-graph';
import { AttachedFiles, GifButton, type SentFile, gifTitles, useGifMotion } from './attached-files';
import { fetchNote, useChatReady } from './file-link';
import { type Clip, LiveAudio, NoteActions } from './note-actions';
import { NotePlayer, progress, validVideoTime } from './note-player';
import { SoulShape } from './soul-shape';

type Media =
  | NonNullable<Said['note']>
  | { kind: 'photo'; id: string; type: string; title: string; credit?: never };

// Pause private playback when the call or recording needs the device.
let audible: Pick<HTMLMediaElement, 'pause'> | undefined;
function listen(next: Pick<HTMLMediaElement, 'pause'>) {
  if (audible && audible !== next) audible.pause();
  audible = next;
}

// Keep the last few completed face renders ready when scrolling back. Never retain a withdrawn row.
const offscreen = new Set<() => void>();

/** The original is the recorded speech. Render the selected face on this device as it plays,
 * keeping a real video for replay without capturing the conversation, camera or microphone. */
function VideoReply({
  clip,
  busy,
  position,
  setPlaying,
  movie,
  setMovie,
  voiceOnly,
  onVoice,
}: {
  clip: Clip;
  busy: boolean;
  position: React.RefObject<number>;
  setPlaying: (playing: boolean) => void;
  movie?: Clip;
  setMovie: (m?: Clip) => void;
  voiceOnly: boolean;
  onVoice: () => void;
}) {
  const src = clip.url;
  const [selected] = useSoulBody();
  const body = selected === 'art' ? 'brain' : selected;
  const stage = useRef<HTMLDivElement>(null);
  const stamp = useRef<HTMLSpanElement>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'playing' | 'paused'>('idle');
  const startVoice = useRef(false);
  const lifetime = useRef<{ abort(): void; pause(): void; resume(): Promise<void> } | null>(null);
  // The first play renders the face. Its replacement is still the same keyboard control.
  const hadFocus = useRef(false);
  const playButton = useCallback((button: HTMLButtonElement | null) => {
    if (!button) return;
    if (hadFocus.current && document.activeElement === document.body)
      button.focus({ preventScroll: true });
    return () => {
      hadFocus.current = document.activeElement === button;
    };
  }, []);

  useLayoutEffect(() => {
    if (busy && !movie) setState('idle');
    return () => lifetime.current?.abort();
  }, [busy, movie]);
  useEffect(
    () => () => {
      if (movie) URL.revokeObjectURL(movie.url);
    },
    [movie]
  );
  async function play() {
    const host = stage.current;
    if (!host || document.hidden || busy || state === 'loading' || window.vivCallActive) return;
    if (state === 'playing') return lifetime.current?.pause();
    if (state === 'paused') return lifetime.current?.resume();
    setState('loading');
    const session = new AbortController();
    const signal = session.signal;
    const fallback = () => {
      if (signal.aborted) return;
      session.abort();
      onVoice();
    };
    // A WebKit graph can stop advancing after an interruption, even in the running state.
    // Bound startup and the recorder's final flush, never the time the person takes to listen.
    let deadline = setTimeout(fallback, 3000);
    const control = {
      abort: () => session.abort(),
      pause: () => {
        session.abort();
        setState('idle');
      },
      resume: async () => {},
    };
    lifetime.current = control;
    signal.addEventListener(
      'abort',
      () => {
        clearTimeout(deadline);
        if (audible === control) audible = undefined;
        lifetime.current = null;
        setPlaying(false);
      },
      { once: true }
    );
    const away = () => {
      if (document.hidden || window.vivCallActive) {
        session.abort();
        setState('idle');
      }
    };
    document.addEventListener('visibilitychange', away, { signal });
    window.addEventListener('vivCallActive', away, { signal });
    listen(control);
    try {
      let ctx = openGraph();
      if (!ctx) {
        clearTimeout(deadline); // (she is to be heard: it plays as soon as she is through)
        await new Promise<void>((done) => signal.addEventListener('abort', whenQuiet(done)));
        deadline = setTimeout(fallback, 3000);
        ctx = openGraph()!;
      }
      signal.addEventListener('abort', () => closeGraph(ctx), { once: true });
      // One clock for sound, face and export. WebKit drops the start of speech when an
      // audio element is routed back through createMediaElementSource.
      const [buffer, { mount }] = await Promise.all([
        clip.bytes.arrayBuffer().then((bytes) => ctx.decodeAudioData(bytes)),
        import('@/lib/soul/presence'),
        ctx.resume(),
      ]);
      if (signal.aborted) return;
      const meter = ctx.createAnalyser();
      const level = noteLevel(meter);
      const face = await mount(host, {
        signal,
        body,
        theme: 'dark',
        sample: () => ({ activity: 'speaking', audio: { in: 0, out: level() } }),
      });
      if (!face.ok || signal.aborted) throw Error();
      signal.addEventListener('abort', () => face.destroy(), { once: true });
      if (ctx.currentTime === 0) {
        await new Promise((resolve) => setTimeout(resolve, 55));
        if (signal.aborted) return;
        if (ctx.currentTime === 0) {
          await ctx.suspend();
          await ctx.resume();
          await new Promise((resolve) => setTimeout(resolve, 55));
          if (!ctx.currentTime || signal.aborted) throw Error();
        }
      }
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(meter);
      meter.connect(ctx.destination);
      let encoder: MediaRecorder | undefined;
      let finished = false;
      // Resuming after a call must never offer just the rest of the movie as the full answer.
      const offset = position.current;
      if (!offset) {
        const movie = host.querySelector('canvas')!.captureStream(24);
        signal.addEventListener('abort', () => movie.getTracks().forEach((t) => t.stop()), {
          once: true,
        });
        const sound = ctx.createMediaStreamDestination();
        movie.addTrack(sound.stream.getAudioTracks()[0]);
        meter.connect(sound);
        const recorder = new MediaRecorder(movie, { videoBitsPerSecond: 480000 });
        const chunks: Blob[] = [];
        recorder.ondataavailable = (e) => {
          if (e.data.size) chunks.push(e.data);
        };
        // Fetch the packet writer during playback. Text, voice and WebM never load it.
        const mp4 = () => import('@/lib/note-movie');
        recorder.onstart = () => {
          if (recorder.mimeType.startsWith('video/mp4')) void mp4().catch(() => {});
        };
        recorder.onstop = async () => {
          if (signal.aborted) return;
          if (!finished || !chunks.length) return fallback();
          let bytes = new Blob(chunks, { type: recorder.mimeType });
          if (bytes.type.startsWith('video/mp4')) {
            try {
              const { noteMovie } = await mp4();
              bytes = await noteMovie(bytes, clip.bytes, signal);
            } catch {
              return fallback();
            }
            if (signal.aborted) return;
          }
          setMovie({ bytes, url: URL.createObjectURL(bytes) });
          setState('idle');
          session.abort();
        };
        recorder.onerror = fallback;
        encoder = recorder;
      }
      let frame = 0,
        waitingAt = Infinity,
        began = Infinity;
      const tick = () => {
        if (ctx.currentTime > waitingAt) {
          waitingAt = Infinity;
          clearTimeout(deadline);
        }
        const at = offset + Math.max(0, ctx.currentTime - began);
        position.current = at < buffer.duration ? at : 0;
        if (stamp.current) progress(stamp.current, buffer.duration, at);
        frame = requestAnimationFrame(tick);
      };
      signal.addEventListener(
        'abort',
        () => {
          source.onended = null;
          cancelAnimationFrame(frame);
          if (encoder && encoder.state !== 'inactive') encoder.stop();
        },
        { once: true }
      );
      source.onended = () => {
        if (signal.aborted) return;
        cancelAnimationFrame(frame);
        position.current = 0;
        if (encoder && encoder.state !== 'recording') return fallback();
        finished = true;
        clearTimeout(deadline);
        if (!encoder) {
          setState('idle');
          session.abort();
          if (stamp.current) progress(stamp.current, buffer.duration, 0);
          return;
        }
        setState('loading');
        deadline = setTimeout(fallback, 2000);
        try {
          encoder.stop();
        } catch {
          fallback();
        }
      };
      control.pause = () => {
        if (signal.aborted || finished) return;
        if (audible === control) audible = undefined;
        clearTimeout(deadline);
        cancelAnimationFrame(frame);
        // Keep the recorder open around the audio clock so a pause doesn't cut a syllable.
        void ctx
          .suspend()
          .then(() => {
            if (
              !signal.aborted &&
              !finished &&
              audible !== control &&
              encoder?.state === 'recording'
            )
              encoder.pause();
          })
          .catch(fallback);
        setPlaying(false);
        setState('paused');
      };
      control.resume = async () => {
        listen(control);
        setState('loading');
        deadline = setTimeout(fallback, 3000);
        try {
          if (encoder?.state === 'paused') encoder.resume();
          await ctx.resume();
          if (signal.aborted || finished || audible !== control) return;
          run();
        } catch {
          fallback();
        }
      };
      const run = () => {
        waitingAt = ctx.currentTime;
        face.invalidate();
        tick();
        setPlaying(true);
        setState('playing');
      };
      if (document.hidden || window.vivCallActive) return away();
      encoder?.start();
      began = ctx.currentTime + 0.05;
      source.start(began, offset);
      run();
    } catch {
      // If this device can't render, the same Play gesture can still start the speech.
      // A late timeout, interrupted session or failed export must never trigger a replay.
      startVoice.current =
        !signal.aborted && audible === control && !document.hidden && !window.vivCallActive;
      fallback();
    }
  }
  if (movie)
    return (
      <NotePlayer
        src={movie.url}
        playButton={playButton}
        label="Video reply"
        onInvalid={() => {
          setMovie();
          onVoice();
        }}
      />
    );
  if (voiceOnly)
    return (
      <NotePlayer
        src={src}
        blob={clip.bytes}
        start={startVoice.current && !busy}
        resumeAt={position.current}
        label="Voice reply"
        playButton={playButton}
      />
    );
  return (
    <>
      {!busy && (
        <audio
          src={src}
          preload="metadata"
          onLoadedMetadata={(e) => {
            if (stamp.current) progress(stamp.current, e.currentTarget.duration, position.current);
          }}
        />
      )}
      <button
        type="button"
        ref={playButton}
        className="vx-reply"
        data-playing={state === 'playing' || undefined}
        aria-label={
          state === 'playing'
            ? 'Pause video reply'
            : position.current || state === 'paused'
              ? 'Resume video reply'
              : 'Play video reply'
        }
        aria-busy={state === 'loading'}
        onClick={() => void play()}
      >
        <div ref={stage} />
        <span className="vx-poster">
          <SoulShape body={body} poster />
        </span>
        {state === 'playing' ? <Pause /> : <Play />}
        <span className="vx-stamp" ref={stamp} />
      </button>
    </>
  );
}

/** Move only the open photo. Keep the point under the two fingers and stop at the picture's edges. */
function OpenPhoto({ src, name }: { src: string; name: string }) {
  const image = useRef<HTMLImageElement>(null);
  const [large, setLarge] = useState(false);
  const pose = useRef({
    x: 0,
    y: 0,
    scale: 1,
    moved: false,
    fingers: new Map<number, PointerEvent>(),
  });
  const frame = useRef<DOMRect>(undefined);
  const show = useCallback((scale: number, x = 0, y = 0) => {
    const img = image.current;
    if (!img?.naturalWidth) return;
    const p = pose.current;
    const { width: w, height: h } = (frame.current ??= img.parentElement!.getBoundingClientRect());
    const fit = Math.min(w / img.naturalWidth, h / img.naturalHeight);
    const limit = (n: number, over: number) =>
      Math.sign(n) * Math.min(Math.abs(n), Math.max(0, over / 2));
    p.x = limit(x, img.naturalWidth * fit * scale - w);
    p.y = limit(y, img.naturalHeight * fit * scale - h);
    if (scale > 1 !== p.scale > 1) setLarge(scale > 1);
    p.scale = scale;
    img.style.transform = scale > 1 ? `translate3d(${p.x}px,${p.y}px,0) scale(${scale})` : '';
  }, []);
  useLayoutEffect(() => {
    const resize = new ResizeObserver(() => {
      frame.current = undefined;
      if (pose.current.scale !== 1) show(1);
    });
    resize.observe(image.current!);
    return () => resize.disconnect();
  }, [show]);
  function move(e: React.PointerEvent<HTMLImageElement>) {
    const p = pose.current;
    const was = p.fingers.get(e.pointerId);
    if (!was) return;
    const other = [...p.fingers.values()].find((f) => f !== was);
    const dx = e.clientX - was.clientX,
      dy = e.clientY - was.clientY;
    if (!other && !p.moved && Math.hypot(dx, dy) < 5) return;
    p.moved = true;
    p.fingers.set(e.pointerId, e.nativeEvent);
    if (!other) return show(p.scale, p.x + dx, p.y + dy);
    const distance = (a: PointerEvent) =>
      Math.hypot(a.clientX - other.clientX, a.clientY - other.clientY);
    const ratio = distance(e.nativeEvent) / Math.max(1, distance(was));
    const scale = Math.max(1, Math.min(5, p.scale * ratio));
    const r = (frame.current ??= e.currentTarget.parentElement!.getBoundingClientRect());
    const factor = 1 - scale / p.scale;
    show(
      scale,
      p.x + dx / 2 + ((was.clientX + other.clientX - r.width) / 2 - r.left - p.x) * factor,
      p.y + dy / 2 + ((was.clientY + other.clientY - r.height) / 2 - r.top - p.y) * factor
    );
  }
  return (
    <>
      <Dialog.Close
        aria-label="Close photo"
        className="vx-view"
        onClick={(e) => {
          if (pose.current.moved && e.detail && e.target === image.current) e.preventDefault();
        }}
      >
        <span>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            ref={image}
            src={src}
            alt={name}
            draggable={false}
            onPointerDown={(e) => {
              const p = pose.current;
              if (e.button !== 0 || p.fingers.size >= 2) return;
              p.moved = p.fingers.size > 0;
              p.fingers.set(e.pointerId, e.nativeEvent);
              e.currentTarget.setPointerCapture(e.pointerId);
            }}
            onLostPointerCapture={(e) => pose.current.fingers.delete(e.pointerId)}
            onPointerMove={move}
          />
        </span>
        <X aria-hidden />
      </Dialog.Close>
      <button
        type="button"
        aria-label={large ? 'Fit photo' : 'Zoom in'}
        onClick={() => show(large ? 1 : 2)}
      >
        {large ? <ZoomOut aria-hidden /> : <ZoomIn aria-hidden />}
      </button>
    </>
  );
}

function Photo({ src, name }: { src: string; name: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) return <span>Couldn’t preview {name}.</span>;
  return (
    <Dialog.Root>
      <Dialog.Trigger aria-label={`Open photo ${name}`} className="grid place-items-center">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={src} alt={name} decoding="async" onError={() => setFailed(true)} />
      </Dialog.Trigger>
      <Dialog.Portal>
        {/* A pinch in the portal must never start the underlying message's long press. */}
        <Dialog.Content
          aria-describedby={undefined}
          className="vx-photo"
          onPointerDown={(event) => event.stopPropagation()}
          onContextMenu={(event) => event.stopPropagation()}
        >
          <Dialog.Title className="sr-only">{name}</Dialog.Title>
          <OpenPhoto src={src} name={name} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** Keep ordinary files together unless a picture or reaction can stand on its own. */
export function SentFiles({
  files,
  mask,
  caption,
}: {
  files: SentFile[];
  mask?: string;
  caption: boolean;
}) {
  const local = (file: SentFile, i: number): file is File =>
    file instanceof File && (mask === undefined ? isGif(file) : mask[i] === '1');
  const picture = (file: SentFile) =>
    file.photo ||
    (file instanceof File && ['image/jpeg', 'image/png', 'image/webp'].includes(file.type));
  const gap = caption ? 'mb-1' : undefined;
  if (!files.some((file, i) => file.gif || picture(file) || local(file, i)))
    return <AttachedFiles files={files} className={gap} />;
  return files.map((file, i) => {
    if (file.gif)
      return (
        <ChatMedia
          key={file.gif}
          kind="gif"
          reply={false}
          note={{
            kind: 'gif',
            id: file.gif,
            type: file.type,
            credit: gifCredit(file.name),
            title: file.name.split(' · GifSnap ')[0],
          }}
        />
      );
    if (local(file, i)) return <ChatMedia key={i} kind="gif" reply={false} file={file} />;
    if (picture(file))
      return (
        <ChatMedia
          key={file.photo ?? i}
          kind="photo"
          reply={false}
          file={file instanceof File ? file : undefined}
          note={
            file.photo
              ? { kind: 'photo', id: file.photo, type: file.type, title: file.name }
              : undefined
          }
        />
      );
    return <AttachedFiles key={i} files={[file]} className={gap} />;
  });
}

export function ChatMedia({
  turn,
  note,
  file,
  cover,
  kind,
  reply,
}: {
  turn?: string;
  note?: Media;
  file?: File;
  cover?: string;
  kind: string;
  reply: boolean;
}) {
  const { room } = useSessionContext();
  const live = useContext(LiveAudio);
  const busy = live && kind !== 'gif' && kind !== 'photo';
  const linked = useChatReady(room);
  const host = useRef<HTMLDivElement>(null);
  // An unreadable sibling can leave the draft before delivery. Its slot must not keep its bytes.
  const [loaded, setClip] = useState<Clip>();
  const clip = !file || loaded?.bytes === file ? loaded : undefined;
  const [movie, setMovie] = useState<Clip>();
  const [voiceInstead, setVoiceInstead] = useState<string>();
  const src = clip?.url;
  // Only seeking needs a verified timeline. A kept film can play offline.
  const [checked, setChecked] = useState<string>();
  const checking = !note && file?.type === 'video/mp4' && !!src && checked !== src;
  const [error, setError] = useState('');
  const [again, retry] = useState(0);
  const [show, setShow] = useState(false);
  const [playing, setPlaying] = useState(false);
  const player = useRef<HTMLMediaElement | null>(null);
  const bookmark = useRef(0);
  const motion = useGifMotion(kind === 'gif');
  const credit = kind === 'gif' ? (note?.credit ?? gifCredit(file?.name)) : undefined;
  const title = (file && gifTitles.get(file)) ?? note?.title ?? file?.name;
  const id = note?.id,
    type = note?.type;
  // Stream long narrations instead of decoding an unbounded buffer. Keep the layout
  // and download options in sync with the actual player if rendering is unavailable.
  const voiceOnly =
    !!clip &&
    kind === 'video' &&
    !!type?.startsWith('audio/') &&
    (voiceInstead === src || clip.bytes.size > 2_400_000);
  useEffect(() => {
    if (!host.current) return;
    let clear: number | undefined;
    const observer = new IntersectionObserver(
      ([entry]) => {
        window.clearTimeout(clear);
        if (entry.isIntersecting) setShow(true);
        else clear = window.setTimeout(() => setShow(false), 10_000);
      },
      {
        root: host.current.closest('[data-slot="message-scroller-viewport"]'),
        // The next film is ready when one ends, also below a long reply.
        rootMargin: kind === 'video' ? '200px 0px 600px' : '200px',
      }
    );
    observer.observe(host.current);
    return () => {
      window.clearTimeout(clear);
      observer.disconnect();
    };
  }, [kind]);
  // A call pauses native players in place. A withdrawal must also discard the buffered sound.
  useLayoutEffect(() => {
    if (busy) {
      player.current?.pause();
      setPlaying(false);
    }
  }, [busy]);
  useLayoutEffect(() => {
    return () => {
      const el = player.current;
      if (el) {
        if (el === audible) audible = undefined;
        el.pause();
        el.removeAttribute('src');
        el.load();
        player.current = null;
      }
    };
  }, [src]);
  useEffect(
    () => () => {
      if (src) URL.revokeObjectURL(src);
    },
    [src]
  );
  const keep = show || playing;
  useEffect(() => {
    if (keep) return;
    const release = () => {
      // A call temporarily replaces a rendered face's sound with an unplayed element.
      const el =
        host.current?.querySelector<HTMLMediaElement>('.vx-voice audio, .vx-movie video') ??
        player.current;
      if (el) bookmark.current = el.ended ? 0 : el.currentTime;
      setClip(undefined);
      setMovie(undefined);
    };
    if (!movie || movie.bytes.size > 12_000_000) return release();
    offscreen.add(release);
    if (offscreen.size > 3) {
      const oldest = offscreen.values().next().value!;
      offscreen.delete(oldest);
      oldest();
    }
    return () => {
      offscreen.delete(release);
    };
  }, [keep, movie]);
  useEffect(() => {
    if (!keep || src) return;
    const request = new AbortController();
    setError('');
    const load = async () => {
      try {
        const bytes =
          file ??
          (id && type && linked && room && (await fetchNote(room, id, type, request.signal)));
        if (!bytes || request.signal.aborted) return;
        setClip({
          bytes,
          url: URL.createObjectURL(bytes),
          name: kind === 'photo' ? title : credit && 'GIF' + credit.slice(credit.lastIndexOf('.')),
        });
      } catch (error) {
        if (!request.signal.aborted)
          setError(
            error instanceof RpcError && error.code === 2000 ? error.message : 'Tap to retry.'
          );
      }
    };
    void load();
    return () => request.abort();
  }, [id, type, linked, room, again, file, keep, src, credit, kind, title]);

  return (
    <div
      className="vx-note"
      data-kind={voiceOnly ? 'voice' : kind}
      data-film={note && kind === 'video' && type?.startsWith('video/') ? '' : undefined}
      data-loading={!clip && !error && show && linked ? '' : undefined}
      inert={busy}
      ref={host}
      onLoadCapture={(e) => {
        if (e.target instanceof HTMLImageElement) e.target.dataset.ready = '';
      }}
      onLoadedMetadataCapture={(e) => {
        const media = e.target as HTMLVideoElement;
        if (!checking || !validVideoTime(media.duration)) return;
        void import('@/lib/note-movie')
          .then(({ videoDuration }) => videoDuration(file))
          .then((duration) => {
            if (validVideoTime(duration) && host.current?.contains(media)) setChecked(src);
          })
          .catch(() => {});
      }}
      onPlayCapture={(e) => {
        const next = e.target as HTMLMediaElement;
        if (busy || window.vivCallActive) return next.pause();
        listen(next);
        player.current = next;
        setPlaying(true);
      }}
      onPauseCapture={() => setPlaying(false)}
      onEndedCapture={(e) => {
        const el = e.target;
        if (
          !busy &&
          !window.vivCallActive &&
          !document.hidden &&
          el instanceof HTMLVideoElement &&
          el === audible &&
          el.ended &&
          e.currentTarget.hasAttribute('data-film')
        )
          continueVideo(el);
      }}
    >
      {cover && !error && !clip && show && (file || linked) && (
        <span
          className="vx-cover motion-safe:after:animate-spin"
          style={{ backgroundImage: `url(${cover})` }}
          aria-hidden
        />
      )}
      {error ? (
        <button type="button" onClick={() => retry(again + 1)}>
          {(kind === 'gif' || kind === 'photo') && title && title + ' '}
          {error}
        </button>
      ) : !clip ? (
        <>
          <span role="status" className="sr-only">
            {linked || file ? 'Loading…' : 'Waiting for connection…'}
          </span>
          {/* Its own card stands there at once: the same size, at rest. */}
          {kind === 'voice' && (
            <span className="vx-voice opacity-65" aria-hidden>
              <span className="vx-play">
                {!note && !file && <Loader className="motion-safe:animate-spin" />}
              </span>
              <span className="vx-rail flex-1" />
            </span>
          )}
          {kind === 'video' && !cover && (
            <span className="bg-foreground/5 size-full rounded-full" aria-hidden />
          )}
        </>
      ) : (
        <NoteActions clip={movie ?? clip} turn={turn} busy={live}>
          {kind === 'photo' ? (
            <Photo key={src} src={clip.url} name={title || 'Photo'} />
          ) : kind === 'gif' ? (
            <GifButton src={clip.url} bytes={clip.bytes} title={title} motion={motion} />
          ) : kind === 'voice' ? (
            <NotePlayer
              key={src}
              blob={clip.bytes}
              resumeAt={bookmark.current}
              src={clip.url}
              label={reply ? 'Voice reply' : 'Voice note'}
            />
          ) : type?.startsWith('audio/') ? (
            <VideoReply
              key={src}
              clip={clip}
              busy={busy}
              movie={movie}
              setMovie={setMovie}
              voiceOnly={voiceOnly}
              onVoice={() => setVoiceInstead(src)}
              position={bookmark}
              setPlaying={setPlaying}
            />
          ) : (
            <NotePlayer
              key={src}
              src={clip.url}
              poster={cover}
              checking={checking}
              label="Video note"
              resumeAt={bookmark.current}
            />
          )}
        </NoteActions>
      )}
    </div>
  );
}
