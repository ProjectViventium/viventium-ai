'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useTheme } from 'next-themes';
import { ParticipantKind, type RemoteParticipant, RoomEvent } from 'livekit-client';
import { AnimatePresence, motion } from 'motion/react';
import {
  useAgent,
  useLocalParticipant,
  useSessionContext,
  useSessionMessages,
} from '@livekit/components-react';
import { AgentSessionView_01 } from '@/components/agents-ui/blocks/agent-session-view-01';
import {
  ModeToast,
  useCallMode,
  useChooseMode,
  useModeToast,
  useSeen,
} from '@/components/app/call-mode';
import { listenForMute } from '@/components/app/conversation-state';
import { useEarlier } from '@/components/app/earlier';
import { useOfferedFiles } from '@/components/app/file-link';
import { useLive } from '@/components/app/live';
import { chatReceipt, confirmed } from '@/lib/chat-receipt';
import { hisLines } from '@/lib/his-lines';
import { nativePair } from '@/lib/native-call';

const MotionSessionView = motion.create(AgentSessionView_01);

const VIEW_MOTION_PROPS = {
  variants: {
    visible: {
      opacity: 1,
    },
    hidden: {
      opacity: 0,
    },
  },
  initial: 'hidden',
  animate: 'visible',
  exit: 'hidden',
  transition: {
    duration: 0.16,
    ease: 'linear',
  },
};

interface ViewControllerProps {
  isVideoInputSupported: boolean;
  onTalkingChange?: (talking: boolean) => void;
  /** Their phone's app has a call on (its own microphone, never this page's: app.tsx). */
  onCall?: boolean;
  /** Why joining did not work yet, in plain words ('' when none); the page asks again by itself. */
  problem?: string;
  /** Ask again now instead of waiting. */
  onRetry?: () => void;
}

export function ViewController({
  isVideoInputSupported,
  onTalkingChange,
  onCall = false,
  problem = '',
  onRetry,
}: ViewControllerProps) {
  const session = useSessionContext();
  const { isConnected, room } = session;
  // Listen before the opening animation yields to the transcript. A Worker can already be waiting.
  const { messages: received } = useSessionMessages(session);
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const his = useRef(new Set<string>()); // (their words through a call leg of this page: his-lines.ts)
  const earlier = useEarlier(isConnected);
  const [saved, setSaved] = useState(new Set<string>());
  useEffect(() => {
    const receipt = chatReceipt(room);
    const disconnect = () => receipt.disconnect();
    const answer = (
      data: Uint8Array,
      sender?: RemoteParticipant,
      _kind?: unknown,
      topic?: string
    ) => {
      if (
        sender?.kind !== ParticipantKind.AGENT ||
        room.remoteParticipants.get(sender.identity) !== sender
      )
        return;
      if (topic !== 'viv.chat.saved' && topic !== 'viv.chat.retry') return;
      const key = new TextDecoder().decode(data);
      if (receipt.answer(key, topic === 'viv.chat.saved')) setSaved((old) => new Set(old).add(key));
    };
    room.on(RoomEvent.DataReceived, answer);
    room.on(RoomEvent.Disconnected, disconnect);
    return () => {
      room.off(RoomEvent.DataReceived, answer);
      room.off(RoomEvent.Disconnected, disconnect);
      disconnect();
    };
  }, [room]);
  const messages = useMemo(
    () => hisLines(confirmed(received, earlier, saved), localParticipant, his.current),
    [received, earlier, saved, localParticipant]
  );
  const voiceAvailable = localParticipant.permissions?.canPublish !== false;
  const agent = useAgent();
  const { resolvedTheme } = useTheme();
  const { mode, setMode, modes, mind, hasSettings } = useCallMode();
  const chooseMode = useChooseMode(setMode); // (the top bar's Mode: lib/mode-tap.ts)
  useLive(setMode); // (the menu bar's ears, Quiet and Listen, and eyes, through her agent: live.ts)
  useOfferedFiles(isConnected); // (which of her links name files she sent: file-link.tsx)
  useSeen(); // (whether this page is in view, for her agent: call-mode.tsx)
  // One conversation: typing works at once; the microphone, or a tap on a mode in the top bar, makes it a call in the
  // same room.
  const talking = isConnected && isMicrophoneEnabled;
  // Display the real local microphone in Settings too, including during a reconnect.
  useEffect(() => {
    onTalkingChange?.(isMicrophoneEnabled);
  }, [onTalkingChange, isMicrophoneEnabled]);
  useEffect(() => () => onTalkingChange?.(false), [onTalkingChange]);
  useEffect(() => listenForMute(window, localParticipant), [localParticipant]);
  // (the newest piece of speech-to-text: a new one brings the mode's toast while Quiet or Listen is on)
  const heard = messages.filter((m) => m.type === 'userTranscript').at(-1)?.id;
  const toast = useModeToast(mode, setMode, talking, agent.state === 'speaking', heard);
  const waiting: Record<string, string> = {
    talk: 'Viventium AI is listening. Say hello.',
    wing: 'Viventium AI is beside you, quiet until spoken to.',
    listen: 'Viventium AI is here with you, just listening.',
  };

  return (
    <>
      {/* Mode changes must never unmount the transcript, microphone controls or draft. */}
      <AnimatePresence>
        {talking && toast && <ModeToast key="mode-toast" mode={toast} />}
      </AnimatePresence>
      {/* The text box, draft files and focus stay put throughout a join or reconnect. */}
      <MotionSessionView
        problem={problem}
        onRetry={onRetry}
        {...VIEW_MOTION_PROPS}
        talking={talking}
        onCall={onCall}
        mode={mode}
        earlier={earlier}
        messages={messages}
        preConnectMessage={
          !isConnected || !agent.isConnected
            ? 'Viventium AI is joining...'
            : talking
              ? waiting[mode]
              : voiceAvailable
                ? nativePair()
                  ? 'Type a message or start a voice call.'
                  : 'Type, or press the microphone to talk.'
                : 'Type to Viventium AI.'
        }
        supportsAudioInput={voiceAvailable}
        supportsVideoInput={isVideoInputSupported}
        supportsScreenShare={isVideoInputSupported}
        audioVisualizerColor={resolvedTheme === 'dark' ? '#e2c69c' : '#b8a184'}
        mind={mind}
        hasSettings={hasSettings}
        modes={modes}
        onMode={chooseMode}
      />
    </>
  );
}
