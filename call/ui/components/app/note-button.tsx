'use client';

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowUp, LockKeyhole, Mic, SwitchCamera, Trash2, Video } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { helloOver } from '@/lib/first-hello';
import { nativeCall } from '@/lib/native-call';
import { type NoteCamera, noteCamera } from '@/lib/note-camera';
import {
  HOLD_MS,
  type NoteReview,
  coverVideo,
  noteLevel,
  noteSeconds,
  recordNote,
} from '@/lib/note-recorder';
import { voiceWave } from '@/lib/note-wave';
import type { NoteKind } from '@/lib/outbox';
import { closeGraph, openGraph, whenQuiet } from '@/lib/sound-graph';
import { macWindow } from '@/lib/start-call';
import { MAX_FILE_BYTES } from './attached-files';
import { useConversationDraft } from './conversation-draft';
import { useStill } from './light-canvas';

const CHOICE = 'viv.note-kind';
// (what closes with Escape by itself, as call-chrome.tsx asks for it, and the browser's own dialog)
const OPEN =
  'dialog[open],[role="dialog"],[role="menu"],[role="listbox"],[data-state="open"][role="combobox"]';
type Press = {
  id: number;
  x: number;
  y: number;
  timer: number;
  early?: (hold: boolean) => void;
};

// Reuse the input meter for the browser's Opus encoder. Never connect to a speaker.
function forOpus(stream: MediaStream, still: boolean) {
  if (still || !window.AudioContext || !('sinkId' in AudioContext.prototype)) return;
  let context: AudioContext | undefined;
  let output: MediaStreamAudioDestinationNode | undefined;
  const close = () => {
    output?.stream.getAudioTracks().forEach((track) => track.stop());
    void context?.close().catch(() => {});
  };
  try {
    const options = { sampleRate: 48000, sinkId: { type: 'none' } as const };
    context = new AudioContext(options);
    const sink = 'sinkId' in context && context.sinkId;
    if (
      !sink ||
      typeof sink !== 'object' ||
      !('type' in sink) ||
      sink.type !== 'none' ||
      context.state !== 'running'
    ) {
      close();
      return;
    }
    const meter = context.createAnalyser();
    output = context.createMediaStreamDestination();
    output.channelCount = 1;
    context.createMediaStreamSource(stream).connect(meter).connect(output);
    const input = new MediaStream([...output.stream.getAudioTracks(), ...stream.getVideoTracks()]);
    return { input, meter, close };
  } catch {
    close();
  }
}

function CameraSwitch({ camera }: { camera: NoteCamera }) {
  const [available, setAvailable] = useState(false);
  useEffect(() => {
    let current = true;
    void camera.alternate.then((ok) => current && setAvailable(ok));
    return () => {
      current = false;
    };
  }, [camera]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  if (!available) return null;
  const front = camera.facing === 'user';
  const flip = async () => {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    const switched = await camera.flip();
    if (switched) window.vivFeedback?.('snap');
    setFailed(!switched);
    setBusy(false);
  };
  return (
    <button
      type="button"
      className="vx-camera-switch"
      aria-label={front ? 'Switch to back camera' : 'Switch to front camera'}
      aria-busy={busy}
      aria-disabled={busy}
      data-back={!front}
      onPointerUp={(e) => {
        // A second finger while the first holds Record gets no synthetic click.
        if (!e.isPrimary && e.pointerType === 'touch') void flip();
      }}
      onClick={flip}
    >
      <SwitchCamera aria-hidden size={22} />
      {failed && <span role="status">Can’t switch cameras</span>}
    </button>
  );
}

function Clock({
  stream,
  camera,
  still,
  source,
}: {
  stream: MediaStream;
  camera?: NoteCamera;
  still: boolean;
  source?: AnalyserNode;
}) {
  const preview = useRef<HTMLVideoElement>(null);
  const meter = useRef<HTMLSpanElement>(null);
  const trace = useRef<HTMLCanvasElement>(null);
  const reduced = useStill();
  const [seconds, setSeconds] = useState(0);
  const [quiet, setQuiet] = useState(0);
  const video = stream.getVideoTracks().length > 0;
  const remaining = noteSeconds[video ? 'video' : 'voice'] - seconds;
  useLayoutEffect(() => {
    if (preview.current) preview.current.srcObject = stream;
  }, [stream]);
  useLayoutEffect(() => {
    // A reply can still be draining after a silent turn. Rest the meter, not the recording.
    if (still) return;
    if (reduced) return;
    let context: AudioContext | undefined;
    let frame: number | undefined;
    try {
      let analyser = source;
      if (!analyser) {
        context = openGraph();
        if (!context) return whenQuiet(() => setQuiet((n) => n + 1)); // (her last word still sounds)
        analyser = context.createAnalyser();
        context.createMediaStreamSource(stream).connect(analyser);
      }
      const spectrum = new Float32Array(32);
      const read = noteLevel(analyser, spectrum);
      const dot = meter.current!;
      const samples = new Float32Array(spectrum.length);
      const wave = trace.current && voiceWave(trace.current, samples, spectrum);
      let last = 0,
        light = 0;
      const tick = (now: number) => {
        frame = requestAnimationFrame(tick);
        if (now - last < 1000 / 32) return;
        const level = read();
        light += Math.min(0.1, (now - last) / 1000) * Math.sqrt(level) * 1.5;
        last = now;
        dot.style.setProperty('--level', String(level));
        samples.copyWithin(0, 1);
        samples[samples.length - 1] = level;
        wave?.(light);
      };
      frame = requestAnimationFrame(tick);
    } catch {
      // A device can support recording without an audio graph.
    }
    return () => {
      if (frame !== undefined) cancelAnimationFrame(frame);
      closeGraph(context);
    };
  }, [stream, still, source, reduced, quiet]);
  useEffect(() => {
    const start = performance.now();
    const timer = window.setInterval(
      () => setSeconds(Math.floor((performance.now() - start) / 1000)),
      1000
    );
    return () => window.clearInterval(timer);
  }, []);
  return (
    <>
      {camera && <CameraSwitch camera={camera} />}
      {video && (
        <video
          data-back={
            !camera && stream.getVideoTracks()[0]?.getSettings?.().facingMode === 'environment'
          }
          autoPlay
          muted
          playsInline
          ref={preview}
          onPlaying={(e) => coverVideo(e.currentTarget)}
        />
      )}
      <span className="vx-rec-dot" ref={meter} />
      <span className="tabular-nums">
        {remaining <= 30
          ? Math.max(0, remaining) + 's left'
          : Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0')}
      </span>
      {!still && <canvas ref={trace} className="vx-trace" width={256} height={82} aria-hidden />}
    </>
  );
}

/** One stationary button owns a press until it ends, including while permissions and the last chunk are pending. */
export function NoteButton({
  blocked,
  still,
  disabled,
  setNotice,
}: {
  blocked: boolean;
  still: boolean;
  disabled: boolean;
  setNotice: (notice: string) => void;
}) {
  const { outbox, recording, setRecording, inputRef } = useConversationDraft();
  const [kind, setKind] = useState<NoteKind>('voice');
  const [stream, setStream] = useState<MediaStream>();
  const camera = useRef<NoteCamera | undefined>(undefined);
  const analyser = useRef<AnalyserNode | undefined>(undefined);
  const resting = useRef(still);
  useLayoutEffect(() => {
    resting.current = still;
  }, [still]);
  const [locked, setLocked] = useState(false);
  const action = useRef<HTMLButtonElement>(null);
  const returnToField = useRef(false);
  useLayoutEffect(() => {
    if (recording || !returnToField.current) return;
    returnToField.current = false;
    if (!document.hidden && document.activeElement === action.current)
      inputRef.current?.focus({ preventScroll: true });
  }, [recording, inputRef]);
  const [tip, setTip] = useState<'brief' | 'open' | false>(false);
  const press = useRef<Press | null>(null);
  const end = useRef<ReturnType<typeof recordNote> | null>(null);
  const voice = kind === 'voice';
  const releasePress = useCallback(() => {
    clearTimeout(press.current?.timer);
    press.current?.early?.(false);
    press.current = null;
    if (action.current) delete action.current.dataset.send;
  }, []);
  const interrupt = useCallback(() => {
    releasePress();
    end.current?.(false);
  }, [releasePress]);
  const pause = useCallback(() => {
    releasePress();
    end.current?.('pause');
  }, [releasePress]);
  useEffect(() => {
    try {
      if (localStorage.getItem(CHOICE) === 'video') setKind('video');
    } catch {
      /* private session */
    }
    return pause;
  }, [pause]);
  useLayoutEffect(() => {
    if (blocked || disabled) pause();
  }, [disabled, blocked, pause]);
  useEffect(() => {
    if (tip !== 'brief') return;
    const timer = window.setTimeout(() => setTip(false), 3000);
    return () => clearTimeout(timer);
  }, [tip]);
  useEffect(() => {
    // Escape can end capture or dismiss a tip, but only one that nobody else needs: Find, an open photo or a menu closes with
    // it, and a word being composed ends with it. Some mark the key only behind this listener, and a browser closes its own
    // <dialog> behind all of them: so what stands open counts now, and the mark is read once everybody had the key.
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.repeat || e.isComposing || document.querySelector(OPEN)) return;
      const take = end.current;
      window.setTimeout(() => {
        if (e.defaultPrevented || take !== end.current) return;
        if (action.current?.disabled || document.hidden || window.vivCallActive) return;
        releasePress();
        take?.('escape');
        setTip(false);
      });
    };
    const away = () => {
      if (window.vivCallActive || document.hidden) pause();
    };
    window.addEventListener('keydown', key);
    // A browser can stay fully visible behind another window. The two app shells
    // distinguish loss of foreground from their own system permission sheets.
    if (!nativeCall() && !macWindow()) window.addEventListener('blur', pause);
    window.addEventListener('pagehide', pause);
    window.addEventListener('viv:pause-note', pause);
    window.addEventListener('viv:cancel-note', interrupt);
    window.addEventListener('vivCallActive', away);
    document.addEventListener('visibilitychange', away);
    return () => {
      window.removeEventListener('keydown', key);
      window.removeEventListener('blur', pause);
      window.removeEventListener('pagehide', pause);
      window.removeEventListener('viv:pause-note', pause);
      window.removeEventListener('viv:cancel-note', interrupt);
      window.removeEventListener('vivCallActive', away);
      document.removeEventListener('visibilitychange', away);
    };
  }, [pause, interrupt, releasePress]);

  // Focus moves to Send as hands-free recording starts. A held Return is one press.
  function once(e: React.KeyboardEvent<HTMLButtonElement>) {
    if (e.repeat && e.key === 'Enter') e.preventDefault();
  }
  function begin(handsFree: boolean, keyboard = false) {
    setTip(false);
    if (disabled || document.hidden || end.current) return;
    if (
      blocked ||
      window.vivCallActive ||
      !navigator.mediaDevices?.getUserMedia ||
      !window.MediaRecorder
    ) {
      releasePress();
      setNotice(
        blocked || window.vivCallActive
          ? 'You can record notes between calls.'
          : 'Recording is unavailable here. Attach a recording instead.'
      );
      return;
    }
    helloOver();
    setNotice('');
    setLocked(handsFree);
    setRecording(true);
    if (keyboard) action.current?.focus({ preventScroll: true });
    if (press.current?.early) return press.current.early(true);
    capture(keyboard);
  }

  // A tap still switches modes. Only a hold can show, keep or send even a single frame.
  async function firstSound(finger: Press) {
    if (
      !voice ||
      blocked ||
      disabled ||
      !window.MediaRecorder ||
      !navigator.mediaDevices?.getUserMedia
    )
      return;
    try {
      const permission = await navigator.permissions?.query({
        name: 'microphone' as PermissionName,
      });
      if (permission?.state !== 'granted') return;
    } catch {
      return; // Unknown permission: only a hold may ask.
    }
    if (resting.current || document.querySelector('.vx-note [data-playing]')) return;
    if (press.current === finger && !end.current && !window.vivCallActive && !document.hidden)
      capture(false, finger);
  }

  function capture(keyboard: boolean, finger?: Press) {
    let held = !finger;
    let ready: (() => void) | undefined;
    const finish = (file?: File, why?: string, review?: NoteReview) => {
      if (!held) {
        if (finger) finger.early = undefined;
        return;
      }
      releasePress();
      analyser.current = undefined;
      camera.current = undefined;
      setStream(undefined);
      end.current = null;
      setRecording(false);
      // The field stays disabled until React commits the end of recording.
      returnToField.current = keyboard;
      setLocked(false);
      if (why || review === 'limit') setNotice(why ?? 'That was the longest a note can be.');
      // (one that was interrupted waits in the conversation, kept as any other, for Retry or Discard)
      if (file) outbox.add('', [file], undefined, false, kind, !!review);
    };
    const stop = recordNote(
      kind,
      MAX_FILE_BYTES,
      (stream, meter, lens) => {
        ready = () => {
          analyser.current = meter;
          camera.current = lens;
          setStream(stream);
        };
        if (held) ready();
      },
      finish,
      !!nativeCall() || macWindow(),
      (stream) => forOpus(stream, resting.current),
      macWindow() || (nativeCall() && !window.vivNoteCamera) ? undefined : noteCamera
    );
    if (!finger) end.current = stop;
    else
      finger.early = (hold) => {
        finger.early = undefined;
        if (!hold) return stop(false);
        held = true;
        end.current = stop;
        ready?.();
      };
  }

  const next = voice ? 'video' : 'voice';
  // A fast flick can cross the threshold between the last move and lift.
  function slide(e: React.PointerEvent<HTMLButtonElement>) {
    const p = press.current;
    if (p?.id !== e.pointerId) return;
    if (e.clientX < p.x - 68) {
      if (end.current) window.vivFeedback?.('snap');
      return interrupt();
    }
    if (e.clientY < p.y - 58) {
      releasePress();
      // Only lock a hold. A scroll across the button must never open an input.
      if (end.current) {
        setLocked(true);
        window.vivFeedback?.('snap');
      }
    } else if (e.type === 'pointerup') {
      releasePress();
      if (end.current) return end.current('release', e.timeStamp);
      if (Math.hypot(e.clientX - p.x, e.clientY - p.y) <= 18) swap(false);
    }
  }
  function lostPress({ pointerId }: { pointerId: number }) {
    // A system gesture can take the pointer before the page knows it is hidden.
    if (press.current?.id === pointerId) pause();
  }
  function swap(keyboard: boolean) {
    setKind(next);
    window.vivFeedback?.('selection');
    setNotice('');
    setTip(keyboard ? 'open' : 'brief');
    try {
      localStorage.setItem(CHOICE, next);
    } catch {
      /* private session */
    }
  }
  const canSend = () =>
    locked && stream && !blocked && !disabled && !document.hidden && !window.vivCallActive;
  const label = locked ? 'Send note' : 'Hold to record ' + kind + '. Tap for ' + next + '.';
  return (
    <>
      {recording && (
        <div className="vx-recording">
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label="Cancel note"
            onClick={interrupt}
          >
            <Trash2 />
          </Button>
          {stream && !blocked ? (
            <Clock
              stream={stream}
              camera={camera.current}
              still={still}
              source={analyser.current}
            />
          ) : (
            <span role="status" className="sr-only">
              Starting {kind}…
            </span>
          )}
          {!locked && <span className="vx-slide">← Cancel · Lock ↑</span>}
          {locked && <LockKeyhole aria-label="Hands-free" size={16} />}
        </div>
      )}
      <Button
        ref={action}
        type="button"
        className="vx-record"
        onKeyDown={once}
        size="icon"
        variant={recording ? 'default' : 'ghost'}
        aria-label={label}
        title={label}
        disabled={disabled}
        onContextMenu={(e) => {
          e.preventDefault();
          if (!press.current && !recording) setTip('open');
        }}
        onPointerDown={(e) => {
          if (e.button !== 0 || !e.isPrimary || press.current || end.current) return;
          e.preventDefault();
          e.currentTarget.setPointerCapture(e.pointerId);
          press.current = {
            id: e.pointerId,
            x: e.clientX,
            y: e.clientY,
            timer: window.setTimeout(() => begin(false), HOLD_MS),
          };
          void firstSound(press.current);
        }}
        onPointerMove={slide}
        onPointerUp={slide}
        onPointerCancel={lostPress}
        onLostPointerCapture={lostPress}
        onClick={(e) => {
          // The click following a drag to lock must not send. Only a fresh press on the arrow can.
          if (canSend() && (e.detail === 0 || e.currentTarget.dataset.send === '1')) {
            end.current?.(true);
          } else if (e.detail === 0 && !recording) swap(true);
          delete e.currentTarget.dataset.send;
        }}
        onPointerDownCapture={(e) => {
          // A press begun during the call cannot send when the call ends under the finger.
          if (canSend()) e.currentTarget.dataset.send = '1';
          else delete e.currentTarget.dataset.send;
        }}
      >
        {locked ? <ArrowUp /> : voice ? <Mic /> : <Video />}
      </Button>
      {tip && !recording && (
        <button
          type="button"
          className="vx-hands-free"
          onKeyDown={once}
          onFocus={() => setTip('open')}
          onBlur={() => setTip(false)}
          onClick={(e) => begin(true, e.detail === 0)}
        >
          Record {kind} hands-free
        </button>
      )}
    </>
  );
}
