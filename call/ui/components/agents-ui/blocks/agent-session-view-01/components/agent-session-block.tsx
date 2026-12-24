'use client';

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { type Room, RpcError } from 'livekit-client';
import { type ReceivedMessage, useAgent, useSessionContext } from '@livekit/components-react';
import { AgentChatTranscript } from '@/components/agents-ui/agent-chat-transcript';
import {
  AgentControlBar,
  type AgentControlBarControls,
  type AgentControlBarProps,
} from '@/components/agents-ui/agent-control-bar';
import {
  ConversationStarter,
  useConversationDraft,
  useSending,
} from '@/components/app/conversation-draft';
import { ConversationOrbit } from '@/components/app/conversation-orbit';
import {
  type ConversationMind,
  type FaceSize,
  preferThread,
  readFaceSize,
  saveFaceSize,
  talkedBefore,
} from '@/components/app/conversation-state';
import { ConversationToolbar } from '@/components/app/conversation-toolbar';
import { useHearing } from '@/components/app/mind-line';
import { usePresence } from '@/components/app/presence';
import { useHearingLate } from '@/hooks/use-hearing-late';
import { useJoining } from '@/hooks/use-joining';
import { MICROPHONE_FAILED } from '@/lib/live';
import { nativePair } from '@/lib/native-call';
import { offeredOnce, shownInHistory } from '@/lib/offered-once';
import { boxGlass, phoneGlass } from '@/lib/phone-glass';
import { watchPhoneThread } from '@/lib/phone-thread';
import { useAway } from '@/lib/put-away';
import { cn } from '@/lib/shadcn/utils';
import { speechStatus } from '@/lib/speech-status';
import { SAY, microphoneSentence } from '@/lib/start-call';
import { TileLayout } from './tile-view';

// The socket can still look connected for several seconds after a Mac goes
// away. Confirm the actual send path only while a paired phone holds a draft.
// No polling when idle, hidden or calling. Only LiveKit owns room recovery.
function useDraftLink(room: Room, hasDraft: boolean, identity?: string) {
  const [missing, setMissing] = useState<string>();
  // Erasing a draft is never proof of recovery. Finish an outstanding
  // recovery check even if the user clears the last character.
  const checking = hasDraft || (identity !== undefined && missing === identity);
  useEffect(() => {
    if (!checking || !identity) return;
    const destinationIdentity = identity;
    let disposed = false;
    let timer: number | undefined;
    let pending = false;
    let misses = 0;
    const paused = () => document.hidden || window.vivCallActive;
    const check = async () => {
      if (disposed || paused() || pending) return;
      pending = true;
      let ok = false;
      try {
        ok =
          (await room.localParticipant.performRpc({
            destinationIdentity,
            method: 'viv.reachable',
            payload: '',
            responseTimeout: 1200,
          })) === 'ok';
      } catch (error) {
        // Previous hosts still support chat. Leave their connection state to the SDK.
        if (
          error instanceof RpcError &&
          (error.code === RpcError.ErrorCode.UNSUPPORTED_METHOD ||
            error.code === RpcError.ErrorCode.UNSUPPORTED_SERVER)
        ) {
          if (!disposed) setMissing(undefined);
          return;
        }
      } finally {
        pending = false;
      }
      if (disposed || paused()) return;
      misses = ok ? 0 : misses + 1;
      if (ok || misses >= 2) setMissing(ok ? undefined : destinationIdentity);
      timer = window.setTimeout(check, ok ? 2000 : misses === 1 ? 100 : 900);
    };
    const resume = () => {
      window.clearTimeout(timer);
      if (!paused()) void check();
    };
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('vivCallActive', resume);
    window.addEventListener('online', resume);
    void check();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', resume);
      window.removeEventListener('vivCallActive', resume);
      window.removeEventListener('online', resume);
    };
  }, [room, identity, checking]);
  return !identity || missing !== identity;
}

export interface AgentSessionView_01Props {
  /**
   * Message shown above the controls before the first chat message is sent.
   *
   * @default 'Agent is listening, ask it a question'
   */
  preConnectMessage?: string;
  problem?: string;
  onRetry?: () => void;
  supportsAudioInput?: boolean;
  /**
   * Enables or disables camera controls in the bottom control bar.
   *
   * @default true
   */
  supportsVideoInput?: boolean;
  /**
   * Enables or disables screen sharing controls in the bottom control bar.
   *
   * @default true
   */
  supportsScreenShare?: boolean;
  /**
   * The microphone is on: the conversation is a call (her voice, Talk / Quiet / Listen). Off, the user types. Either
   * way it is one conversation in one room: the transcript and the text box are always there, and so is she.
   *
   * @default false
   */
  talking?: boolean;
  /** Their phone's app has the call: its microphone is the app's, so `talking` stays off here. */
  onCall?: boolean;
  /** How she handles a voice call (Talk, Quiet, Listen). */
  mode?: string;
  /** Her voice modes as her settings name them (their hints), and a tap on one in the top bar (lib/mode-tap.ts). */
  modes?: ReadonlyArray<{ id: string; hint: string }>;
  onMode?: (id: string) => void;
  mind?: ConversationMind;
  hasSettings?: boolean;
  /** Messages from before this session (the one conversation, from any channel), shown above its own. */
  earlier?: ReceivedMessage[];
  messages: ReceivedMessage[];

  /** Selects the visualizer style rendered in the main tile area. */
  audioVisualizerType?: 'bar' | 'wave' | 'grid' | 'radial';
  /** Primary hex color used by supported audio visualizer variants. */
  audioVisualizerColor?: `#${string}`;
  /** Hue shift intensity used by certain visualizers. */
  audioVisualizerColorShift?: number;
  /** Number of bars to render when `audioVisualizerType` is `bar`. */
  audioVisualizerBarCount?: number;
  /** Number of rows in the visualizer when `audioVisualizerType` is `grid`. */
  audioVisualizerGridRowCount?: number;
  /** Number of columns in the visualizer when `audioVisualizerType` is `grid`. */
  audioVisualizerGridColumnCount?: number;
  /** Number of radial bars when `audioVisualizerType` is `radial`. */
  audioVisualizerRadialBarCount?: number;
  /** Base radius of the radial visualizer when `audioVisualizerType` is `radial`. */
  audioVisualizerRadialRadius?: number;
  /** Stroke width of the wave path when `audioVisualizerType` is `wave`. */
  audioVisualizerWaveLineWidth?: number;
  /** Optional class name merged onto the outer `<section>` container. */
  className?: string;
}

export function AgentSessionView_01({
  preConnectMessage = 'Agent is listening, ask it a question',
  problem,
  onRetry,
  supportsAudioInput = true,
  supportsVideoInput = true,
  supportsScreenShare = true,
  talking = false,
  onCall = false,
  mode = 'talk',
  modes,
  onMode,
  mind,
  hasSettings = false,
  earlier,
  messages,
  audioVisualizerType,
  audioVisualizerColor,
  audioVisualizerColorShift,
  audioVisualizerBarCount,
  audioVisualizerGridRowCount,
  audioVisualizerGridColumnCount,
  audioVisualizerRadialBarCount,
  audioVisualizerRadialRadius,
  audioVisualizerWaveLineWidth,
  ref,
  className,
  ...props
}: React.ComponentProps<'section'> & AgentSessionView_01Props) {
  const session = useSessionContext();
  // (one conversation: its transcript is always open, never a toggle to find)
  const isChatOpen = true;
  const agent = useAgent();
  const presence = usePresence();
  const agentState = agent.state;
  // LiveKit keeps isConnected true during signaling and media recovery.
  // A paired phone can continue typing, but must wait for both before sending or dialing.
  const paired = !!nativePair();
  const joined =
    (paired ? session.connectionState === 'connected' : session.isConnected) && agent.isConnected;
  const { message, files, unsent } = useConversationDraft();
  const keepingDraft = paired && Boolean(message || files.length || unsent.length);
  const reachable = useDraftLink(
    session.room,
    keepingDraft,
    paired && joined ? agent.identity : undefined
  );
  const ready = joined && reachable;
  const away = useAway(); // (behind a closed window nobody waits for her)
  const { late: joinsLate, quiet } = useJoining(ready, away, problem, !paired && !talking);
  // (a long upload holds up the look whether she can be reached: that never ends the upload)
  useSending(session.room, joined && session.connectionState === 'connected');
  const waitingForRoom =
    problem === SAY.unpaired || problem === SAY.refused
      ? problem
      : paired && Boolean(message || files.length)
        ? 'Reconnecting. Your draft is still here.'
        : !reachable || (paired && session.isConnected && session.connectionState !== 'connected')
          ? 'Reconnecting to your Mac…'
          : problem || preConnectMessage;
  const identity = joined ? agent.identity : undefined;
  const { room } = session;
  useEffect(() => {
    if (!identity) return;
    void room.localParticipant
      .sendText('ready', { topic: 'viv.transcript-ready', destinationIdentities: [identity] })
      .catch(() => {});
  }, [room, identity]);
  // (each file she offers shown once, where her words carry it: lib/offered-once.ts)
  // (what the page had received when the history came: read then, not again with every new line)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const held = useMemo(() => shownInHistory(earlier ?? [], messages), [earlier]);
  const shown = useMemo(
    () =>
      offeredOnce(
        earlier?.length ? [...earlier, ...messages.filter((line) => !held.has(line.id))] : messages
      ),
    [earlier, held, messages]
  );
  // The face and thread share vertical space. Resizing never tears down the transcript or
  // changes the stream. Only Auto lets a new turn bring the words back into focus.
  const turns = useMemo(() => messages.filter((line) => speechStatus(line) !== 'live'), [messages]);
  const [size, setSize] = useState(readFaceSize);
  const desktopToolbar = React.useContext(ConversationToolbar);
  const chooseSize = useCallback((next: FaceSize) => {
    setSize(next);
    saveFaceSize(next);
  }, []);
  const inline = paired && document.documentElement.hasAttribute('data-viv-inline');
  const thread = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const phone = inline && nativePair();
    if (!phone || !thread.current) return;
    const box = thread.current.parentElement?.querySelector<HTMLElement>('.vx-composer');
    const unbox = box && boxGlass(box, thread.current, (message) => phone.postMessage(message));
    const unwatch = watchPhoneThread(
      thread.current,
      (message) => phone.postMessage(message),
      chooseSize,
      phoneGlass
    );
    return () => {
      unwatch?.();
      unbox?.();
    };
  }, [inline, chooseSize]);
  const [toolbar, setToolbar] = useState<HTMLElement | null>(null);
  const compact = preferThread(turns, talking || onCall, agentState === 'thinking', size);
  const localSendId = turns.findLast(
    (m) => m.type === 'chatMessage' && m.from?.isLocal && !m.attributes?.['viv.approval.choice']
  )?.id;
  const idle = ready && !talking && agentState !== 'thinking' && agentState !== 'speaking';

  // Why the microphone could not be turned on (blocked for this page, none found, held by another app), in one plain
  // sentence above the bar until it works; typing goes on meanwhile.
  const [micProblem, setMicProblem] = useState('');
  const hearing = useHearing();
  const late = useHearingLate();
  const notice = micProblem || (supportsAudioInput && ready ? hearing || late : '');
  // LiveKit recreates its device observer whenever its error handler changes.
  const onDeviceError = React.useCallback<NonNullable<AgentControlBarProps['onDeviceError']>>(
    ({ source, error }) => {
      if (source === 'microphone') setMicProblem(microphoneSentence(error));
    },
    []
  );
  const forget = React.useCallback(() => setMicProblem(''), []);
  useEffect(() => {
    if (talking) setMicProblem('');
    if (!paired) return;
    const active = () => {
      if (window.vivCallActive) setMicProblem('');
    };
    active();
    window.addEventListener('vivCallActive', active);
    return () => window.removeEventListener('vivCallActive', active);
  }, [talking, paired]);
  useEffect(() => {
    // (the menu bar's Ears asked for it and it could not be turned on: the same sentence, lib/live.ts)
    const said = (event: Event) => setMicProblem(microphoneSentence((event as CustomEvent).detail));
    window.addEventListener(MICROPHONE_FAILED, said);
    return () => window.removeEventListener(MICROPHONE_FAILED, said);
  }, []);

  const controls: AgentControlBarControls = {
    leave: false, // (nothing to end: the microphone button ends talking, and the page is the conversation)
    microphone: supportsAudioInput,
    chat: false,
    camera: supportsVideoInput,
    screenShare: supportsScreenShare,
  };

  return (
    <section
      ref={ref}
      className={cn('vx-conversation', className)}
      data-compact={compact}
      data-size={size}
      data-thread={shown.length > 0 || size === 'large'}
      {...props}
    >
      <header ref={setToolbar} className="vx-phone-tools" aria-label="Conversation controls" />
      <ConversationOrbit
        toolbar={paired ? toolbar : null}
        inline={inline}
        compact={compact}
        size={size}
        hasSettings={hasSettings}
        onSize={chooseSize}
      >
        <TileLayout
          presence={presence}
          joined={session.isConnected}
          isChatOpen={isChatOpen}
          talking={talking}
          mode={mode}
          audioVisualizerType={audioVisualizerType}
          audioVisualizerColor={audioVisualizerColor}
          audioVisualizerColorShift={audioVisualizerColorShift}
          audioVisualizerBarCount={audioVisualizerBarCount}
          audioVisualizerRadialBarCount={audioVisualizerRadialBarCount}
          audioVisualizerRadialRadius={audioVisualizerRadialRadius}
          audioVisualizerGridRowCount={audioVisualizerGridRowCount}
          audioVisualizerGridColumnCount={audioVisualizerGridColumnCount}
          audioVisualizerWaveLineWidth={audioVisualizerWaveLineWidth}
        />
      </ConversationOrbit>
      <div className="vx-thread" ref={thread}>
        <AgentChatTranscript
          agentState={agentState}
          messages={shown}
          localSendId={localSendId}
          onApprovalReply={(text, code) =>
            room.localParticipant.sendText(text, {
              topic: 'lk.chat',
              attributes: { 'viv.approval.choice': code },
            })
          }
          className="mx-auto"
        />
        {ready && shown.length === 0 && !idle && agentState !== 'thinking' && (
          <p role="status" className="vx-prompt">
            {preConnectMessage}
          </p>
        )}
      </div>
      <div className="vx-compose-wrap">
        {!ready && (
          <div
            className="vx-connect"
            data-problem={(!!problem && problem !== SAY.waiting && !quiet) || undefined}
            data-late={joinsLate || undefined}
          >
            <p role="status">{!quiet && waitingForRoom}</p>
            {problem && onRetry && !quiet && (
              <button type="button" onClick={onRetry}>
                Try now
              </button>
            )}
          </div>
        )}
        {!compact && idle && talkedBefore(earlier) && !preferThread(turns, false, false) && (
          <ConversationStarter recentPending={presence.recentPending} />
        )}
        <div>
          {notice && (
            <p
              role={micProblem ? 'alert' : 'status'}
              className="text-muted-foreground px-4 pb-2 text-center text-sm leading-5"
            >
              {notice}
            </p>
          )}
          {hasSettings && (
            <Link
              className="vx-mind"
              href={mind?.accounts ? '/settings#accounts' : '/settings#brain'}
              prefetch={false}
              data-state={mind?.state}
              title={mind?.detail ?? 'Choose a mind in Brain'}
            >
              <span>{mind?.label ?? 'Choose a mind'}</span>
            </Link>
          )}
          <AgentControlBar
            toolbar={paired ? toolbar : desktopToolbar}
            variant="livekit"
            controls={controls}
            isChatOpen={isChatOpen}
            isConnected={session.isConnected}
            waiting={!ready}
            closed={problem === SAY.unpaired}
            busy={agentState === 'thinking' || agentState === 'speaking'}
            callMode={mode}
            modes={modes}
            onMode={onMode}
            onDeviceError={onDeviceError}
            onAsked={forget}
            onDisconnect={session.end}
          />
        </div>
      </div>
    </section>
  );
}
