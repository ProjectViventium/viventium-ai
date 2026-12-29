'use client';

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { Pause, Play } from 'lucide-react';
import { nativePair } from '@/lib/native-call';
import { changeSpeed, playbackSpeed, ringTime, sizeFilm } from '@/lib/note-playback';
import { noteSeconds } from '@/lib/note-recorder';
import { noteSignal } from '@/lib/note-wave-audio';
import { noteCard } from '@/lib/note-wave-card';
import type { WaveSignal } from '@/lib/note-wave-signal';
import { useStill } from './light-canvas';
import { LiveAudio } from './note-actions';

// WebKit can wrap the final frame duration. The receiver repairs that timeline on receipt.
export const validVideoTime = (seconds: number) => seconds > 0 && seconds <= noteSeconds.video + 1;

type Paint = React.RefObject<NonNullable<ReturnType<typeof noteCard>>['paint'] | null>;
const shortNote = 4_000_000;

function Signal({
  blob,
  paint,
  range,
}: {
  blob: Blob;
  paint: Paint;
  range: React.RefObject<HTMLInputElement | null>;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [signal, setSignal] = useState<WaveSignal>();
  const still = useStill();
  useEffect(() => {
    if (blob.size > shortNote) return;
    const request = new AbortController();
    const bar = range.current;
    if (!bar) return;
    const visible = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        visible.disconnect();
        void noteSignal(blob, request.signal)
          .then((result) => {
            if (!request.signal.aborted) setSignal(result);
          })
          .catch(() => {}); // The native range remains available if analysis fails.
      },
      { rootMargin: '160px' }
    );
    visible.observe(bar);
    return () => {
      visible.disconnect();
      request.abort();
    };
  }, [blob, range]);
  useLayoutEffect(() => {
    if (!canvas.current || !signal || !range.current) return;
    const card = noteCard(canvas.current, signal, range.current, !!still);
    if (!card) return;
    paint.current = card.paint;
    return () => {
      card.dispose();
      paint.current = null;
    };
  }, [paint, range, signal, still]);
  return (
    <>
      {/* It stands until the glass is drawn, and stays where a machine cannot draw it. */}
      <span className="vx-rail" />
      {signal && <canvas ref={canvas} className="vx-signal" aria-hidden />}
    </>
  );
}

function clock(t: number) {
  return Math.floor(t / 60) + ':' + String(t % 60).padStart(2, '0');
}

// A few milliseconds of encoder padding should not double a one-second reply.
const seconds = (duration: number) => Math.max(1, Math.round(duration));

export function progress(
  stamp: HTMLSpanElement,
  duration: number,
  at: number,
  arc?: SVGPathElement | null
) {
  if (!Number.isFinite(duration) || !duration) return;
  const t = Math.max(0, Math.min(1, at / duration));
  const card = stamp.parentElement!;
  if (!('wave' in card.dataset)) card.style.setProperty('--played', (100 * t).toFixed(2) + '%');
  const total = seconds(duration);
  if (arc) {
    // A continuous path keeps the ring thin and smooth at phone scale.
    const angle = 2 * Math.PI * Math.min(t, 0.99999);
    const path = t
      ? `M50 2 A48 48 0 ${t > 0.5 ? 1 : 0} 1 ${50 + 48 * Math.sin(angle)} ${50 - 48 * Math.cos(angle)}`
      : '';
    if (arc.getAttribute('d') !== path) arc.setAttribute('d', path);
    if (stamp.dataset.duration !== clock(total)) stamp.dataset.duration = clock(total);
  }
  const text = clock(
    arc
      ? t === 1
        ? total
        : Math.floor(Math.max(0, at))
      : Math.min(total, Math.ceil(Math.max(0, duration - at)))
  );
  if (stamp.textContent !== text) stamp.textContent = text;
}

// The same gesture may become a seek, a short tap, a scroll or an action hold.
export type NotePress = { seek?: () => void; tap?: () => void };
export const NoteHold = createContext<React.RefObject<NotePress | null> | null>(null);

function Speed({ player }: { player: React.RefObject<HTMLMediaElement | null> }) {
  const [speed, setSpeed] = useState(playbackSpeed);
  return (
    <button
      type="button"
      className="vx-rate"
      aria-label={`Playback speed, ${speed}×`}
      onClick={() => {
        const audio = player.current;
        if (!audio) return;
        audio.playbackRate = changeSpeed();
        setSpeed(audio.playbackRate);
        window.vivFeedback?.('selection');
      }}
    >
      <span>{speed}×</span>
    </button>
  );
}

// The browser owns seeking, playback and keyboard controls. Updating the playhead never renders a chat row.
export function NotePlayer({
  src,
  poster,
  checking = false,
  blob,
  label,
  resumeAt = 0,
  start = false,
  playButton,
  onInvalid,
}: {
  src: string;
  poster?: string;
  checking?: boolean;
  blob?: Blob;
  label: string;
  resumeAt?: number;
  start?: boolean;
  playButton?: React.Ref<HTMLButtonElement>;
  onInvalid?: () => void;
}) {
  const hold = useContext(NoteHold);
  const media = useRef<HTMLMediaElement | null>(null);
  const seek = useRef<HTMLInputElement>(null);
  const stamp = useRef<HTMLSpanElement>(null);
  const arc = useRef<SVGPathElement>(null);
  const paint: Paint = useRef(null);
  const displayed = useRef('0');
  const touchPlay = useRef(false);
  const nativeTouch = useRef(false);
  const requested = useRef(start);
  const [playing, setPlaying] = useState(false);
  const [large, setLarge] = useState(false);
  const live = useContext(LiveAudio);
  const pressed = useRef(false);
  const [begun, setBegun] = useState(resumeAt > 0.1); // (at rest a tap anywhere on a film starts it)
  const [failed, setFailed] = useState(false);
  const video = !blob;
  const recorded = video && !onInvalid;
  useLayoutEffect(() => {
    const el = media.current;
    const box = el?.parentElement;
    if (!video || !el || !box) return;
    sizeFilm(box, large);
    if (!large) return;
    // Pause keeps the frame, rim and controls under the finger. Only one film owns the space.
    const note = box.closest('.vx-note') ?? box; // (with its own menu button beside the circle)
    const other = (e: Event) => {
      if (e.type === 'vivCallActive') {
        if (window.vivCallActive) setLarge(false);
        return;
      }
      if (!(e.target instanceof Element) || note.contains(e.target)) return;
      if (e.type === 'play' ? e.target.closest('.vx-note') : el.paused) setLarge(false);
    };
    const focus = new AbortController();
    const options = { capture: true, signal: focus.signal };
    window.addEventListener('play', other, options);
    window.addEventListener('click', other, options);
    window.addEventListener('vivCallActive', other, options);
    return () => focus.abort();
  }, [video, large]);
  // A call, speech or a recording needs the space, also while the film already rests.
  useEffect(() => {
    if (live) setLarge(false);
  }, [live]);
  const show = useCallback(
    (at: number, duration: number, moving = false) => {
      const bar = seek.current;
      const time = stamp.current;
      if (!bar || !time) return;
      progress(time, duration, at, arc.current);
      if (!video && !document.hidden)
        paint.current?.(at, duration, moving ? performance.now() / 1000 : undefined);
      displayed.current = String(at);
      bar.value = displayed.current;
      const spoken = clock(Math.floor(at)) + ' of ' + clock(seconds(duration));
      if (bar.getAttribute('aria-valuetext') !== spoken) bar.setAttribute('aria-valuetext', spoken);
    },
    [video]
  );
  // A paused player may not emit seeked until the next frame is decoded.
  const jump = (el: HTMLMediaElement, at: number) => {
    const bar = seek.current;
    if (media.current !== el || !bar || bar.disabled) return;
    el.currentTime = at;
    show(at, Number(bar.max));
  };
  useLayoutEffect(() => {
    const el = media.current,
      bar = seek.current,
      time = stamp.current;
    if (!el || !bar || !time) return;
    if (requested.current) {
      requested.current = false;
      if (!document.hidden && !window.vivCallActive) void el.play().catch(() => {});
    }
    let frame = 0,
      length = 0,
      ready = !video;
    let probe: HTMLMediaElement | undefined;
    const dispose = () => {
      if (!probe) return;
      probe.ondurationchange = probe.onloadedmetadata = null;
      probe.removeAttribute('src');
      probe.load();
      probe = undefined;
    };
    // Streaming WebM may omit duration. Read the end of this local blob once without
    // seeking the visible player, starting playback or changing its media graph.
    function measure() {
      if (!el || el.duration !== Infinity || probe || length) return;
      const tail = document.createElement(video ? 'video' : 'audio');
      probe = tail;
      tail.muted = true;
      tail.preload = 'metadata';
      tail.onloadedmetadata = () => {
        if (tail.duration === Infinity) tail.currentTime = 3600;
      };
      tail.ondurationchange = () => {
        if (!Number.isFinite(tail.duration) || !tail.duration) return;
        length = tail.duration;
        dispose();
        update();
      };
      tail.src = src;
    }
    const update = () => {
      // WebKit can reach the end a few frames before Pause. Keep the last frame until both agree.
      if (el.ended && !el.paused) return;
      const duration = Number.isFinite(el.duration) ? el.duration : length;
      // WebKit can replace an early seek with the initial thumbnail seek.
      if (!ready && el.readyState >= el.HAVE_CURRENT_DATA && !el.seeking) ready = true;
      if (checking || !duration || !ready || (recorded && !validVideoTime(duration))) {
        bar.disabled = true;
        return;
      }
      bar.disabled = false;
      if (Number(bar.max) !== duration) bar.max = String(duration);
      const moving = !el.paused && !el.seeking && el.readyState >= el.HAVE_FUTURE_DATA;
      show(el.ended && document.activeElement !== bar ? 0 : el.currentTime, duration, moving);
    };
    const tick = () => {
      update();
      if (!el.paused) frame = requestAnimationFrame(tick);
    };
    const start = () => {
      cancelAnimationFrame(frame);
      tick();
    };
    start();
    measure();
    const onBlur = () => {
      if (el.ended && !bar.disabled) update();
    };
    bar.addEventListener('blur', onBlur);
    el.addEventListener('play', start);
    el.addEventListener('loadedmetadata', measure);
    const events = ['durationchange', 'loadeddata', 'seeked', 'timeupdate', 'ended'];
    events.forEach((k) => el.addEventListener(k, update));
    return () => {
      cancelAnimationFrame(frame);
      dispose();
      bar.removeEventListener('blur', onBlur);
      el.removeEventListener('play', start);
      el.removeEventListener('loadedmetadata', measure);
      events.forEach((k) => el.removeEventListener(k, update));
    };
  }, [video, src, failed, recorded, checking, show]);
  const events = {
    ref: (el: HTMLMediaElement | null) => {
      media.current = el;
    },
    'aria-label': label,
    onPlay: () => {
      const el = media.current;
      if (!el || el.paused) return;
      const rate = playbackSpeed();
      if (el.playbackRate !== rate) el.playbackRate = rate;
      setPlaying(true);
      if (video) setLarge(true);
      setBegun(true);
    },
    onPause: () => {
      setPlaying(false);
      // Only a press on Pause keeps it large, never another sound or the system.
      if (!pressed.current) setLarge(false);
      pressed.current = false;
    },
    onEnded: () => {
      setBegun(false);
      setLarge(false);
    },
    onError: onInvalid ?? (() => setFailed(true)),
  };
  const toggle = () => {
    const el = media.current;
    if (!el) return;
    if (!el.paused) {
      pressed.current = true;
      return el.pause();
    }
    // Only a tap that opens a film. Automatic continuation and failed plays stay quiet.
    void el.play().then(
      () => {
        if (!video || large || media.current !== el || el.paused) return;
        if (!document.hidden && !window.vivCallActive) window.vivFeedback?.('snap');
      },
      (err) => {
        if (err.name !== 'AbortError') events.onError();
      }
    );
  };
  const scrub = (e: React.PointerEvent<SVGCircleElement>) => {
    const el = media.current;
    const bar = seek.current;
    if (!el || !bar || bar.disabled || !e.isPrimary) return;
    if (e.type === 'pointerdown') {
      if (e.button !== 0) return;
      e.stopPropagation();
      e.currentTarget.setPointerCapture(e.pointerId);
    } else if (!e.currentTarget.hasPointerCapture(e.pointerId)) return;
    const rect = el.getBoundingClientRect();
    jump(
      el,
      ringTime(
        e.clientX - rect.x - rect.width / 2,
        e.clientY - rect.y - rect.height / 2,
        Number(bar.max)
      )
    );
  };
  if (failed)
    return (
      <span role="status">
        This device can’t play the {video ? 'video' : 'audio'}. Try{' '}
        {nativePair() ? 'Save to Files' : 'Download'}.
      </span>
    );
  return (
    <div
      className={video ? 'vx-movie' : 'vx-voice'}
      data-playing={playing || undefined}
      data-rendered={(video && !!onInvalid) || undefined}
    >
      {video ? (
        <video
          {...events}
          playsInline
          preload="auto"
          poster={poster}
          src={src + '#t=' + (resumeAt || 0.01)}
        />
      ) : (
        <>
          {/* Prepare short replies as they near the viewport, before the first tap. */}
          <audio
            {...events}
            src={resumeAt ? src + '#t=' + resumeAt : src}
            preload={blob.size <= shortNote ? 'auto' : 'metadata'}
          />
          <Signal blob={blob} paint={paint} range={seek} />
        </>
      )}
      <button
        type="button"
        ref={playButton}
        className="vx-play"
        aria-label={(playing ? 'Pause ' : 'Play ') + label.toLowerCase()}
        onPointerDown={(e) => {
          if (e.isPrimary) touchPlay.current = !!hold && e.pointerType === 'touch';
        }}
        onPointerUp={(e) => {
          // WebKit can delay the first click when the web view regains focus.
          if (e.isPrimary && touchPlay.current && hold?.current) hold.current.tap = toggle;
        }}
        onClick={(e) => {
          // A seek or menu press can precede the touch's delayed click. Keep keyboard activation.
          if (!touchPlay.current || e.detail === 0) toggle();
        }}
      >
        {video ? (
          playing ? (
            <Pause />
          ) : (
            <Play />
          )
        ) : (
          <>
            <svg className="vx-play-ring" aria-hidden viewBox="0 0 100 100">
              <circle className="vx-ring-track" cx="50" cy="50" r="48" />
              <path className="vx-ring-progress" ref={arc} />
            </svg>
            <svg aria-hidden viewBox="0 0 24 24">
              <path
                d={
                  playing
                    ? 'M5 5a1.8 1.8 0 0 1 1.8-1.8H8A1.8 1.8 0 0 1 9.8 5v14A1.8 1.8 0 0 1 8 20.8H6.8A1.8 1.8 0 0 1 5 19zm9.2 0A1.8 1.8 0 0 1 16 3.2h1.2A1.8 1.8 0 0 1 19 5v14a1.8 1.8 0 0 1-1.8 1.8H16a1.8 1.8 0 0 1-1.8-1.8z'
                    : 'M6 5.3Q6 2.45 8.45 3.9L20 10.6Q22.1 12 20 13.4L8.45 20.1Q6 21.55 6 18.7Z'
                }
              />
            </svg>
          </>
        )}
      </button>
      <div className="vx-seek">
        {video && begun && (
          <svg aria-hidden viewBox="0 0 100 100">
            <circle
              cx="50"
              cy="50"
              r="48"
              fill="none"
              stroke="transparent"
              strokeWidth="36"
              vectorEffect="non-scaling-stroke"
              onPointerDown={scrub}
              onPointerMove={scrub}
            />
          </svg>
        )}
        <input
          ref={seek}
          type="range"
          min={0}
          max={1}
          defaultValue={0}
          step={0.05}
          aria-label="Playback position"
          onPointerUp={(e) => {
            // Some touch keyboards wait until the compatibility mouse press to
            // change a range. Defer that tap to the same hold/cancel gate instead.
            const pending = hold?.current;
            const bar = e.currentTarget;
            const el = media.current;
            if (
              !pending ||
              nativeTouch.current ||
              !el ||
              bar.disabled ||
              !e.isPrimary ||
              e.pointerType !== 'touch' ||
              !(document.activeElement instanceof HTMLTextAreaElement)
            )
              return;
            // A second tap on the native thumb fires no input. Keep its position.
            if (pending.seek) {
              nativeTouch.current = true;
              return;
            }
            const { left, width } = bar.getBoundingClientRect();
            if (!width) return;
            const at = Math.max(0, Math.min(1, (e.clientX - left) / width)) * Number(bar.max);
            pending.seek = () => jump(el, at);
          }}
          onInput={(e) => {
            const el = media.current;
            const bar = e.currentTarget;
            if (!el || bar.disabled) return;
            const at = bar.valueAsNumber;
            if (!hold?.current) return jump(el, at);
            bar.value = displayed.current;
            hold.current.seek = () => jump(el, at);
          }}
        />
      </div>
      {(playing || large) && <Speed player={media} />}
      <span ref={stamp} className="vx-stamp" />
    </div>
  );
}
