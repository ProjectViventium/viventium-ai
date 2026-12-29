'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { RoomEvent, type Track, createAudioAnalyser } from 'livekit-client';
import {
  useIsSpeaking,
  useLocalParticipant,
  useRemoteParticipants,
  useSessionContext,
  type useVoiceAssistant,
} from '@livekit/components-react';
import { save } from '@/app/settings/lib/api';
import { chosenSince, keepHere } from '@/app/settings/lib/last';
import { applyPalette } from '@/app/settings/lib/palette';
import { usePhonePresence } from '@/hooks/use-phone-presence';
import { useSoulWork } from '@/hooks/use-soul-work';
import { useSpeakerOff } from '@/hooks/use-speaker';
import { FACE, callLevel, shown } from '@/lib/call-level';
import { LOOK_AGAIN } from '@/lib/live';
import { legIn, nativePair } from '@/lib/native-call';
import { cn } from '@/lib/shadcn/utils';
import { followSoul, soulBodyPreference, useSoulBody } from '@/lib/soul-choice';
import {
  FEELINGS_CHANGED,
  SOUL_SAVED,
  type SoulCue,
  liveBands,
  performanceState,
  reaction,
  type soulView,
} from '@/lib/soul-signals';
import { macWindow } from '@/lib/start-call';
import { useConversationDraft } from './conversation-draft';
import { useOrbitReport } from './conversation-orbit';

type Choice = ReturnType<typeof soulView>;
type Handle = Awaited<ReturnType<typeof import('@/lib/soul/presence').mount>>;
const NONE: Choice = { shown: 'dots', bands: {} };

export function usePresence(): Choice {
  const [choice, setChoice] = useState<Choice>(NONE);
  const here = usePathname() === '/';
  useEffect(() => {
    // A paired phone draws its copy at once and asks for the Mac's choice when it opens, comes back or is told that it
    // moved, and each minute like the Mac's own page below. Its feelings come from the room alone.
    if (nativePair()) {
      const levels = (event: Event) =>
        setChoice((old) => ({ ...old, bands: (event as CustomEvent<Choice['bands']>).detail }));
      const read = () => setChoice((old) => ({ ...old, shown: soulBodyPreference.shown() }));
      let again: number | undefined;
      let turn = 0;
      const look = async () => {
        const mine = ++turn;
        window.clearTimeout(again);
        if (document.hidden) return;
        const asked = Date.now();
        const older = () => soulBodyPreference.picking() || chosenSince(asked);
        try {
          const reply = await fetch('/api/token/settings?presence=1', { cache: 'no-store' });
          if (reply.status === 403) keepHere(null); // (removed on the Mac: its last settings go from this phone too)
          const told = reply.ok ? await reply.json() : {};
          // (a choice just made in this phone's Settings is still on its way to the Mac: asked again when it is there)
          if (mine === turn && !older()) {
            if (told.palette) applyPalette(told.palette);
            followSoul(told, true);
          }
        } catch {
          // Away from the Mac, its last choice stays.
        }
        if (mine === turn) again = window.setTimeout(look, older() ? 3000 : 60000);
      };
      read();
      const leave = soulBodyPreference.subscribe(read);
      if (here) {
        void look();
        window.addEventListener(FEELINGS_CHANGED, levels);
        window.addEventListener(LOOK_AGAIN, look);
        document.addEventListener('visibilitychange', look);
      }
      return () => {
        turn++;
        leave();
        window.clearTimeout(again);
        window.removeEventListener(FEELINGS_CHANGED, levels);
        window.removeEventListener(LOOK_AGAIN, look);
        document.removeEventListener('visibilitychange', look);
      };
    }
    let pending: AbortController | undefined;
    let timer: number | undefined;
    let latest: Choice['bands'] | undefined;
    function later(wait = 60000) {
      window.clearTimeout(timer);
      if (here && !document.hidden) timer = window.setTimeout(look, wait);
    }
    async function look() {
      window.clearTimeout(timer);
      pending?.abort();
      if (document.hidden) return;
      const request = (pending = new AbortController());
      const before = latest;
      const asked = Date.now();
      const older = () => soulBodyPreference.picking() || chosenSince(asked);
      try {
        const reply = await fetch('/api/settings?presence=1', {
          cache: 'no-store',
          signal: request.signal,
        });
        if (!reply.ok) throw Error();
        const value: Choice = await reply.json();
        if (request.signal.aborted) return;
        if (value.palette && !chosenSince(asked)) applyPalette(value.palette);
        // Keep a newer room observation, but always honor a switch to dots.
        if (value.shown === 'soulface' && latest && latest !== before) value.bands = latest;
        else if (Number(reply.headers.get('X-Settings-Age')) > 120000) value.bands = {};
        // (the Mac keeps the face its own window had before it kept one; a phone only follows)
        // (a choice made in Settings may still be on its way: on or off, and the face, stay as chosen until it is there)
        const own = older() ? undefined : followSoul(value);
        if (own) void save(own);
        setChoice(chosenSince(asked) ? { ...value, shown: soulBodyPreference.shown() } : value);
      } catch {
        if (!request.signal.aborted && latest === before)
          setChoice((old) => ({ ...old, bands: {} }));
      } finally {
        if (!request.signal.aborted) later(older() ? 3000 : undefined);
      }
    }
    function levels(event: Event) {
      const bands = (event as CustomEvent<Choice['bands']>).detail;
      latest = bands;
      setChoice((old) => (old.shown === 'soulface' ? { ...old, bands } : old));
      later();
    }
    function saved(event: Event) {
      pending?.abort();
      const next = (event as CustomEvent<Choice>).detail;
      // Switching off disposes Chat immediately. Switching on under Settings must
      // not build an invisible second scene. Returning to Chat reads the saved choice.
      if (here || next.shown === 'dots') setChoice(next);
      later();
    }
    window.addEventListener(SOUL_SAVED, saved);
    // Drawn at once from this window's own copy too: the Mac's answer can take a second. What was told since stays.
    if (here)
      setChoice((old) => (old === NONE ? { ...old, shown: soulBodyPreference.shown() } : old));
    if (here) look();
    if (here) document.addEventListener('visibilitychange', look);
    if (here) window.addEventListener(LOOK_AGAIN, look);
    if (here) window.addEventListener(FEELINGS_CHANGED, levels);
    return () => {
      pending?.abort();
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', look);
      window.removeEventListener(SOUL_SAVED, saved);
      window.removeEventListener(LOOK_AGAIN, look);
      window.removeEventListener(FEELINGS_CHANGED, levels);
    };
  }, [here]);
  return choice;
}

const graphMeter = (track: Track) =>
  createAudioAnalyser(track as Parameters<typeof createAudioAnalyser>[0], {
    fftSize: 256,
    smoothingTimeConstant: 0.5,
    minDecibels: -70,
    maxDecibels: -16,
    cloneTrack: false,
  });

/** The same from the call's own count, eased between two counts as the analyser eased between two looks. */
function countedMeter(track: Track) {
  const level = callLevel(track);
  let eased = 0;
  return {
    calculateVolume: () => (eased += (shown(level.db(), FACE) - eased) * 0.5),
    cleanup: async () => level.close(),
  };
}

// Sample only existing call tracks, on the draw clock. No capture request, clones or per-frame React updates.
function useLevel(track: Track | undefined, enabled: boolean) {
  const read = useRef<() => number>(() => 0);
  useEffect(() => {
    if (!enabled || !track || track.kind !== 'audio') return;
    try {
      const meter = macWindow() ? countedMeter(track) : graphMeter(track); // (lib/sound-graph.ts)
      let tail = 0;
      read.current = () => {
        if (
          track.isMuted ||
          !track.mediaStreamTrack.enabled ||
          track.mediaStreamTrack.readyState !== 'live'
        )
          return 0;
        const value = Math.min(1, meter.calculateVolume() * 2.7);
        const now = performance.now();
        if (value > 0.075) tail = now + 130;
        return value > 0.054 ? value : now < tail ? 0.055 : 0;
      };
      return () => {
        read.current = () => 0;
        void meter.cleanup().catch(() => undefined);
      };
    } catch {
      // A denied audio graph must never interrupt the call or make the body pretend to speak.
    }
  }, [track, enabled]);
  return read;
}

type Props = {
  voice: Pick<ReturnType<typeof useVoiceAssistant>, 'state' | 'audioTrack'>;
  joined: boolean;
  talking: boolean;
  mode: string;
  bands: Choice['bands'];
  themeMode?: 'dark' | 'light';
  onFailed: (stood: number) => void;
  className?: string;
};

export function Soulface({
  voice: { state: agent, audioTrack },
  joined,
  talking,
  mode,
  bands,
  themeMode = 'dark',
  onFailed,
  className,
}: Props) {
  const box = useRef<HTMLDivElement>(null);
  const handle = useRef<Handle | null>(null);
  const { localParticipant, microphoneTrack } = useLocalParticipant();
  const { room } = useSessionContext();
  const others = useRemoteParticipants({ room });
  const muted = useSpeakerOff();
  const onPhone = legIn(localParticipant.identity, others);
  const [playable, setPlayable] = useState(room.canPlaybackAudio);
  useEffect(() => {
    const read = () => setPlayable(room.canPlaybackAudio);
    read();
    room.on(RoomEvent.AudioPlaybackStatusChanged, read);
    return () => {
      room.off(RoomEvent.AudioPlaybackStatusChanged, read);
    };
  }, [room]);
  const here = usePathname() === '/';
  const [visible, setVisible] = useState(false);
  const connectedOnce = useRef(joined);
  useEffect(() => {
    if (joined) connectedOnce.current = true;
  }, [joined]);
  const active = here && visible && joined && agent !== 'failed' && agent !== 'disconnected';
  const speaker = !muted && !onPhone && playable;
  const input = useLevel(microphoneTrack?.track, active && talking && !onPhone);
  const output = useLevel(
    audioTrack?.publication?.track,
    active && speaker && (!talking || mode !== 'listen')
  );
  const speaking = useIsSpeaking(localParticipant);
  const [cue, setCue] = useState<SoulCue>();
  const receive = useCallback((name: string) => {
    const felt = reaction(name);
    if (felt) return handle.current?.feel(...felt);
    if (
      name === 'finished' ||
      name === 'success' ||
      name === 'failure' ||
      name === 'partial' ||
      name === 'cancelled' ||
      name === 'work_changed'
    ) {
      if (name === 'finished') handle.current?.react('acknowledge');
      else if (name !== 'cancelled' && name !== 'work_changed') handle.current?.react(name);
    } else if (
      name === 'observing' ||
      name === 'remembering' ||
      name === 'reflecting' ||
      name === 'searching'
    )
      setCue(name);
    else {
      const bands = liveBands(name);
      if (bands) window.dispatchEvent(new CustomEvent(FEELINGS_CHANGED, { detail: bands }));
    }
  }, []);
  const workload = useSoulWork(active, receive);
  useEffect(() => {
    if (!active) return setCue(undefined);
    if (!cue) return;
    const timer = window.setTimeout(() => setCue(undefined), 1100);
    return () => window.clearTimeout(timer);
  }, [active, cue]);
  const { isLeaving, files, accepted, notice } = useConversationDraft();
  const [body, , art] = useSoulBody();
  const report = useOrbitReport();
  const [activity, setActivity] = useState('present');
  const latest = useRef({ body, art, bands, themeMode, onFailed, sample: sampleNow });
  const previous = useRef({ accepted, notice });
  const shown = useRef('present');
  const wake = useCallback(() => handle.current?.invalidate(), []);
  const meter = usePhonePresence(wake);
  function sampleNow() {
    const call = meter.current;
    const state = performanceState(
      {
        joined: call?.live ?? joined,
        lost: call ? !call.live : !joined && connectedOnce.current,
        cue: active ? cue : undefined,
        agent,
        talking: call ? call.live : talking,
        mode: call?.mode ?? mode,
        speaker: call ? call.output > 0 : speaker,
        sending: joined && isLeaving, // (what waits for her to come is not on its way)
        attaching: files.length > 0,
        workload,
      },
      call?.input ?? input.current(),
      call?.output ?? output.current()
    );
    if (shown.current !== state.activity) {
      shown.current = state.activity;
      setActivity(state.activity);
    }
    return state;
  }
  latest.current = { body, art, bands, themeMode, onFailed, sample: sampleNow };
  useEffect(() => {
    report(visible ? { activity, workload } : null);
  }, [report, activity, visible, workload]);
  useEffect(() => () => report(null), [report]);
  useEffect(() => {
    let gone = false;
    let since = 0;
    const lifetime = new AbortController();
    // How long it stood, in ms; 0: it was never drawn here.
    const failed = () => {
      if (!gone) latest.current.onFailed(since && Date.now() - since);
    };
    import('@/lib/soul/presence')
      .then(async ({ mount }) => {
        if (gone || !box.current) return;
        const made = await mount(box.current, {
          signal: lifetime.signal,
          theme: latest.current.themeMode,
          body: latest.current.body,
          art: latest.current.art,
          motion: 'alien',
          sample: () => (gone ? undefined : latest.current.sample()),
          onFailed: failed,
          onVisible: (v: boolean) => {
            if (!gone) setVisible(v);
          },
        });
        if (gone || !made.ok) {
          made.destroy();
          return;
        }
        handle.current = made;
        since = Date.now();
        made.setTheme(latest.current.themeMode);
        void made.setBody(latest.current.body, latest.current.art);
        made.update({ bands: latest.current.bands });
      })
      .catch(failed);
    return () => {
      gone = true;
      lifetime.abort();
      handle.current = null;
    };
  }, []);
  useEffect(() => {
    // Chat stays mounted under Settings. Build only the final choice when it returns.
    if (here && visible) void handle.current?.setBody(body, art);
    else handle.current?.retireArtUnless(art);
  }, [body, art, here, visible]);
  useEffect(() => {
    handle.current?.setTheme(themeMode);
  }, [themeMode]);
  useEffect(() => {
    handle.current?.update({ bands });
  }, [bands]);
  useEffect(() => {
    handle.current?.invalidate();
  }, [
    active,
    cue,
    agent,
    speaking,
    mode,
    talking,
    speaker,
    isLeaving,
    workload,
    microphoneTrack?.track,
    audioTrack?.publication?.track,
  ]);
  useEffect(() => {
    const old = previous.current;
    if (notice && notice !== old.notice) handle.current?.react('failure');
    else if (accepted > old.accepted) handle.current?.react('acknowledge');
    previous.current = { accepted, notice };
  }, [accepted, notice]);
  return (
    <div
      ref={box}
      role="img"
      aria-label={'Viventium AI · ' + body + ' · ' + (activity === 'present' ? 'here' : activity)}
      className={cn('pointer-events-none', className)}
    />
  );
}
