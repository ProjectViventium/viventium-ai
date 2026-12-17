'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { type ReceivedMessage, useAgent, useSessionContext } from '@livekit/components-react';
import { AgentChatTranscript } from '@/components/agents-ui/agent-chat-transcript';
import {
  AgentControlBar,
  type AgentControlBarControls,
} from '@/components/agents-ui/agent-control-bar';
import { ConversationStarter } from '@/components/app/conversation-draft';
import { ConversationOrbit } from '@/components/app/conversation-orbit';
import {
  type ConversationMind,
  preferThread,
  readFaceSize,
  saveFaceSize,
} from '@/components/app/conversation-state';
import { usePresence } from '@/components/app/presence';
import { MICROPHONE_FAILED } from '@/lib/live';
import { offeredOnce } from '@/lib/offered-once';
import { cn } from '@/lib/shadcn/utils';
import { speechStatus } from '@/lib/speech-status';
import { microphoneSentence } from '@/lib/start-call';
import { TileLayout } from './tile-view';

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
   * His microphone is on: the conversation is a call (her voice, Talk / Wing / Listen only). Off, he types. Either
   * way it is one conversation in one room: the transcript and the text box are always there, and so is she.
   *
   * @default false
   */
  talking?: boolean;
  /** How she is with him while he talks (Talk, Wing, Listen only). */
  mode?: string;
  modeName?: string;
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
  mode = 'talk',
  modeName,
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
  const ready = session.isConnected && agent.isConnected;
  const identity = ready ? agent.identity : undefined;
  const { room } = session;
  useEffect(() => {
    if (!identity) return;
    void room.localParticipant
      .sendText('ready', { topic: 'viv.transcript-ready', destinationIdentities: [identity] })
      .catch(() => {});
  }, [room, identity]);
  // (each file she offers shown once, where her words carry it: lib/offered-once.ts)
  const shown = useMemo(
    () => offeredOnce(earlier?.length ? [...earlier, ...messages] : messages),
    [earlier, messages]
  );
  // The face and thread share vertical space. Resizing never tears down the transcript or
  // changes the stream. Only Auto lets a new turn bring the words back into focus.
  const turns = useMemo(() => messages.filter((line) => speechStatus(line) !== 'live'), [messages]);
  const [size, setSize] = useState(readFaceSize);
  const compact = preferThread(turns, talking, agentState === 'thinking', size);
  const localSendId = turns.findLast(
    (m) => m.type === 'chatMessage' && m.from?.isLocal && !m.attributes?.['viv.approval.choice']
  )?.id;
  const idle = ready && !talking && agentState !== 'thinking' && agentState !== 'speaking';

  // Why his microphone could not be turned on (blocked for this page, none found, held by another app), in one plain
  // sentence above the bar until it works; typing goes on meanwhile.
  const [micProblem, setMicProblem] = useState('');
  useEffect(() => {
    if (talking) setMicProblem('');
  }, [talking]);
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
      <ConversationOrbit
        compact={compact}
        size={size}
        hasSettings={hasSettings}
        onSize={(next) => {
          setSize(next);
          saveFaceSize(next);
        }}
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
      <div className="vx-thread">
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
          <div className="vx-connect">
            <p role="status">{problem || preConnectMessage}</p>
            {problem && onRetry && (
              <button type="button" onClick={onRetry}>
                Try now
              </button>
            )}
          </div>
        )}
        {!compact && idle && !preferThread(turns, false, false) && (
          <ConversationStarter recentPending={presence.recentPending} />
        )}
        <div>
          {micProblem && (
            <p
              role="alert"
              className="text-muted-foreground px-4 pb-2 text-center text-sm leading-5"
            >
              {micProblem}
            </p>
          )}
          <AgentControlBar
            variant="livekit"
            controls={controls}
            isChatOpen={isChatOpen}
            isConnected={session.isConnected}
            waiting={!ready}
            busy={agentState === 'thinking' || agentState === 'speaking'}
            callMode={mode}
            modeName={modeName}
            mind={mind}
            hasSettings={hasSettings}
            onDeviceError={({ source, error }) => {
              if (source === 'microphone') setMicProblem(microphoneSentence(error));
            }}
            onDisconnect={session.end}
          />
        </div>
      </div>
    </section>
  );
}
