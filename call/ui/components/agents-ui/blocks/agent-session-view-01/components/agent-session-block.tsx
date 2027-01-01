'use client';

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import { type LocalAudioTrack, type Room, RpcError } from 'livekit-client';
import { Monitor } from 'lucide-react';
import {
  type ReceivedMessage,
  useIsSpeaking,
  useLocalParticipant,
  useSessionContext,
} from '@livekit/components-react';
import {
  AgentChatTranscript,
  withWhatWasAsked,
} from '@/components/agents-ui/agent-chat-transcript';
import {
  AgentControlBar,
  type AgentControlBarControls,
  type AgentControlBarProps,
} from '@/components/agents-ui/agent-control-bar';
import { useConversationDraft, useSending } from '@/components/app/conversation-draft';
import { ConversationOrbit } from '@/components/app/conversation-orbit';
import {
  type ConversationMind,
  type FaceSize,
  aloud,
  followFaceSize,
  preferThread,
  readFaceSize,
  saveFaceSize,
  someoneAsked,
} from '@/components/app/conversation-state';
import { ConversationToolbar } from '@/components/app/conversation-toolbar';
import { useHelp } from '@/components/app/help';
import { useHearing } from '@/components/app/mind-line';
import { LiveAudio } from '@/components/app/note-actions';
import { usePresence } from '@/components/app/presence';
import { Tip } from '@/components/ui/tooltip';
import { LINES, LINE_GONE, LOST_DARK, useHearingLate } from '@/hooks/use-hearing-late';
import { useJoining } from '@/hooks/use-joining';
import { useLate } from '@/hooks/use-late';
import { useMoves } from '@/hooks/use-moves';
import { useSaid } from '@/hooks/use-said';
import { usePaused, useSaying, useThought } from '@/hooks/use-thought';
import { useRoomAgent } from '@/hooks/useAgentErrors';
import { HELLO_BUSY } from '@/lib/first-hello';
import { KEEPS } from '@/lib/first-words';
import { MICROPHONE_FAILED } from '@/lib/live';
import { TOO_LATE, nativePair } from '@/lib/native-call';
import { amongst, elsewhere, offeredOnce, saidOnce, shownInHistory } from '@/lib/offered-once';
import { isSpoken, isWhole, oneBubble, underQuestions } from '@/lib/one-bubble';
import { atNow } from '@/lib/outbox';
import { boxGlass, phoneGlass } from '@/lib/phone-glass';
import { watchPhoneThread } from '@/lib/phone-thread';
import { useAway } from '@/lib/put-away';
import { cn } from '@/lib/shadcn/utils';
import { followHer } from '@/lib/sound-graph';
import { speechStatus } from '@/lib/speech-status';
import { SAY, macWindow, microphoneSentence } from '@/lib/start-call';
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

// Her word that a line is hers comes a moment before her own state says that she thinks about it: Stop stays in between.
function useStays(on: boolean, state: string) {
  const [stays, setStays] = useState(false);
  useEffect(() => {
    if (on) return setStays(true);
    if (state === 'thinking' || state === 'speaking') return setStays(false);
    const end = window.setTimeout(() => setStays(false), 1200);
    return () => window.clearTimeout(end);
  }, [on, state]);
  return [on || stays, setStays] as const;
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
  mind?: ConversationMind | null;
  hasSettings?: boolean;
  /** Messages from before this session (the one conversation, from any channel), shown above its own. */
  earlier?: ReceivedMessage[];
  /** Said in another window or on Telegram while this one is open, shown among its own by their times. */
  beside?: ReceivedMessage[];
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
  beside,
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
  const agent = useRoomAgent();
  const presence = usePresence();
  // LiveKit keeps isConnected true during signaling and media recovery.
  // A paired phone can continue typing, but must wait for both before sending or dialing.
  const paired = !!nativePair();
  const joined =
    (paired ? session.connectionState === 'connected' : session.isConnected) && agent.isConnected;
  const { writing, files, unsent, outbox, recording } = useConversationDraft();
  const keepingDraft = paired && Boolean(writing || files.length || unsent.length);
  const reachable = useDraftLink(
    session.room,
    keepingDraft,
    paired && joined ? agent.identity : undefined
  );
  const ready = joined && reachable;
  const away = useAway(); // (behind a closed window nobody waits for her)
  // (in the Mac's own window a talk goes on by itself, and what is said until then is kept, but in Quiet: agent-control-bar.tsx;
  // a paired phone keeps what is typed, and in a call it is told how the line stands)
  const {
    late: joinsLate,
    quiet,
    says,
  } = useJoining(
    ready,
    away,
    problem,
    paired ? !onCall : !talking || (KEEPS && macWindow() && mode !== 'wing'),
    !!onRetry || (paired && !onCall)
  );
  // (a long upload holds up the look whether she can be reached: that never ends the upload)
  useSending(session.room, joined && session.connectionState === 'connected');
  // (the Mac was asked and answered: she is on her way there. A line that is being made again has no answer yet)
  const answered = problem
    ? [SAY.waiting, SAY.starting, SAY.again].includes(problem)
    : reachable && !['reconnecting', 'signalReconnecting'].includes(session.connectionState);
  const failed = !ready && !quiet && (joinsLate || (!!problem && !answered));
  const waitingForRoom =
    problem === SAY.unpaired || problem === SAY.refused
      ? problem === SAY.unpaired && window.vivKeeps
        ? SAY.unpairedKept
        : problem
      : paired && !onCall
        ? answered
          ? SAY.starting
          : says === SAY.failed || says === SAY.lost
            ? window.vivUnsent
              ? SAY.away
              : SAY.awayOpen
            : says
        : !reachable ||
            (paired && (!problem || problem === SAY.waiting)) ||
            (paired && session.isConnected && session.connectionState !== 'connected')
          ? 'Reconnecting to your Mac…'
          : says;
  const byItself =
    paired &&
    !onCall &&
    [SAY.away, SAY.awayOpen, SAY.starting, SAY.unpairedKept].includes(waitingForRoom);
  const identity = joined ? agent.identity : undefined;
  const { room } = session;
  useEffect(() => {
    if (!identity) return;
    void room.localParticipant
      .sendText('ready', { topic: 'viv.transcript-ready', destinationIdentities: [identity] })
      .catch(() => {});
  }, [room, identity]);
  const lines = useMemo(() => withWhatWasAsked(messages), [messages]);
  // (each file she offers shown once, where her words carry it: lib/offered-once.ts)
  // (what the page had received when the history came: read then, not again with every new line)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const held = useMemo(() => shownInHistory(earlier ?? [], lines), [earlier]);
  // (their newest line, not the talk's: her thinking can be told before the words it is about)
  const voice = useIsSpeaking(room.localParticipant);
  const paused = usePaused(agent.state, voice);
  const saying = useSaying(lines, agent.state === 'speaking' || paused);
  const shown = useMemo(
    () =>
      // (last: amongst puts every line where its time says, and an answer can come after a later question)
      underQuestions(
        amongst(
          oneBubble(
            saidOnce(
              offeredOnce(
                earlier?.length
                  ? [...earlier, ...lines.filter((line) => !held.has(line.id))]
                  : lines
              ),
              saying
            )
          ),
          oneBubble(saidOnce(offeredOnce(beside ?? [])))
        )
      ),
    [earlier, held, lines, beside, saying]
  );
  // (what is said in another window neither moves the face here nor is a question she thinks about here)
  const own = useMemo(() => shown.filter((line) => !elsewhere(line)), [shown]);
  // The face and thread share vertical space. Resizing never tears down the transcript or
  // changes the stream. Only Auto lets a new turn bring the words back into focus.
  const turns = useMemo(() => messages.filter((line) => speechStatus(line) !== 'live'), [messages]);
  // Text generation can report “speaking” even when the room is silent.
  const output = agent.microphoneTrack?.participant;
  const readingAloud = useIsSpeaking(output ?? room.localParticipant) && !!output;
  const agentState = useThought(
    agent.state,
    isSpoken(turns.findLast((line) => line.from?.isLocal && !line.attributes?.['viv.later'])),
    voice
  );
  // 'Thinking...' and Stop come together: by her own state, or while she is at a line before that says so (lib/outbox.ts).
  // Of a line they pressed Stop on she is not said to think as it becomes hers; of one behind it she is, while it still waits.
  const newest = own.findLast(
    (line) => !line.attributes?.['viv.stopped'] && !line.attributes?.['viv.later']
  );
  const dropped = agentState === 'thinking' && outbox.stopped.has(newest?.id ?? '');
  const state = dropped ? 'listening' : agentState;
  const answers = state === 'thinking' || state === 'speaking';
  const atLine = ready && state !== 'speaking' && atNow(unsent).length > 0;
  const [stoppable, setStoppable] = useStays(atLine, state);
  const onStop = useCallback(() => {
    if (answers) return; // (that is what they stop: a line she is at beside it goes on)
    outbox.stop();
    setStoppable(false);
  }, [answers, outbox, setStoppable]);
  // (what is kept with Command and Return waits for what she really does, also where 'Thinking...' does not show it yet)
  const engaged =
    stoppable || paused || (!dropped && (agent.state === 'thinking' || agent.state === 'speaking'));
  // (told before a way to her is taken up in the same drawing, useSending: she may be speaking as this page joins)
  useLayoutEffect(() => {
    if (engaged) outbox.answers(true);
  }, [outbox, engaged]);
  useEffect(() => (engaged ? () => outbox.answers(false) : undefined), [outbox, engaged]);
  const [size, setSize] = useState(readFaceSize);
  const desktopToolbar = React.useContext(ConversationToolbar);
  const chooseSize = useCallback((next: FaceSize) => {
    setSize(next);
    saveFaceSize(next);
  }, []);
  useEffect(() => followFaceSize(setSize), []);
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
  // (a window opened again keeps the place its words had, until that conversation is over: app.tsx; tools/menubar/main.swift)
  const {
    card: helpCard,
    face,
    theme,
  } = useHelp(paired, turns.at(-1)?.id, { joined, mode, talking });
  const shownSize = face ?? size;
  const compact =
    preferThread(turns, aloud(talking, onCall, own), shownSize) ||
    (!face && size === 'auto' && (!!helpCard || !!window.vivAsLeft));
  useMoves(thread, !paired && compact);
  // (what they sent last, which can stand above a line kept for later: the talk goes to its end at that, and at no other)
  const localSendId =
    outbox.newest ??
    turns.findLast(
      (m) => m.type === 'chatMessage' && m.from?.isLocal && !m.attributes?.['viv.approval.choice']
    )?.id;

  // Why the microphone could not be turned on (blocked for this page, none found, held by another app), in one plain
  // sentence above the bar until it works; typing goes on meanwhile.
  const [micProblem, setMicProblem] = useState('');
  const [micBusy, setMicBusy] = useState(false);
  useEffect(() => {
    const changed = (event: Event) => setMicBusy((event as CustomEvent<boolean>).detail);
    window.addEventListener(HELLO_BUSY, changed);
    return () => window.removeEventListener(HELLO_BUSY, changed);
  }, []);
  const hearing = useHearing();
  const [late, over] = useHearingLate();
  // (what was said here has waited too long for its words: this page says so itself, however busy her Mac is)
  const { microphoneTrack } = useLocalParticipant();
  // (said before she is here, it waits as well: the same microphone is hers once she is)
  const [early, setEarly] = useState<LocalAudioTrack>();
  const hers = microphoneTrack?.track;
  if (hers && early) setEarly(undefined);
  const theirs = turns.findLast((line) => line.type === 'userTranscript');
  // (the words of a whole sentence: while only its beginning stands there, the rest is still waited for)
  const whole = turns.findLast(isWhole);
  const noteStill = agentState === 'speaking';
  const waits = useSaid(
    hers ?? early,
    mode === 'talk' && (!!early || (talking && ready)),
    agentState === 'speaking',
    `${whole?.id} ${whole?.message}`,
    localSendId,
    over,
    !hers,
    agent.state === 'thinking' ? 'thinks' : agent.state === 'speaking' ? 'speaks' : ''
  );
  // (no sound graph opens or closes while she is to be heard: lib/sound-graph.ts)
  const herTrack = agent.microphoneTrack?.publication?.track;
  useEffect(() => followHer(herTrack), [herTrack]);
  // (LiveKit makes the line again. The signal's alone is back in 2 s, and what is said goes on being heard meanwhile)
  const deaf = useLate(talking && session.connectionState !== 'connected', 4_000);
  const notice =
    (micBusy && 'Your microphone is in use by another app. Close it there.') ||
    micProblem ||
    (deaf && (ready || quiet) && LINE_GONE) || // (else the line above says how she is reached)
    (supportsAudioInput && ready ? hearing || late : '') ||
    (supportsAudioInput ? (LINES[waits] ?? '') : '');
  const unheard = useRef(false);
  unheard.current = !!waits && waits !== 'none'; // (then nothing was said)
  useEffect(() => {
    // (she knows nothing of it: Talk stays open for the next try, call/agent.py)
    if (waits === 'lost' && hers)
      room.localParticipant.sendText('1', { topic: 'viv.unheard' }).catch(() => undefined);
  }, [waits, hers, room]);
  // LiveKit recreates its device observer whenever its error handler changes.
  const onDeviceError = React.useCallback<NonNullable<AgentControlBarProps['onDeviceError']>>(
    ({ source, error }) => {
      if (source !== 'microphone') return;
      const says = microphoneSentence(error);
      // (a start that is over, and they said something into it: they are told that, not of a call)
      setMicProblem(says === TOO_LATE && unheard.current ? LOST_DARK : says);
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
      data-size={shownSize}
      data-empty={!shown.length || undefined}
      // (the room for her first words is there before them, so her face keeps its place as they come)
      data-thread={!paired || shown.length > 0 || shownSize === 'large'}
      {...props}
    >
      <header ref={setToolbar} className="vx-phone-tools" aria-label="Conversation controls" />
      <ConversationOrbit
        toolbar={paired ? toolbar : null}
        inline={inline}
        compact={compact}
        size={shownSize}
        hasSettings={hasSettings}
        onSize={chooseSize}
      >
        <TileLayout
          presence={presence}
          trialTheme={theme}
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
        <LiveAudio.Provider value={readingAloud || talking || onCall || recording || away}>
          <AgentChatTranscript
            localCard={helpCard}
            agentState={onCall || someoneAsked(turns, own) ? state : undefined}
            messages={shown}
            waiting={atLine}
            localSendId={localSendId}
            localSpokenId={theirs?.id}
            onApprovalReply={(text, code) =>
              room.localParticipant.sendText(text, {
                topic: 'lk.chat',
                attributes: { 'viv.approval.choice': code },
              })
            }
            className="mx-auto"
          />
        </LiveAudio.Provider>
        {ready &&
          talking &&
          shown.length === 0 &&
          agentState !== 'thinking' &&
          agentState !== 'speaking' && (
            <p role="status" className="vx-prompt">
              {preConnectMessage}
            </p>
          )}
      </div>
      <div className="vx-compose-wrap">
        {/* (the iPhone's app learns that she is here from what comes and goes directly in .vx-compose-wrap: Shell.swift painted) */}
        <div key={paired && ready ? 'here' : 'away'} className="vx-told">
          {!ready && (
            <div
              className="vx-connect"
              data-problem={(!!problem && problem !== SAY.waiting && !quiet) || undefined}
              data-late={joinsLate || undefined}
            >
              <p role="status">{!quiet && waitingForRoom}</p>
              {/* (the phone's page tries again by itself all the time, and one put out needs a new code: nothing to press) */}
              {problem && onRetry && !quiet && !byItself && (
                <button type="button" onClick={onRetry}>
                  Try now
                </button>
              )}
            </div>
          )}
          {notice && (
            <p
              role={micProblem ? 'alert' : 'status'}
              className="text-muted-foreground px-4 pb-2 text-center text-sm leading-5"
            >
              {notice}
            </p>
          )}
        </div>
        <div>
          {/* (in a first setup the start has not chosen yet what she thinks with: nothing is missing there) */}
          {hasSettings &&
            mind !== null &&
            !(mind?.state === 'setup' && !ready && window.vivStarts) && (
              <Tip text={mind?.detail ?? 'Choose a mind in Brain'}>
                <Link
                  className="vx-mind"
                  href={mind?.accounts ? '/settings#accounts' : '/settings#brain'}
                  prefetch={false}
                  data-state={mind?.state}
                >
                  {mind?.local && <Monitor size={13} strokeWidth={1.5} aria-hidden />}
                  <span>{mind?.label ?? 'Choose a mind'}</span>
                </Link>
              </Tip>
            )}
          <AgentControlBar
            toolbar={paired ? toolbar : desktopToolbar}
            variant="livekit"
            controls={controls}
            isChatOpen={isChatOpen}
            isConnected={session.isConnected}
            waiting={!ready}
            failed={failed}
            onCall={onCall}
            closed={problem === SAY.unpaired}
            busy={answers || stoppable}
            noteStill={noteStill}
            onStop={onStop}
            callMode={mode}
            modes={modes}
            onMode={onMode}
            onDeviceError={onDeviceError}
            onAsked={forget}
            onKept={setEarly}
            onDisconnect={session.end}
          />
        </div>
      </div>
    </section>
  );
}
