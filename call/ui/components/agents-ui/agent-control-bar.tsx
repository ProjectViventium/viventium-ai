'use client';

import {
  type ComponentProps,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import { usePathname } from 'next/navigation';
import { Track } from 'livekit-client';
import {
  ArrowUp,
  Loader,
  MessageSquareTextIcon,
  Paperclip,
  Phone,
  Settings2,
  Square,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { type MotionProps, motion } from 'motion/react';
import { useRemoteParticipants, useRoomContext } from '@livekit/components-react';
import { AgentDisconnectButton } from '@/components/agents-ui/agent-disconnect-button';
import { AgentTrackControl } from '@/components/agents-ui/agent-track-control';
import {
  AgentTrackToggle,
  agentTrackToggleVariants,
} from '@/components/agents-ui/agent-track-toggle';
import { AttachedFiles, MAX_FILE_BYTES, fileSize } from '@/components/app/attached-files';
import { useConversationDraft } from '@/components/app/conversation-draft';
import { HEARING_COMES, cannotHear, useHearing } from '@/components/app/mind-line';
import { Button } from '@/components/ui/button';
import { Toggle } from '@/components/ui/toggle';
import {
  type UseInputControlsProps,
  useInputControls,
  usePublishPermissions,
} from '@/hooks/agents-ui/use-agent-control-bar';
import { setSpeakerOff, useSpeakerOff } from '@/hooks/use-speaker';
import { type FirstWords, firstWords } from '@/lib/first-words';
import { endMenuVoice, menuVoice } from '@/lib/menu-voice';
import { meantOn, wishMicrophone } from '@/lib/microphone-wish';
import { MODES, tapMode } from '@/lib/mode-tap';
import {
  EARS_MS,
  type InlineDial,
  KEPT_MS,
  TOO_LATE,
  YOU_CAN_TALK,
  handOff,
  inlineCalls,
  nativeCall,
  noVoice,
  whenHere,
} from '@/lib/native-call';
import { useAway } from '@/lib/put-away';
import { cn } from '@/lib/shadcn/utils';
import { StartProblem } from '@/lib/start-call';

// Their phone's own bar (a narrow row): the same three modes, the third one short.
const PHONE_MODES = [
  ['talk', 'Talk'],
  ['wing', 'Quiet'],
  ['listen', 'Listen'],
] as const;

// A phone or tablet (a touch screen, even with a mouse or iPhone Mirroring's pointer on it): its keyboard comes up
// only when the user taps the box. On iPhone and iPad (WebKit's touch-callout) the box's text is 16px, so Safari does not
// zoom into the page when it is focused (seen on an iPhone).
const touchScreen = () => typeof navigator !== 'undefined' && navigator.maxTouchPoints > 0;

const LK_TOGGLE_VARIANT_1 = [
  'data-[state=off]:bg-accent data-[state=off]:hover:bg-foreground/10',
  'data-[state=off]:[&_~_button]:bg-accent data-[state=off]:[&_~_button]:hover:bg-foreground/10',
  'data-[state=off]:border-border data-[state=off]:hover:border-foreground/12',
  'data-[state=off]:[&_~_button]:border-border data-[state=off]:[&_~_button]:hover:border-foreground/12',
  'data-[state=off]:text-destructive data-[state=off]:hover:text-destructive data-[state=off]:focus:text-destructive',
  'data-[state=off]:focus-visible:ring-foreground/12 data-[state=off]:focus-visible:border-ring',
  'dark:data-[state=off]:[&_~_button]:bg-accent dark:data-[state=off]:[&_~_button]:hover:bg-foreground/10',
];

const LK_TOGGLE_VARIANT_2 = [
  'data-[state=off]:bg-accent data-[state=off]:hover:bg-foreground/10',
  'data-[state=off]:border-border data-[state=off]:hover:border-foreground/12',
  'data-[state=off]:focus-visible:border-ring data-[state=off]:focus-visible:ring-foreground/12',
  'data-[state=off]:text-foreground data-[state=off]:hover:text-foreground data-[state=off]:focus:text-foreground',
  'data-[state=on]:bg-blue-500/20 data-[state=on]:hover:bg-blue-500/30',
  'data-[state=on]:border-blue-700/10 data-[state=on]:text-blue-700 data-[state=on]:ring-blue-700/30',
  'data-[state=on]:focus-visible:border-blue-700/50',
  'dark:data-[state=on]:bg-blue-500/20 dark:data-[state=on]:text-blue-300',
];

const MOTION_PROPS: MotionProps = {
  variants: {
    hidden: {
      height: 0,
      opacity: 0,
    },
    visible: {
      height: 'auto',
      opacity: 1,
    },
  },
  initial: 'hidden',
  transition: {
    duration: 0.3,
    ease: 'easeOut',
  },
};

interface AgentChatInputProps {
  chatOpen: boolean;
  /** Viventium has not joined yet (a typed chat): what is sent stands in the conversation and goes to her when she is. */
  waiting?: boolean;
  /** This page can no longer reach their Mac by itself (its pairing was removed): nothing is sent from it. */
  closed?: boolean;
  /** She is thinking or answering: with nothing typed, the send button is Stop. */
  busy?: boolean;
  /** Stop her turn now. */
  onStop?: () => void;
  /** Files were dropped while the chat was closed: open it. */
  onWantOpen?: () => void;
  className?: string;
}

function AgentChatInput({
  chatOpen,
  waiting = false,
  closed = false,
  busy = false,
  onStop,
  onWantOpen,
  className,
}: AgentChatInputProps) {
  // The room stays mounted behind Settings. Only the visible conversation may take focus or files.
  const here = usePathname() === '/';
  const pickerRef = useRef<HTMLInputElement>(null);
  const { message, setMessage, files, setFiles, notice, setNotice, outbox, caret, inputRef } =
    useConversationDraft();
  const isDisabled = closed || (message.trim().length === 0 && files.length === 0);
  // While she thinks or answers and nothing is typed, the same button stops her (words typed meanwhile still send:
  // a new message takes her turn as before).
  const stops = busy && !!onStop && !waiting && message.trim().length === 0 && files.length === 0;
  // Only a deliberate tap may bring up the phone keyboard.
  useEffect(() => {
    if (!here) return;
    if (chatOpen && !touchScreen()) inputRef.current?.focus();
    const saved = caret.current;
    if (saved && document.activeElement === inputRef.current) {
      inputRef.current?.setSelectionRange(saved.start, saved.end);
    }
  }, [chatOpen, here, caret, inputRef]);

  // Typed while nothing has the cursor (lib/letters.ts): the end of their line, and whole lines from before this box was
  // drawn are sent. (Before the page is seen: a letter between the two would take the place of the kept ones.)
  useLayoutEffect(() => {
    if (!here) return;
    if (closed || !chatOpen) return window.vxBox?.(null);
    window.vxBox?.((typed) => {
      if (typed === ' ' && !inputRef.current?.value) return false; // (nothing begun: the page's own, it scrolls)
      const lines = typed.split('\n');
      const last = lines.pop() ?? '';
      for (const line of lines) if (line.trim()) outbox.add(line.trim(), []);
      setMessage((now) => now + last);
      inputRef.current?.focus();
      return true;
    });
    return () => window.vxBox?.();
  }, [here, closed, chatOpen, outbox, setMessage, inputRef]);

  const add = useCallback(
    (picked: Iterable<File> | ArrayLike<File>) => {
      const fits: File[] = [];
      const over: string[] = [];
      for (const file of Array.from(picked)) {
        if (file.size > MAX_FILE_BYTES) over.push(file.name);
        else fits.push(file);
      }
      if (fits.length) setFiles((now) => [...now, ...fits]);
      setNotice(
        over.length ? `${over.join(', ')}: over the ${fileSize(MAX_FILE_BYTES)} chat limit.` : ''
      );
    },
    [setFiles, setNotice]
  );

  // Drop files anywhere on the page: they join the next message (and the chat opens).
  useEffect(() => {
    if (!here) return;
    const carriesFiles = (event: DragEvent) =>
      Array.from(event.dataTransfer?.types ?? []).includes('Files');
    const over = (event: DragEvent) => {
      if (carriesFiles(event)) event.preventDefault();
    };
    const drop = (event: DragEvent) => {
      if (!carriesFiles(event)) return;
      event.preventDefault();
      if (!event.dataTransfer?.files.length) return;
      add(event.dataTransfer.files);
      onWantOpen?.();
      if (!touchScreen()) inputRef.current?.focus();
    };
    window.addEventListener('dragover', over);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragover', over);
      window.removeEventListener('drop', drop);
    };
  }, [add, here, onWantOpen, inputRef]);

  const handleSend = () => {
    if (isDisabled) return;
    setNotice('');
    outbox.add(message.trim(), files);
    setMessage('');
    setFiles([]);
    caret.current = null;
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSend();
    }
  };

  useEffect(() => {
    if (!here) return;
    if (chatOpen || touchScreen()) return;
    // when not disabled refocus on input
    inputRef.current?.focus();
  }, [chatOpen, here, inputRef]);

  return (
    <div className={cn('vx-draft flex min-w-0 grow flex-col gap-2 text-sm', className)}>
      <AttachedFiles
        files={files}
        onRemove={(index) => setFiles((now) => now.filter((_, n) => n !== index))}
        onClear={() => setFiles([])}
      />
      {notice && (
        <p role="status" className="text-muted-foreground px-1 text-xs">
          {notice}
        </p>
      )}
      <div className="flex grow items-end gap-2 rounded-md">
        <input
          ref={pickerRef}
          type="file"
          multiple
          hidden
          aria-hidden
          tabIndex={-1}
          onChange={(e) => {
            if (e.target.files) add(e.target.files);
            e.target.value = ''; // (the same file can be chosen again)
          }}
        />
        <Button
          size="icon"
          type="button"
          variant="ghost"
          disabled={!chatOpen}
          aria-label="Attach files"
          title="Attach files (or drop them anywhere)"
          onClick={() => pickerRef.current?.click()}
          className="self-end disabled:cursor-not-allowed"
        >
          <Paperclip />
        </Button>
        <textarea
          ref={inputRef}
          aria-label="What’s on your mind?"
          value={message}
          disabled={!chatOpen}
          placeholder="What’s on your mind?"
          onKeyDown={handleKeyDown}
          onSelect={(e) => {
            const { selectionStart, selectionEnd } = e.currentTarget;
            caret.current = { start: selectionStart, end: selectionEnd };
          }}
          onChange={(e) => setMessage(e.target.value)}
          onPaste={(e) => {
            if (!e.clipboardData.files.length) return;
            e.preventDefault(); // (a pasted screenshot or file joins the message as a file)
            add(e.clipboardData.files);
          }}
          className="field-sizing-content max-h-16 min-h-8 flex-1 resize-none [scrollbar-width:thin] py-2 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 supports-[-webkit-touch-callout:none]:text-base"
        />
        {stops ? (
          <Button
            size="icon"
            type="button"
            variant="default"
            title="Stop"
            aria-label="Stop"
            onClick={onStop}
            className="self-end"
          >
            <Square className="fill-current" />
          </Button>
        ) : (
          <Button
            size="icon"
            type="button"
            disabled={isDisabled}
            variant={isDisabled ? 'secondary' : 'default'}
            title="Send"
            aria-label="Send"
            onClick={handleSend}
            className="self-end disabled:cursor-not-allowed"
          >
            <ArrowUp />
          </Button>
        )}
      </div>
    </div>
  );
}

/** Configuration for which controls to display in the AgentControlBar. */
export interface AgentControlBarControls {
  /**
   * Whether to show the leave/disconnect button.
   *
   * @defaultValue true
   */
  leave?: boolean;
  /**
   * Whether to show the camera toggle control.
   *
   * @defaultValue true (if camera publish permission is granted)
   */
  camera?: boolean;
  /**
   * Whether to show the microphone toggle control.
   *
   * @defaultValue true (if microphone publish permission is granted)
   */
  microphone?: boolean;
  /**
   * Whether to show the screen share toggle control.
   *
   * @defaultValue true (if screen share publish permission is granted)
   */
  screenShare?: boolean;
  /**
   * Whether to show the chat toggle control.
   *
   * @defaultValue true (if data publish permission is granted)
   */
  chat?: boolean;
}

export interface AgentControlBarProps extends UseInputControlsProps {
  /**
   * The visual style of the control bar.
   *
   * @default 'default'
   */
  variant?: 'default' | 'outline' | 'livekit';
  /**
   * This takes an object with the following keys: `leave`, `microphone`, `screenShare`, `camera`,
   * `chat`. Each key maps to a boolean value that determines whether the control is displayed.
   *
   * @default
   * {
   *   leave: true,
   *   microphone: true,
   *   screenShare: true,
   *   camera: true,
   *   chat: true,
   * }
   */
  controls?: AgentControlBarControls;
  /**
   * Whether to save user choices.
   *
   * @default true
   */
  saveUserChoices?: boolean;
  /**
   * Whether the agent is connected to a session.
   *
   * @default false
   */
  isConnected?: boolean;
  /**
   * Whether the chat input interface is open.
   *
   * @default false
   */
  isChatOpen?: boolean;
  /** The conversation header hosts the live controls. Null while the header mounts. */
  toolbar?: HTMLElement | null;
  /** Viventium has not joined the chat yet: the text box waits (a typed chat). */
  waiting?: boolean;
  /** This page can no longer reach their Mac by itself: nothing is sent from it. */
  closed?: boolean;
  /** She is thinking or answering: the chat's send button is Stop while nothing is typed. */
  busy?: boolean;
  /**
   * What the leave button says (a typed chat is not a call).
   *
   * @default 'End call'
   */
  leaveLabel?: string;
  /** The callback for when the user disconnects. */
  onDisconnect?: () => void;
  /** The callback for when the chat is opened or closed. */
  onIsChatOpenChange?: (open: boolean) => void;
  /** The callback for when a device error occurs. */
  onDeviceError?: (error: { source: Track.Source; error: Error }) => void;
  /** Voice was asked for: what an earlier try could not do is over. */
  onAsked?: () => void;
  /** How she is on the call now (Talk, Quiet, Listen): handed to their phone's app with the call. */
  callMode?: string;
  /** Her voice modes as her settings name them (their hints). */
  modes?: ReadonlyArray<{ id: string; hint: string }>;
  /** A tap on a mode in the top bar chooses it (shown, told to her agent, saved): lib/mode-tap.ts. */
  onMode?: (id: string) => void;
}

/**
 * A control bar specifically designed for voice assistant interfaces. Provides controls for
 * microphone, camera, screen share, chat, and disconnect. Includes an expandable chat input for
 * text-based interaction with the agent.
 *
 * @example
 *
 * ```tsx
 * <AgentControlBar
 *   variant="livekit"
 *   isConnected={true}
 *   onDisconnect={() => handleDisconnect()}
 *   controls={{
 *     microphone: true,
 *     camera: true,
 *     screenShare: false,
 *     chat: true,
 *     leave: true,
 *   }}
 * />;
 * ```
 *
 * @extends ComponentProps<'div'>
 */
export function AgentControlBar({
  toolbar,
  variant = 'default',
  controls,
  isChatOpen = false,
  isConnected = false,
  waiting = false,
  closed = false,
  busy = false,
  leaveLabel = 'End call',
  saveUserChoices = true,
  onDisconnect,
  onDeviceError,
  onAsked,
  onIsChatOpenChange,
  callMode = 'talk',
  modes,
  onMode,
  className,
  ...props
}: AgentControlBarProps & ComponentProps<'div'>) {
  const room = useRoomContext();
  // Stop: her turn ends now (her agent's "viv.stop": LiveKit's own interrupt of what she is thinking or saying).
  const stop = useCallback(() => {
    room.localParticipant.sendText('stop', { topic: 'viv.stop' }).catch(() => undefined);
  }, [room]);
  const speakerOff = useSpeakerOff();
  const publishPermissions = usePublishPermissions();
  const [isChatOpenUncontrolled, setIsChatOpenUncontrolled] = useState(isChatOpen);
  const {
    microphoneTrack,
    cameraToggle,
    microphoneToggle,
    screenShareToggle,
    handleAudioDeviceChange,
    handleVideoDeviceChange,
    handleMicrophoneDeviceSelectError,
    handleCameraDeviceSelectError,
  } = useInputControls({ onDeviceError, saveUserChoices });
  // In their phone's app, the microphone hands the call to the app (lib/native-call.ts); in a browser, as before.
  const hearing = useHearing();
  const bridge = useMemo(() => nativeCall(), []);
  const [dial, setDial] = useState<InlineDial | null>(null);
  const inline = useMemo(
    () => (bridge && window.vivInlineVoice === true ? inlineCalls(bridge, room, setDial) : null),
    [bridge, room]
  );
  useEffect(() => {
    if (!inline) return;
    const hidden = () => {
      if (document.hidden) inline.cancel();
    };
    window.addEventListener('vivCallActive', inline.reset);
    document.addEventListener('visibilitychange', hidden);
    return () => {
      window.removeEventListener('vivCallActive', inline.reset);
      document.removeEventListener('visibilitychange', hidden);
      inline.reset();
    };
  }, [inline]);
  const startInline = useCallback(
    async (mode: InlineDial['mode'], left?: number) => {
      onAsked?.();
      const why = await inline?.select(mode, left);
      if (why) onDeviceError?.({ source: Track.Source.Microphone, error: new StartProblem(why) });
    },
    [inline, onDeviceError, onAsked]
  );
  useEffect(() => {
    if (!inline) return;
    // (tapped on the app's own bar while this page was still on its way: ios/Light/Sources/Shell.swift)
    const tapped = () => {
      const tap = window.vivTapped;
      const mode = PHONE_MODES.find(([id]) => id === tap?.mode)?.[0];
      delete window.vivTapped;
      if (mode) void startInline(mode, tap?.left);
    };
    tapped();
    window.addEventListener('vivTapped', tapped);
    return () => window.removeEventListener('vivTapped', tapped);
  }, [inline, startInline]);
  const [dialing, setDialing] = useState(false);
  // A tap while the page still joins, or her ears still load, is kept and starts by itself (lib/native-call.ts whenHere);
  // what they say meanwhile is kept too (words, below), and a tap on the lit mode takes it back. Read at that moment,
  // never at the tap.
  const now = useRef({ here: false, hearing, mode: callMode });
  useEffect(() => {
    now.current = { here: !waiting && !hearing, hearing: waiting ? '' : hearing, mode: callMode };
  }, [waiting, hearing, callMode]);
  const kept = useRef<AbortController | null>(null);
  const until = useRef(0); // (20 s from the last tap on the bar; longer while her ears are on their way, or what they say is kept)
  const early = useRef(false); // (a tap ended before her ears were there)
  const told = useRef(0); // (the line that says they are there now goes by itself)
  const [coming, setComing] = useState(false); // (on its way: the mode is lit at the tap, with the small turning mark)
  // Her voice in this Mac's menu bar has the microphone: lit here too, and turned off here (lib/menu-voice.ts).
  const others = useRemoteParticipants({ room });
  const menu = menuVoice(room.localParticipant.identity, others);
  const there = useRef(menu);
  useEffect(() => {
    there.current = menu;
  });
  const on = microphoneToggle.enabled || coming || !!menu;
  const onItsWay = coming || (!!menu && !menu.hears);
  // Their first words in Talk or Listen wait in this page's memory until she is here (lib/first-words.ts); in Quiet, and
  // once the tap is over, nothing is kept. (In their phone's app the microphone is the app's own.)
  const words = useRef<FirstWords | null>(null);
  const keeps = coming && !bridge && callMode !== 'wing';
  // (another microphone picked meanwhile begins the take anew with that one: LiveKit moves only a microphone it has
  // published. Only their own pick does: LiveKit also chooses anew by itself whenever this Mac's list of devices moves, as
  // when headphones open their microphone, and what was said until then stays)
  const [picks, setPicks] = useState(0);
  const handleMicrophonePicked = useCallback(
    (id: string) => {
      handleAudioDeviceChange(id);
      setPicks((n) => n + 1);
    },
    [handleAudioDeviceChange]
  );
  useEffect(() => {
    if (!keeps || now.current.here || !kept.current) return;
    const mine = (words.current = firstWords(room.localParticipant));
    return () => {
      if (words.current !== mine) return; // (on its way to her)
      words.current = null;
      mine.drop();
    };
  }, [keeps, room, picks]);
  useEffect(() => {
    const drop = () => {
      kept.current?.abort();
      kept.current = null;
      setComing(false);
    };
    const hidden = () => {
      if (document.hidden && kept.current) drop();
    };
    if (bridge) document.addEventListener('visibilitychange', hidden);
    return () => {
      document.removeEventListener('visibilitychange', hidden);
      kept.current?.abort();
    };
  }, [bridge]);
  const deaf = cannotHear(hearing);
  const away = useAway();
  useEffect(() => {
    // (she cannot hear here, and the status line says so; or his window is closed: the tap is over)
    if ((!deaf && !away) || !kept.current) return;
    kept.current.abort();
    kept.current = null;
    setComing(false);
  }, [deaf, away]);
  useEffect(() => {
    if (hearing || waiting || !early.current) return;
    early.current = false;
    onDeviceError?.({
      source: Track.Source.Microphone,
      error: new StartProblem(YOU_CAN_TALK),
    });
    told.current = window.setTimeout(() => onAsked?.(), 10_000);
  }, [hearing, waiting, onDeviceError, onAsked]);
  useEffect(() => () => window.clearTimeout(told.current), []);
  const toggleMicrophone = useCallback(
    async (on: boolean) => {
      if (!on && meantOn(room.localParticipant)) return; // (it was on its way as Talk lit by itself)
      if (on && deaf) return;
      wishMicrophone(room.localParticipant, on); // (the last choice wins over a start in flight)
      const waited = kept.current;
      waited?.abort();
      kept.current = null;
      early.current = false;
      window.clearTimeout(told.current);
      if (!on) {
        setComing(false);
        if (there.current) await endMenuVoice(room, there.current).catch(() => undefined);
        return waited ? undefined : microphoneToggle.toggle(false);
      }
      setComing(true);
      onAsked?.();
      if (!now.current.here) {
        const mine = (kept.current = new AbortController());
        const tapped = Date.now();
        until.current = tapped + KEPT_MS;
        const came = await whenHere(
          () => now.current.here,
          mine.signal,
          () => {
            if (words.current?.open() || now.current.hearing === HEARING_COMES)
              until.current = Math.max(until.current, tapped + EARS_MS);
            return until.current;
          }
        );
        if (kept.current !== mine) return;
        // (tapped before she was in the room: she hears the mode before the microphone opens)
        const voice = came && !noVoice(room);
        if (voice)
          await room.localParticipant
            .sendText(now.current.mode, { topic: 'viv.mode' })
            .catch(() => undefined);
        const said = words.current;
        words.current = null;
        if (voice) await said?.send(mine.signal);
        else said?.drop();
        if (kept.current !== mine) return; // (taken back)
        kept.current = null;
        if (!voice) {
          setComing(false);
          // (still loading her hearing: the status line says so already, and says too when it is there)
          early.current = !came && now.current.hearing === HEARING_COMES;
          if (!came && !now.current.hearing)
            onDeviceError?.({
              source: Track.Source.Microphone,
              error: new StartProblem(TOO_LATE),
            });
          return;
        }
      }
      if (!bridge) return microphoneToggle.toggle(true).finally(() => setComing(false));
      setComing(false);
      const page = { room: room.name, identity: room.localParticipant.identity };
      if (window.vivCallActive) return;
      setDialing(true);
      try {
        const why = await handOff(bridge, page, now.current.mode);
        if (why) onDeviceError?.({ source: Track.Source.Microphone, error: new StartProblem(why) });
      } finally {
        setDialing(false);
      }
    },
    [bridge, microphoneToggle, room, onDeviceError, onAsked, deaf]
  );

  const openChat = useCallback(() => {
    if (!onIsChatOpenChange) setIsChatOpenUncontrolled(true);
    else onIsChatOpenChange(true);
  }, [onIsChatOpenChange]);

  const visibleControls = {
    leave: controls?.leave ?? true,
    microphone: controls?.microphone ?? publishPermissions.microphone,
    screenShare: controls?.screenShare ?? publishPermissions.screenShare,
    camera: controls?.camera ?? publishPermissions.camera,
    chat: controls?.chat ?? publishPermissions.data,
  };

  const isEmpty = Object.values(visibleControls).every((value) => !value);

  if (isEmpty && !isChatOpen && !isChatOpenUncontrolled) {
    console.warn('AgentControlBar: `visibleControls` contains only false values.');
    return null;
  }

  const actions = (
    <div className="vx-call-controls flex items-center gap-1">
      {/* Mode: Talk, Quiet, Listen, as in the menu bar. A tap turns her voice on in it, another changes it, the lit one
          turns it off (lib/mode-tap.ts). Their phone's app has its own buttons below. */}
      {visibleControls.microphone && !bridge && onMode && (
        <div className="vx-mode" role="group" aria-label="Mode">
          <span aria-hidden>Mode</span>
          <div className="vx-mode-choices">
            {MODES.map(([id, label]) => (
              <button
                key={id}
                type="button"
                aria-pressed={on && id === callMode}
                aria-busy={onItsWay && id === callMode}
                title={modes?.find((m) => m.id === id)?.hint}
                disabled={microphoneToggle.pending || (deaf && !microphoneToggle.enabled && !menu)}
                onClick={() =>
                  void tapMode(on, callMode, id, {
                    choose: (mode) => {
                      until.current = Date.now() + KEPT_MS;
                      onMode(mode);
                    },
                    microphone: toggleMicrophone,
                  })
                }
              >
                {onItsWay && id === callMode && (
                  <Loader aria-hidden className="motion-safe:animate-spin" />
                )}
                {label}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="vx-input-devices flex gap-1">
        {visibleControls.microphone && inline && (
          <div className="vx-phone-modes" role="group" aria-label="Start a voice call">
            {PHONE_MODES.map(([mode, label]) => {
              const pending = dial?.mode === mode;
              return (
                <button
                  key={mode}
                  type="button"
                  aria-label={
                    pending ? (dial.posted ? `Connecting ${label}` : `Cancel ${label}`) : label
                  }
                  aria-busy={pending}
                  disabled={dial?.posted}
                  onPointerDown={(event) => {
                    // Keep the typing caret and software keyboard when voice starts.
                    if (document.activeElement instanceof HTMLTextAreaElement)
                      event.preventDefault();
                  }}
                  onMouseDown={(event) => {
                    if (document.activeElement instanceof HTMLTextAreaElement)
                      event.preventDefault();
                  }}
                  onClick={() => void startInline(mode)}
                >
                  {pending && <Loader aria-hidden className="motion-safe:animate-spin" />}
                  {label}
                </button>
              );
            })}
          </div>
        )}
        {visibleControls.microphone && bridge && !inline && (
          <button
            type="button"
            aria-label={dialing ? 'Connecting…' : coming ? 'Cancel voice call' : 'Voice call'}
            className="vx-phone-start"
            disabled={dialing || deaf}
            onClick={() => void toggleMicrophone(!coming)}
          >
            <Phone aria-hidden size={17} strokeWidth={2} />
            <span>{dialing || coming ? 'Connecting…' : 'Voice call'}</span>
          </button>
        )}
        {/* Toggle Microphone */}
        {visibleControls.microphone && !bridge && (
          <AgentTrackControl
            variant={variant === 'outline' ? 'outline' : 'default'}
            kind="audioinput"
            aria-label="Toggle microphone"
            source={Track.Source.Microphone}
            pressed={on}
            pending={onItsWay && !microphoneToggle.enabled}
            disabled={microphoneToggle.pending || (deaf && !microphoneToggle.enabled && !menu)}
            audioTrack={microphoneTrack}
            onPressedChange={toggleMicrophone}
            onActiveDeviceChange={handleMicrophonePicked}
            onMediaDeviceError={handleMicrophoneDeviceSelectError}
            className={cn(
              variant === 'livekit' && [
                LK_TOGGLE_VARIANT_1,
                'rounded-full [&_button:first-child]:rounded-l-full [&_button:last-child]:rounded-r-full',
              ]
            )}
          />
        )}

        {/* Toggle Camera */}
        {visibleControls.camera && (
          <AgentTrackControl
            variant={variant === 'outline' ? 'outline' : 'default'}
            kind="videoinput"
            aria-label="Toggle camera"
            source={Track.Source.Camera}
            pressed={cameraToggle.enabled}
            pending={cameraToggle.pending}
            disabled={cameraToggle.pending}
            onPressedChange={cameraToggle.toggle}
            onMediaDeviceError={handleCameraDeviceSelectError}
            onActiveDeviceChange={handleVideoDeviceChange}
            className={cn(
              variant === 'livekit' && [
                LK_TOGGLE_VARIANT_1,
                'rounded-full [&_button:first-child]:rounded-l-full [&_button:last-child]:rounded-r-full',
              ]
            )}
          />
        )}

        {/* Toggle Screen Share */}
        {visibleControls.screenShare && (
          <AgentTrackToggle
            variant={variant === 'outline' ? 'outline' : 'default'}
            aria-label="Toggle screen share"
            source={Track.Source.ScreenShare}
            pressed={screenShareToggle.enabled}
            disabled={screenShareToggle.pending}
            onPressedChange={screenShareToggle.toggle}
            className={cn(variant === 'livekit' && [LK_TOGGLE_VARIANT_2, 'rounded-full'])}
          />
        )}

        {/* Toggle Transcript */}
        {visibleControls.chat && (
          <Toggle
            variant={variant === 'outline' ? 'outline' : 'default'}
            pressed={isChatOpen || isChatOpenUncontrolled}
            aria-label="Toggle transcript"
            onPressedChange={(state) => {
              if (!onIsChatOpenChange) setIsChatOpenUncontrolled(state);
              else onIsChatOpenChange(state);
            }}
            className={agentTrackToggleVariants({
              variant: variant === 'outline' ? 'outline' : 'default',
              className: cn(variant === 'livekit' && [LK_TOGGLE_VARIANT_2, 'rounded-full']),
            })}
          >
            <MessageSquareTextIcon />
          </Toggle>
        )}
      </div>

      {/* Sound on this device. Muting playback leaves speech recognition and the transcript alone. */}
      {visibleControls.microphone && (
        <Toggle
          variant={variant === 'outline' ? 'outline' : 'default'}
          pressed={!speakerOff}
          aria-label={speakerOff ? "Turn Viventium AI's sound on" : "Turn Viventium AI's sound off"}
          title={
            speakerOff
              ? "Viventium AI's sound is off here. Its words are in the transcript."
              : "Viventium AI's sound"
          }
          onPressedChange={(on) => {
            setSpeakerOff(!on);
            if (!on && !(isChatOpen || isChatOpenUncontrolled)) {
              if (!onIsChatOpenChange) setIsChatOpenUncontrolled(true);
              else onIsChatOpenChange(true);
            }
          }}
          className={agentTrackToggleVariants({
            variant: variant === 'outline' ? 'outline' : 'default',
            className: cn(variant === 'livekit' && [LK_TOGGLE_VARIANT_1, 'rounded-full']),
          })}
        >
          {speakerOff ? <VolumeX /> : <Volume2 />}
        </Toggle>
      )}
      {bridge && typeof window.vivPhoneSettings === 'function' && (
        <button
          type="button"
          className="vx-phone-settings inline-flex items-center justify-center rounded-full"
          aria-label={inline ? 'Settings' : 'iPhone settings'}
          onClick={() => {
            inline?.cancel();
            window.vivPhoneSettings?.();
          }}
        >
          <Settings2 aria-hidden size={20} />
        </button>
      )}
      {/* Disconnect */}
      {visibleControls.leave && (
        <AgentDisconnectButton
          onClick={onDisconnect}
          disabled={!isConnected}
          className={cn(
            variant === 'livekit' &&
              'bg-destructive/10 dark:bg-destructive/10 text-destructive hover:bg-destructive/20 dark:hover:bg-destructive/20 focus:bg-destructive/20 focus-visible:ring-destructive/20 dark:focus-visible:ring-destructive/4 rounded-full font-mono text-xs font-bold tracking-wider'
          )}
        >
          <span className="hidden uppercase md:inline">{leaveLabel}</span>
          <span className="inline uppercase md:hidden">End</span>
        </AgentDisconnectButton>
      )}
    </div>
  );

  return (
    <div
      aria-label="Message composer"
      className={cn(
        'vx-composer bg-background border-input/50 dark:border-muted flex flex-col border p-3 drop-shadow-md/3',
        variant === 'livekit' ? 'rounded-[31px]' : 'rounded-lg',
        className
      )}
      {...props}
    >
      <motion.div
        {...MOTION_PROPS}
        inert={!(isChatOpen || isChatOpenUncontrolled)}
        animate={isChatOpen || isChatOpenUncontrolled ? 'visible' : 'hidden'}
        className="flex w-full items-start overflow-hidden"
      >
        <AgentChatInput
          chatOpen={isChatOpen || isChatOpenUncontrolled}
          waiting={waiting}
          closed={closed}
          busy={busy}
          onStop={stop}
          onWantOpen={openChat}
          className={cn(variant === 'livekit' && '[&_button]:rounded-full')}
        />
      </motion.div>

      {toolbar ? createPortal(actions, toolbar) : toolbar === undefined && actions}
    </div>
  );
}
