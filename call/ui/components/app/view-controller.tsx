'use client';

import { useEffect, useMemo, useRef } from 'react';
import { useTheme } from 'next-themes';
import { AnimatePresence, motion } from 'motion/react';
import {
  useLocalParticipant,
  useRemoteParticipants,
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
import { useConversationDraft } from '@/components/app/conversation-draft';
import { listenForMute } from '@/components/app/conversation-state';
import { useEarlier, useStanding } from '@/components/app/earlier';
import { useOfferedFiles } from '@/components/app/file-link';
import { useLive } from '@/components/app/live';
import { useRoomAgent } from '@/hooks/useAgentErrors';
import { chatMessages } from '@/lib/chat-receipt';
import { hisLines } from '@/lib/his-lines';
import { endMenuVoice, menuVoice } from '@/lib/menu-voice';
import { wishMicrophone } from '@/lib/microphone-wish';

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
  const { messages: heardHere } = useSessionMessages(session);
  const { isMicrophoneEnabled, localParticipant } = useLocalParticipant();
  const his = useRef(new Set<string>()); // (their words through a call leg of this page: his-lines.ts)
  const behind = useRef(new Map<string, string>()); // (what a line that waits stands behind: lib/chat-receipt.ts)
  const awaitingEcho = useRef(new Set<string>());
  const { earlier, known, beside, withdrawn } = useEarlier(isConnected);
  const filed = useMemo(
    () => hisLines(heardHere, localParticipant, his.current),
    [heardHere, localParticipant]
  );
  const received = useStanding(filed, earlier, known, withdrawn);
  const { outbox, unsent, edit, setEdit, inputRef } = useConversationDraft();
  useEffect(() => {
    if (!edit) return;
    const line = known.find((row) => row.id === edit.turn) as { edit?: string | null } | undefined;
    // A missing reading says nothing. Even after a withdrawal, keep their new words for copying.
    if (!line && !withdrawn?.has(edit.turn)) return;
    const conflict = line?.edit === edit.revision ? undefined : (line?.edit ?? null);
    if (edit.conflict !== conflict) setEdit({ ...edit, conflict });
  }, [known, withdrawn, edit, setEdit]);
  const { messages, saved } = useMemo(
    () =>
      chatMessages(
        received,
        earlier,
        known,
        withdrawn,
        unsent,
        localParticipant,
        behind.current,
        awaitingEcho.current,
        outbox.other
      ),
    [received, earlier, known, withdrawn, unsent, localParticipant, outbox.other]
  );
  useEffect(() => {
    for (const key of saved) outbox.told(key, true);
  }, [outbox, saved]);
  const voiceAvailable = localParticipant.permissions?.canPublish !== false;
  const agent = useRoomAgent();
  const { resolvedTheme } = useTheme();
  const { mode, setMode, modes, mind, hasSettings } = useCallMode();
  const chooseMode = useChooseMode(setMode); // (the top bar's Mode: lib/mode-tap.ts)
  useLive(setMode, mode); // (the menu bar's ears, Quiet and Listen, and eyes, through her agent: live.ts)
  useOfferedFiles(isConnected); // (which of her links name files she sent: file-link.tsx)
  useSeen(inputRef); // (whether this page is in view or in use, for her agent: call-mode.tsx)
  // One conversation: typing works at once; the microphone, or a tap on a mode in the top bar, makes it a call in the
  // same room. Her voice in this Mac's menu bar, in this conversation, is the same call (lib/menu-voice.ts).
  const others = useRemoteParticipants({ room });
  const menu = menuVoice(localParticipant.identity, others);
  const there = useRef(menu);
  useEffect(() => {
    there.current = menu;
  });
  const microphone = isMicrophoneEnabled || !!menu;
  const talking = isConnected && microphone;
  // Display this Mac's real microphone in Settings too, including during a reconnect.
  useEffect(() => {
    onTalkingChange?.(microphone);
  }, [onTalkingChange, microphone]);
  useEffect(() => () => onTalkingChange?.(false), [onTalkingChange]);
  useEffect(
    () =>
      listenForMute(window, {
        setMicrophoneEnabled: async (on) => {
          wishMicrophone(localParticipant, on);
          if (!on && there.current) await endMenuVoice(room, there.current);
          return localParticipant.setMicrophoneEnabled(on);
        },
      }),
    [localParticipant, room]
  );
  // (the newest piece of speech-to-text: a new one brings the mode's toast while Quiet or Listen is on)
  // (by the piece's own number: every rewriting of its line comes under a new one)
  const newest = messages.filter((m) => m.type === 'userTranscript').at(-1);
  const heard = newest?.attributes?.['lk.segment_id'] ?? newest?.id;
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
        beside={beside}
        messages={messages}
        preConnectMessage={waiting[mode]}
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
