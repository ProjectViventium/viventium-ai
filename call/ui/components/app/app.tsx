'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Room, TokenSource } from 'livekit-client';
import { useRemoteParticipants, useSession } from '@livekit/components-react';
import { WarningIcon } from '@phosphor-icons/react/dist/ssr';
import { AgentSessionProvider } from '@/components/agents-ui/agent-session-provider';
import { ConversationDraft } from '@/components/app/conversation-draft';
import { MindLine } from '@/components/app/mind-line';
import { SoundOn } from '@/components/app/sound-on';
import { ViewController } from '@/components/app/view-controller';
import { Toaster } from '@/components/ui/sonner';
import { useSpeakerOff } from '@/hooks/use-speaker';
import { useAgentErrors } from '@/hooks/useAgentErrors';
import { useDebugMode } from '@/hooks/useDebug';
import { legIn } from '@/lib/native-call';
import { SAY, claimResult, open, ready } from '@/lib/start-call';
import './conversation.css';

const IN_DEVELOPMENT = process.env.NODE_ENV !== 'production';

// How long the page waits before it asks again, while Viventium is still starting or after the room closed (a restart):
// the conversation comes back by itself, nobody has to press anything.
const AGAIN_MS = 3000;

// After this many failed starts in a row her side is not coming up by itself: the page stops asking (every ask holds a
// settings restart back, and a restart may be what fixes it) and says so, with one way to ask again.
const MOST_FAILURES = 3;

function AppSetup({ onFailed, onHere }: { onFailed: () => void; onHere: () => void }) {
  useDebugMode({ enabled: IN_DEVELOPMENT });
  useAgentErrors({ onFailed, onHere });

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
  const tokenSource = useMemo(
    () =>
      tokenServerId
        ? TokenSource.developmentTokenServer(tokenServerId)
        : TokenSource.endpoint(tokenEndpoint),
    [tokenServerId, tokenEndpoint]
  );

  // The page is the conversation (the requirement: no "start call" step, no chat/call path separation). It joins at
  // once with the microphone off: typing works straight away, and the microphone button makes it a call in the same
  // room (her agent follows the microphone: call/agent.py set_voice). In order, leaving nothing open when a step fails
  // (lib/start-call.ts): she can answer (app/api/token PUT: it waits until Viventium can answer and holds a settings
  // restart back), then the room. While she is still starting, or after the room closed (a restart), the page says so
  // in one plain sentence and asks again by itself.
  // Her room, made once. When the microphone goes off (a call ends), its track is stopped, not only muted: a muted
  // track keeps the device open, so an iPhone still showed its microphone in use after End, until the page closed
  // (seen on an iPhone). The next call takes the microphone afresh (as the check before the room opens does).
  const ownRoom = useMemo(() => new Room({ publishDefaults: { stopMicTrackOnMute: true } }), []);
  const session = useSession(
    tokenSource,
    agentName ? { room: ownRoom, agentName } : { room: ownRoom }
  );
  const { start, end, room, connectionState } = session;
  const [problem, setProblem] = useState('');
  const [round, setRound] = useState(0); // (each try to join; a failed one schedules the next)
  const joining = useRef<AbortController | null>(null);
  const [checking, setChecking] = useState(false);
  const mounted = useRef(true);
  const retryTimer = useRef<number | undefined>(undefined);
  const joined = useRef(false); // (it was in the room before: a rejoin after a restart waits a moment first)
  const failures = useRef(0); // (her side failed to start this many times in a row: each rejoin waits longer)
  const wasFull = useRef(false); // (the last answer was that every conversation she takes at once is open)
  const onFailed = useCallback(() => {
    failures.current += 1;
    setProblem('Viventium could not join. Trying again…');
  }, []);
  const onHere = useCallback(() => {
    failures.current = 0;
  }, []);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      joining.current?.abort();
      joining.current = null;
      window.clearTimeout(retryTimer.current);
      retryTimer.current = undefined;
    };
  }, []);
  useEffect(() => {
    if (connectionState !== 'disconnected') {
      if (connectionState === 'connected') joined.current = true;
      return;
    }
    if (joining.current || retryTimer.current !== undefined) return;
    if (failures.current >= MOST_FAILURES) {
      setProblem('Viventium could not answer. Try now, or open Settings.');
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
      later((AGAIN_MS / 3) * 2 ** failures.current);
      return;
    }
    // Keep the last result readable through the next check. The server waits up
    // to 45 seconds for the agent. A stalled connection must not strand the draft.
    const request = new AbortController();
    joining.current = request;
    setChecking(true);
    const deadline = window.setTimeout(() => request.abort(), 60_000);
    const { signal } = request;
    (async () => {
      const said = await ready(true, {
        microphone: async () => undefined, // (the microphone is asked for only when he turns it on)
        claim: async () => {
          // A phone that is not paired yet goes to its pairing page (/pair) and learns nothing else (app/api/token GET).
          const probe = await fetch('/api/token', { cache: 'no-store', signal });
          const look = await probe.json().catch(() => null);
          signal.throwIfAborted();
          if (look?.here === 'unpaired') {
            window.location.replace('/pair');
            return false;
          }
          if (!probe.ok) return claimResult(probe.status);
          if (typeof look?.ready !== 'boolean') return 'failed';
          if (!look.ready) setProblem((previous) => previous || SAY.waiting);
          // Every conversation she takes at once is open (app/api/token: her agent's own load): said, nothing claimed, and
          // asked again by itself. She is up and answering, so a room she did not join before this is no failure of hers.
          const busy = () => {
            failures.current = 0;
            wasFull.current = true;
            return 'full' as const;
          };
          if (look?.full) return busy();
          if (wasFull.current) {
            // A place came free: LiveKit's server hears of it at her next status, within 1.5 s (agents/worker.py
            // UPDATE_STATUS_INTERVAL), and a room opened before that never gets her. One status later, then on.
            wasFull.current = false;
            await new Promise((resolve) => setTimeout(resolve, 2000));
          }
          signal.throwIfAborted();
          const reply = await fetch('/api/token', { method: 'PUT', signal });
          signal.throwIfAborted();
          return reply.status === 429 ? busy() : claimResult(reply.status);
        },
      });
      window.clearTimeout(deadline);
      if (joining.current !== request) return;
      if (said) {
        setProblem(said);
        later();
        return;
      }
      setProblem('');
      const failed = await open(true, {
        connect: () => start({ tracks: { microphone: { enabled: false } } }),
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
      if (failed) failures.current += 1;
      setProblem(failed);
      if (failed) later();
    })().finally(() => {
      if (joining.current !== request) return;
      joining.current = null;
      setChecking(false);
    });
  }, [connectionState, round, start, end, room]);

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
  return (
    <AgentSessionProvider session={session} muted={speakerOff || onPhone}>
      <AppSetup onFailed={onFailed} onHere={onHere} />
      <main className="vx-chat">
        {/* These warnings have their own space, even at large text sizes or in a short window. */}
        <MindLine />
        <SoundOn />
        <ConversationDraft>
          <ViewController
            isVideoInputSupported={isVideoInputSupported}
            onTalkingChange={onTalkingChange}
            problem={problem}
            onRetry={checking || connectionState !== 'disconnected' ? undefined : retry}
          />
        </ConversationDraft>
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
