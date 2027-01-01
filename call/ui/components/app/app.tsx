'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AudioPresets,
  DefaultReconnectPolicy,
  DisconnectReason,
  ParticipantEvent,
  Room,
  RoomEvent,
  TokenSource,
  Track,
} from 'livekit-client';
import {
  usePersistentUserChoices,
  useRemoteParticipants,
  useSession,
} from '@livekit/components-react';
import { WarningIcon } from '@phosphor-icons/react/dist/ssr';
import { AgentSessionProvider } from '@/components/agents-ui/agent-session-provider';
import { ConversationDraft } from '@/components/app/conversation-draft';
import { Hearing, MindLine, useCallStatus } from '@/components/app/mind-line';
import { SoundOn } from '@/components/app/sound-on';
import { ViewController } from '@/components/app/view-controller';
import { Toaster } from '@/components/ui/sonner';
import { useSpeakerOff } from '@/hooks/use-speaker';
import { HER_START_MS, useAgentErrors } from '@/hooks/useAgentErrors';
import { useDebugMode } from '@/hooks/useDebug';
import { EARLY, ONE_CHANNEL, endsAsSheListens } from '@/lib/first-words';
import { JOINS, pageJoins } from '@/lib/joins';
import { keepPass, keptAlone, keptPass } from '@/lib/kept-pass';
import { MICROPHONE_FAILED } from '@/lib/live';
import { forgetWords } from '@/lib/mac-key.js';
import {
  choseMicrophone,
  holdMicrophoneWish,
  opensAnew,
  sayMicrophoneGone,
  wishedOn,
} from '@/lib/microphone-wish';
import { NATIVE_AUDIO, PairedReconnectPolicy, legIn, nativePair } from '@/lib/native-call';
import { useAway } from '@/lib/put-away';
import { noGraphOfItsOwn } from '@/lib/sound-graph';
import { SAY, claimResult, open, ready, saidNow } from '@/lib/start-call';
import './composer.css';
import './conversation.css';
// (the list of / and @ comes later, but its styles with the page: React holds back what is typed until a late style file is in)
import './word-menu.module.css';

// LiveKit 2.22.2 saves getConstraints() for the next capture. Some browsers omit a
// preference or device ID. Without an ID, LiveKit drops all options on restart.
// Fill gaps only in the SDK's saved request. Leave the actual input and its settings alone.
function keepMicrophonePreferences(room: Room) {
  const owner = room.localParticipant;
  const retain = () => {
    const microphone = owner.getTrackPublication(Track.Source.Microphone)?.audioTrack;
    const requested = room.options.audioCaptureDefaults;
    if (
      !microphone ||
      microphone.isUserProvided ||
      microphone.getProcessor() ||
      !requested?.echoCancellation
    ) {
      return;
    }
    const saved = microphone.constraints;
    if (!Object.isExtensible(saved) || saved.echoCancellation === false) return;
    if (!saved.deviceId && requested.deviceId) saved.deviceId = requested.deviceId;
    saved.echoCancellation ??= requested.echoCancellation;
  };

  owner.on(ParticipantEvent.LocalTrackPublished, retain);
  owner.on(ParticipantEvent.TrackMuted, retain);
  retain();
  return () => {
    owner.off(ParticipantEvent.LocalTrackPublished, retain);
    owner.off(ParticipantEvent.TrackMuted, retain);
  };
}

const IN_DEVELOPMENT = process.env.NODE_ENV !== 'production';

// How long the page waits before it asks again, while Viventium is still starting or after the room closed (a restart):
// the conversation comes back by itself, nobody has to press anything.
const AGAIN_MS = 3000;

// How long the conversation behind her closed window on this Mac waits for a return: as she waits for a phone (app/api/token KEPT).
const AWAY_MS = 30 * 60 * 1000;

// After this many failed starts in a row her side is not coming up by itself: the page stops asking (every ask holds a
// settings restart back, and a restart may be what fixes it) and says so, with one way to ask again.
const MOST_FAILURES = 3;

// A reload can reclaim its own place immediately. A second window must still wait for the first.
function returning(pass: string): Record<string, string> {
  const headers: Record<string, string> = pass ? { 'X-Viv-Pass': pass } : {};
  try {
    headers['X-Viv-Window'] = sessionStorage['viv.window'] ||= crypto.randomUUID();
  } catch {
    // Storage unavailable: keep the ordinary duplicate-window guard.
  }
  return headers;
}

function AppSetup(at: {
  onFailed: () => void;
  onHere: () => void;
  coming: () => Promise<boolean | undefined>;
}) {
  useDebugMode({ enabled: IN_DEVELOPMENT });
  useAgentErrors(at);

  return null;
}

interface AppProps {
  tokenServerId?: string;
  tokenEndpoint: string;
  agentName?: string;
  isVideoInputSupported: boolean;
  onTalkingChange?: (talking: boolean) => void;
}

export function App({
  tokenServerId,
  tokenEndpoint,
  agentName,
  isVideoInputSupported,
  onTalkingChange,
}: AppProps) {
  // Her room, to come back to: the pass this page was last given. While she waits there (app/api/token KEPT), a return is
  // the same room; a room she left or could not answer in is never asked for again.
  // The app's next page comes back to the same room too, where the one before ended without a goodbye (lib/kept-pass.ts).
  // A page that closes or reloads says goodbye, and leaves nothing to come back to.
  const pass = useRef('');
  const [visits] = useState(pageJoins);
  useEffect(() => keptAlone(() => pass.current), []);
  const waits = useRef<boolean | 'claimed'>(false); // (only the real join can meet the menu bar, never a prefetch)
  const tokenSource = useMemo(() => {
    if (tokenServerId)
      return visits.askedAnew(TokenSource.developmentTokenServer(tokenServerId), () => false);
    const endpoint = TokenSource.endpoint(tokenEndpoint, {
      get headers() {
        return {
          ...returning(pass.current),
          ...(waits.current && { [JOINS]: waits.current === true ? '1' : waits.current }),
        };
      },
      // The SDK fetches a token before connecting, and prefetches on
      // disconnect. Each request needs its own deadline, including prefetch.
      get signal() {
        if (!nativePair()) return visits.signal;
        const deadline = AbortSignal.timeout(6000);
        return AbortSignal.any?.([deadline, visits.signal]) ?? deadline;
      },
    });
    const source = TokenSource.custom(async (options) => {
      const signal = visits.signalFor(options);
      signal.throwIfAborted();
      pass.current ||= keptPass();
      const joining = waits.current;
      try {
        const said = await endpoint.fetch(options, true);
        signal.throwIfAborted();
        pass.current = said.participantToken;
        keepPass(pass.current);
        return said;
      } finally {
        if (joining && !signal.aborted) waits.current = false; // a late prefetch must not clear the join
      }
    });
    return visits.askedAnew(source, () => !!waits.current);
  }, [tokenServerId, tokenEndpoint, visits]);

  // The microphone the person picked last time. LiveKit keeps it in this page's storage when they pick one and leaves
  // reading it back to the page. Asked for exactly, as LiveKit's own list does: a preferred one may be passed over for
  // this Mac's default. Unplugged since: lib/microphone-wish.ts defaultInputInstead.
  const { userChoices } = usePersistentUserChoices({ preventSave: true });
  const input = userChoices.audioDeviceId;

  // The page is the conversation (the requirement: no "start call" step, no chat/call path separation). It joins at
  // once with the microphone off: typing works straight away, and the microphone button makes it a call in the same
  // room (her agent follows the microphone: call/agent.py set_voice). In order, leaving nothing open when a step fails
  // (lib/start-call.ts): she can answer (app/api/token PUT: it waits until Viventium can answer and holds a settings
  // restart back), then the room. While she is still starting, or after the room closed (a restart), the page says so
  // in one plain sentence and asks again by itself.
  // Her room, made once. When the microphone goes off (a call ends), its track is stopped, not only muted: a muted
  // track keeps the device open, so an iPhone still showed its microphone in use after End, until the page closed
  // (seen on an iPhone). The next call takes the microphone afresh (as the check before the room opens does).
  const ownRoom = useMemo(
    () =>
      new Room({
        disconnectOnPageLeave: false, // pageJoins handles confirmed navigation.
        audioCaptureDefaults: {
          // Prefer the room's WebRTC playback as the echo reference (Chromium 141 and later). The Mac app's WebKit reads
          // this as on, its default, and cancels against the Mac's own output.
          // @ts-expect-error The pinned SDK types only describe boolean echo cancellation.
          echoCancellation: { ideal: 'remote-only' },
          ...ONE_CHANNEL,
          ...(input && input !== 'default' && { deviceId: { exact: input } }),
        },
        // Keep quieter speech sounds over a fan on the local microphone.
        publishDefaults: {
          stopMicTrackOnMute: true,
          ...EARLY,
          ...(!nativePair() && { audioPreset: AudioPresets.musicHighQuality }),
        },
        ...(nativePair() && {
          reconnectPolicy: new PairedReconnectPolicy(new DefaultReconnectPolicy()),
        }),
      }),
    [input] // (read once, when the page opens: a pick made here goes to the room by itself)
  );
  useMemo(() => noGraphOfItsOwn(ownRoom), [ownRoom]); // (before it joins)
  useEffect(() => keepMicrophonePreferences(ownRoom), [ownRoom]);
  useEffect(() => {
    const owner = ownRoom.localParticipant;
    return endsAsSheListens(ownRoom, () => choseMicrophone(owner) && !wishedOn(owner));
  }, [ownRoom]);
  useEffect(
    () =>
      holdMicrophoneWish(ownRoom.localParticipant, [
        ParticipantEvent.TrackUnmuted,
        ParticipantEvent.LocalTrackPublished,
      ]),
    [ownRoom]
  ); // (an off tap wins: lib/microphone-wish.ts)
  useEffect(() => opensAnew(ownRoom.localParticipant), [ownRoom]);
  useEffect(
    () =>
      sayMicrophoneGone(ownRoom.localParticipant, () =>
        window.dispatchEvent(
          new CustomEvent(MICROPHONE_FAILED, { detail: new DOMException('', 'NotFoundError') })
        )
      ),
    [ownRoom]
  );
  const forget = useCallback(() => {
    pass.current = '';
    keepPass('');
  }, []);
  useEffect(() => {
    // (another page sits in this one's seat: this page gets a room of its own, or the two would push each other out in
    // turns. Before useSession: LiveKit asks for the next pass the moment it is out)
    const out = (reason?: DisconnectReason) => {
      if (reason === DisconnectReason.DUPLICATE_IDENTITY) forget();
    };
    ownRoom.on(RoomEvent.Disconnected, out);
    return () => {
      ownRoom.off(RoomEvent.Disconnected, out);
    };
  }, [ownRoom, forget]);
  const session = useSession(tokenSource, {
    room: ownRoom,
    agentConnectTimeoutMilliseconds: HER_START_MS,
    ...(agentName && { agentName }),
    ...(!tokenServerId && nativePair() && { participantMetadata: NATIVE_AUDIO }),
  });
  const { start, end, room, connectionState } = session;
  const status = useCallStatus(connectionState);
  const [history, setHistory] = useState(0);
  const revoked = useRef(false);
  const [problem, setProblem] = useState('');
  const [round, setRound] = useState(0); // (each try to join; a failed one schedules the next)
  const joining = useRef<AbortController | null>(null);
  const [checking, setChecking] = useState(false);
  const mounted = useRef(true);
  const retryTimer = useRef<number | undefined>(undefined);
  const joined = useRef(false); // (it was in the room before: a rejoin after a restart waits a moment first)
  // (the phone's app knows that this way does not answer, and brings a page on another. While a line waits this one goes on
  // trying until then: her Mac may wake first)
  const gaveUp = useRef(false);
  const failures = useRef(0); // (her side failed to start this many times in a row: each rejoin waits longer)
  // A native call keeps the page's room even when WebKit sleeps. Never start a
  // second room alongside that leg. Swift owns route changes and any deferred retry.
  const [onCall, setOnCall] = useState(false);
  const [holdingRoom, setHoldingRoom] = useState(false);
  const away = useAway(); // (closed on this Mac, kept behind its window)
  const wasAway = useRef(away);
  const [sent, setSent] = useState(false); // (a line they sent waits for her)
  const capture = useState(false);
  const [recording] = capture;
  useEffect(() => {
    if (!away || connectionState !== 'connected') return;
    const over = window.setTimeout(() => {
      window.vivAsLeft = false;
      forget();
      void end();
    }, AWAY_MS);
    return () => window.clearTimeout(over);
  }, [away, connectionState, end, forget]);
  useEffect(() => {
    if (!nativePair()) return;
    const read = () => {
      // The call keeps the mic while it lets a disconnected page rejoin on its own.
      const held = window.vivCallActive === true;
      setHoldingRoom(held);
      setOnCall(held || document.documentElement.hasAttribute('data-viv-phone-call'));
    };
    read();
    window.addEventListener('vivCallActive', read);
    return () => window.removeEventListener('vivCallActive', read);
  }, []);
  useEffect(() => {
    if (connectionState === 'connected') {
      revoked.current = false;
      gaveUp.current = false;
      nativePair()?.postMessage('joined');
    }
    if (!window.vivCallActive) return;
    // A brief signalling resume loses no words. Only report a sustained break.
    if (connectionState === 'signalReconnecting') {
      const timer = window.setTimeout(() => {
        if (window.vivCallActive) nativePair()?.postMessage('apart');
      }, 1000);
      return () => window.clearTimeout(timer);
    }
    if (connectionState === 'reconnecting' || connectionState === 'disconnected')
      nativePair()?.postMessage('apart');
  }, [connectionState]);
  useEffect(() => {
    if (!nativePair()) return;
    // A network change or foreground event may bring a pending retry forward.
    // The paired page's recovery guard handles rooms still reconnecting.
    const wake = () => {
      if (
        room.state !== 'disconnected' ||
        joining.current ||
        window.vivCallActive ||
        document.hidden
      )
        return;
      // The app may have kept this page after both routes failed. It has no
      // timer then, but a new network can bring it back without losing a draft.
      if (retryTimer.current === undefined && !gaveUp.current) return;
      window.clearTimeout(retryTimer.current);
      retryTimer.current = undefined;
      failures.current = 0;
      setRound((n) => n + 1);
    };
    window.vivWake = () => {
      window.dispatchEvent(new Event('viv:wake'));
      wake();
    };
    window.addEventListener('online', wake);
    document.addEventListener('visibilitychange', wake);
    return () => {
      delete window.vivWake;
      window.removeEventListener('online', wake);
      document.removeEventListener('visibilitychange', wake);
    };
  }, [room]);
  const onFailed = useCallback(() => {
    forget();
    failures.current += 1;
    setProblem(SAY.again);
  }, [forget]);
  const onHere = useCallback(() => {
    failures.current = 0;
  }, []);
  const coming = useCallback(async () => {
    try {
      const look = await fetch('/api/token', {
        cache: 'no-store',
        headers: returning(pass.current),
        signal: AbortSignal.timeout(6000),
      });
      const said = await look.json();
      return said.ready ? !!said.kept : undefined;
    } catch {
      return undefined; // (not known: this Mac is busy, or the line is down)
    }
  }, []);
  useEffect(() => {
    mounted.current = true;
    const stop = () => {
      joining.current?.abort();
      joining.current = null;
      window.clearTimeout(retryTimer.current);
      retryTimer.current = undefined;
    };
    const detach = visits.follow(
      ownRoom,
      () => {
        stop();
        forget();
        waits.current = joined.current = false;
      },
      () => {
        setChecking(false);
        setRound((n) => n + 1);
      }
    );
    return () => {
      mounted.current = false;
      detach();
      stop();
    };
  }, [ownRoom, visits, forget]);
  useEffect(() => {
    if (visits.signal.aborted) return;
    if (connectionState !== 'disconnected') {
      if (connectionState === 'connected') joined.current = true;
      return;
    }
    const bridge = nativePair();
    if (bridge && (holdingRoom || window.vivCallActive)) return;
    // Behind its closed window it asks for no room until it is opened again, but for a line they sent: that goes to her.
    const rests = away && !sent;
    const opened = wasAway.current && !away;
    wasAway.current = away;
    if (rests || opened) {
      // Opened again, it joins at once: nothing counts from before, a start that had failed too often neither.
      joined.current = false;
      failures.current = 0;
      window.clearTimeout(retryTimer.current);
      retryTimer.current = undefined;
      setProblem('');
    }
    if (rests || joining.current || retryTimer.current !== undefined) return;
    if (failures.current >= MOST_FAILURES) {
      if (bridge && !window.vivHolds && !window.vivStays && !gaveUp.current) {
        bridge.postMessage('lost');
        gaveUp.current = true;
        if (!window.vivDraft) return;
      }
      if (bridge) {
        setProblem(SAY.failed);
        failures.current = 0;
        retryTimer.current = window.setTimeout(() => {
          retryTimer.current = undefined;
          if (mounted.current) setRound((n) => n + 1);
        }, AGAIN_MS);
        return;
      }
      setProblem(SAY.lost);
      return;
    }
    // A single timer owns both startup retries and reconnects. An explicit retry replaces
    // that timer. Navigation and ordinary room updates cannot start a second join.
    const later = (delay = AGAIN_MS) => {
      retryTimer.current = window.setTimeout(() => {
        retryTimer.current = undefined;
        if (mounted.current) setRound((n) => n + 1);
      }, delay);
    };
    if (joined.current) {
      joined.current = false;
      later(pass.current ? 0 : (bridge ? 200 : AGAIN_MS / 3) * 2 ** failures.current);
      return;
    }
    // Keep the last result readable through the next check. The server waits up
    // to 45 seconds for the agent. A stalled connection must not strand the draft.
    const request = new AbortController();
    joining.current = request;
    setChecking(true);
    let deadline = window.setTimeout(() => request.abort(), bridge ? 4500 : 60_000);
    const { signal } = request;
    let needsPairing = false;
    (async () => {
      const said = await ready(true, {
        microphone: async () => undefined, // (asked for only when the user turns it on, or once after her very first hello: lib/first-hello.ts)
        claim: async () => {
          // (asked with its own place from the first moment: without it, the conversation it comes back to counts as another's)
          pass.current ||= keptPass();
          // A phone that is not paired yet goes to its pairing page (/pair) and learns nothing else (app/api/token GET).
          const check = () =>
            fetch('/api/token', {
              cache: 'no-store',
              headers: { ...returning(pass.current), [JOINS]: '1' },
              signal,
            });
          const probe = await check();
          const look = await probe.json().catch(() => null);
          signal.throwIfAborted();
          waits.current = look?.waits === true;
          if (bridge) {
            window.clearTimeout(deadline);
            deadline = window.setTimeout(() => request.abort(), 60_000);
          }
          if (look?.here === 'unpaired') {
            bridge?.postMessage({ said: '[]' }); // (a Mac that no longer knows this phone: nothing said there stays on it)
            if (bridge && !revoked.current) {
              revoked.current = true;
              bridge.postMessage('unpaired');
              delete window.vivLast;
              forgetWords();
              // Drop the history and room listeners together. The draft and outbox live above them.
              setHistory((n) => n + 1);
            }
            if (bridge && window.vivDraft) {
              needsPairing = true;
              return 'refused';
            }
            window.location.replace('/pair');
            return false;
          }
          if (!probe.ok) return claimResult(probe.status);
          if (typeof look?.ready !== 'boolean') return 'failed';
          if (look.kept) {
            if (look.here === 'mac') waits.current = true;
            return true;
          }
          if (!look.ready) setProblem((previous) => previous || SAY.waiting);
          // Every conversation she takes at once is open (app/api/token: her agent's own load): said, nothing claimed, and
          // asked again by itself. She is up and answering, so a room she did not join before this is no failure of hers.
          const busy = async () => {
            // The menu bar can have taken the last place since we looked. It is ours.
            const latest = look.here === 'mac' && (await check());
            if (latest && latest.ok && (await latest.json()).waits) {
              waits.current = true;
              return true;
            }
            failures.current = 0;
            return 'full' as const;
          };
          if (look?.full) return busy();
          signal.throwIfAborted();
          const reply = await fetch('/api/token', { method: 'PUT', signal });
          signal.throwIfAborted();
          // Voice can start while this claim waits. Choose the room at connection, not at prefetch.
          if (look.here === 'mac' && reply.status === 204) waits.current = 'claimed';
          return reply.status === 429 ? busy() : claimResult(reply.status);
        },
      });
      window.clearTimeout(deadline);
      if (joining.current !== request) return;
      if (said) {
        if (
          bridge &&
          !window.vivHolds &&
          !window.vivStays &&
          !window.vivCallActive &&
          !gaveUp.current &&
          (signal.aborted || said === SAY.failed)
        ) {
          bridge.postMessage('lost');
          gaveUp.current = true;
          if (!window.vivDraft) return;
        }
        setProblem(needsPairing ? SAY.unpaired : said);
        later(
          bridge && said === SAY.failed && (window.vivDraft || window.vivStays) ? 900 : AGAIN_MS
        );
        return;
      }
      setProblem('');
      if (bridge) deadline = window.setTimeout(() => request.abort(), 20_000);
      const failed = await open(true, {
        connect: () =>
          start({
            signal: bridge ? signal : undefined,
            tracks: { microphone: { enabled: false } },
          }),
        microphoneOn: async () => undefined,
        close: async () => {
          const tracks = [...room.localParticipant.trackPublications.values()].map(
            (pub) => pub.track
          );
          try {
            await end();
          } finally {
            tracks.forEach((track) => track?.stop());
          }
        },
      });
      if (joining.current !== request) return;
      // A room that could not open is a failed start too: after a few in a row the page stops asking, so a join that
      // keeps failing at once never keeps her call mark (app/api/token claim) and with it a settings restart held.
      if (failed) {
        failures.current += 1;
        forget();
      }
      setProblem(failed);
      if (failed) later();
    })().finally(() => {
      window.clearTimeout(deadline);
      if (joining.current !== request) return;
      joining.current = null;
      setChecking(false);
    });
  }, [connectionState, round, start, end, room, holdingRoom, away, sent, forget, visits]);

  function retry() {
    if (joining.current || connectionState !== 'disconnected') return;
    window.clearTimeout(retryTimer.current);
    retryTimer.current = undefined;
    failures.current = 0;
    joined.current = false;
    setProblem('');
    setRound((n) => n + 1);
  }

  const speakerOff = useSpeakerOff(); // (the bar's speaker: off, nothing of hers plays here)
  // (their phone's app has the call: this page's own leg is in, so her voice plays there, never twice: lib/native-call.ts)
  const others = useRemoteParticipants({ room: ownRoom });
  const onPhone = legIn(ownRoom.localParticipant.identity, others);
  // An answer that finishes late must not play into a private recording.
  const silent = speakerOff || onPhone || onCall || away || recording;
  // (her player out of the page a moment and in again, as the bar's speaker does: components/app/sound-on.tsx says when.
  // It comes back only once its absence was drawn, so out and in never fall into one drawing of a page just waking)
  const [out, setOut] = useState(0);
  useEffect(() => {
    if (!out) return;
    const back = window.setTimeout(() => setOut(0), out);
    return () => window.clearTimeout(back);
  }, [out]);
  const takeOut = useCallback((gap: number) => setOut(gap), []);
  const said = saidNow(problem);
  return (
    <AgentSessionProvider session={session} muted={silent} out={out > 0}>
      <AppSetup onFailed={onFailed} onHere={onHere} coming={coming} />
      <main className="vx-chat" data-on-call={onCall || undefined}>
        {/* These warnings have their own space, even at large text sizes or in a short window. */}
        <MindLine {...status} />
        <SoundOn muted={silent} out={takeOut} />
        <Hearing.Provider value={status.hearing}>
          <ConversationDraft room={room} joining={checking} onWaits={setSent} capture={capture}>
            <ViewController
              key={history}
              isVideoInputSupported={isVideoInputSupported}
              onTalkingChange={onTalkingChange}
              onCall={onCall}
              problem={said}
              // (it stands still through every check the page makes by itself: `retry` begins none beside one that runs)
              onRetry={
                [SAY.waiting, SAY.updating].includes(said) || connectionState !== 'disconnected'
                  ? undefined
                  : retry
              }
            />
          </ConversationDraft>
        </Hearing.Provider>
      </main>
      <Toaster
        icons={{
          warning: <WarningIcon weight="bold" />,
        }}
        position="top-center"
        className="toaster group"
        style={
          {
            '--normal-bg': 'var(--popover)',
            '--normal-text': 'var(--popover-foreground)',
            '--normal-border': 'var(--border)',
          } as React.CSSProperties
        }
      />
    </AgentSessionProvider>
  );
}
