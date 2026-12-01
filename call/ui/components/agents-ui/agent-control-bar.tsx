'use client';

import { type ComponentProps, useCallback, useEffect, useRef, useState } from 'react';
import { Track } from 'livekit-client';
import {
  Loader,
  MessageSquareTextIcon,
  Paperclip,
  SendHorizontal,
  Settings,
  Square,
  Volume2,
  VolumeX,
} from 'lucide-react';
import { type MotionProps, motion } from 'motion/react';
import { useChat, useRoomContext } from '@livekit/components-react';
import { AgentDisconnectButton } from '@/components/agents-ui/agent-disconnect-button';
import { AgentTrackControl } from '@/components/agents-ui/agent-track-control';
import {
  AgentTrackToggle,
  agentTrackToggleVariants,
} from '@/components/agents-ui/agent-track-toggle';
import { AttachedFiles, MAX_FILE_BYTES, fileSize } from '@/components/app/attached-files';
import { Button } from '@/components/ui/button';
import { Toggle } from '@/components/ui/toggle';
import {
  type UseInputControlsProps,
  useInputControls,
  usePublishPermissions,
} from '@/hooks/agents-ui/use-agent-control-bar';
import { setSpeakerOff, useSpeakerOff } from '@/hooks/use-speaker';
import { cn } from '@/lib/shadcn/utils';

// A phone or tablet (a touch screen, even with a mouse or iPhone Mirroring's pointer on it): its keyboard comes up
// only when he taps the box. On iPhone and iPad (WebKit's touch-callout) the box's text is 16px, so Safari does not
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
      marginBottom: 0,
    },
    visible: {
      height: 'auto',
      opacity: 1,
      marginBottom: 12,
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
  /** Viventium has not joined yet (a typed chat): nothing can be sent to nobody, and the box says it waits. */
  waiting?: boolean;
  /** She is thinking or answering: with nothing typed, the send button is Stop. */
  busy?: boolean;
  /** Stop her turn now. */
  onStop?: () => void;
  onSend?: (
    message: string,
    files: File[],
    onProgress: (part: number) => void
  ) => Promise<void> | void;
  /** Files were dropped while the chat was closed: open it. */
  onWantOpen?: () => void;
  className?: string;
}

function AgentChatInput({
  chatOpen,
  waiting = false,
  busy = false,
  onStop,
  onSend = async () => {},
  onWantOpen,
  className,
}: AgentChatInputProps) {
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const pickerRef = useRef<HTMLInputElement>(null);
  const [isSending, setIsSending] = useState(false);
  const [message, setMessage] = useState<string>('');
  // Files to send with the next message (attach, drop anywhere on the page, or paste), each removable before it goes
  const [files, setFiles] = useState<File[]>([]);
  const [notice, setNotice] = useState('');
  const [sent, setSent] = useState(0);
  const isDisabled = waiting || isSending || (message.trim().length === 0 && files.length === 0);
  // While she thinks or answers and nothing is typed, the same button stops her (words typed meanwhile still send:
  // a new message takes her turn as before).
  const stops =
    busy && !!onStop && !waiting && !isSending && message.trim().length === 0 && files.length === 0;
  // Ready once Viventium has joined: the box is where you type, at once (on a computer; never by itself on a
  // phone: there the keyboard would come up over her as each call ends, and Safari zooms into the page).
  useEffect(() => {
    if (!waiting && chatOpen && !touchScreen()) inputRef.current?.focus();
  }, [waiting, chatOpen]);

  const add = useCallback((picked: Iterable<File> | ArrayLike<File>) => {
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
  }, []);

  // Drop files anywhere on the page: they join the next message (and the chat opens).
  useEffect(() => {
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
      inputRef.current?.focus();
    };
    window.addEventListener('dragover', over);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragover', over);
      window.removeEventListener('drop', drop);
    };
  }, [add, onWantOpen]);

  const handleSend = async () => {
    if (isDisabled) {
      return;
    }

    try {
      setIsSending(true);
      setNotice('');
      setSent(0);
      await onSend(message.trim(), files, setSent);
      setMessage('');
      setFiles([]);
    } catch (error) {
      console.error(error);
      setNotice('Not sent. Try again.'); // (the words and files stay, ready to send again)
    } finally {
      setIsSending(false);
    }
  };

  const handleKeyDown = async (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  const handleButtonClick = async () => {
    if (isDisabled) return;
    await handleSend();
  };

  useEffect(() => {
    if (chatOpen || touchScreen()) return;
    // when not disabled refocus on input
    inputRef.current?.focus();
  }, [chatOpen]);

  return (
    <div className={cn('mb-3 flex grow flex-col gap-2 pl-1 text-sm', className)}>
      <AttachedFiles
        files={files}
        onRemove={
          isSending ? undefined : (index) => setFiles((now) => now.filter((_, n) => n !== index))
        }
        onClear={isSending ? undefined : () => setFiles([])}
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
          disabled={!chatOpen || isSending || waiting}
          aria-label="Attach files"
          title="Attach files (or drop them anywhere)"
          onClick={() => pickerRef.current?.click()}
          className="self-end disabled:cursor-not-allowed"
        >
          <Paperclip />
        </Button>
        <textarea
          ref={inputRef}
          value={message}
          disabled={!chatOpen || isSending || waiting}
          placeholder={waiting ? 'One moment...' : 'Type something...'}
          onKeyDown={handleKeyDown}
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
            title={
              isSending
                ? files.length
                  ? `Sending… ${Math.round(sent * 100)}%`
                  : 'Sending...'
                : 'Send'
            }
            aria-label="Send"
            onClick={handleButtonClick}
            className="self-end disabled:cursor-not-allowed"
          >
            {isSending ? <Loader className="animate-spin" /> : <SendHorizontal />}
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
  /** Viventium has not joined the chat yet: the text box waits (a typed chat). */
  waiting?: boolean;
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
  variant = 'default',
  controls,
  isChatOpen = false,
  isConnected = false,
  waiting = false,
  busy = false,
  leaveLabel = 'End call',
  saveUserChoices = true,
  onDisconnect,
  onDeviceError,
  onIsChatOpenChange,
  className,
  ...props
}: AgentControlBarProps & ComponentProps<'div'>) {
  const { send } = useChat();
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

  // Words and files go as one chat message: LiveKit's own attachments (each file a byte stream the message names),
  // which her agent keeps whole and reads (core/attachments.py).
  const handleSendMessage = async (
    message: string,
    files: File[],
    onProgress: (part: number) => void
  ) => {
    await send(message, files.length ? { attachments: files, onProgress } : undefined);
  };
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

  return (
    <div
      aria-label="Voice assistant controls"
      className={cn(
        'bg-background border-input/50 dark:border-muted flex flex-col border p-3 drop-shadow-md/3',
        variant === 'livekit' ? 'rounded-[31px]' : 'rounded-lg',
        className
      )}
      {...props}
    >
      <motion.div
        {...MOTION_PROPS}
        inert={!(isChatOpen || isChatOpenUncontrolled)}
        animate={isChatOpen || isChatOpenUncontrolled ? 'visible' : 'hidden'}
        className="border-input/50 flex w-full items-start overflow-hidden border-b"
      >
        <AgentChatInput
          chatOpen={isChatOpen || isChatOpenUncontrolled}
          waiting={waiting}
          busy={busy}
          onStop={stop}
          onSend={handleSendMessage}
          onWantOpen={openChat}
          className={cn(variant === 'livekit' && '[&_button]:rounded-full')}
        />
      </motion.div>

      <div className="flex gap-1">
        <div className="flex grow gap-1">
          {/* Toggle Microphone */}
          {visibleControls.microphone && (
            <AgentTrackControl
              variant={variant === 'outline' ? 'outline' : 'default'}
              kind="audioinput"
              aria-label="Toggle microphone"
              source={Track.Source.Microphone}
              pressed={microphoneToggle.enabled}
              disabled={microphoneToggle.pending}
              audioTrack={microphoneTrack}
              onPressedChange={microphoneToggle.toggle}
              onActiveDeviceChange={handleAudioDeviceChange}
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

        {/* Her sound on this device (off: she still hears you; her words are in the transcript), and the settings,
            in their own tab so the call goes on */}
        {visibleControls.microphone && (
          <Toggle
            variant={variant === 'outline' ? 'outline' : 'default'}
            pressed={!speakerOff}
            aria-label={speakerOff ? "Turn Viventium's sound on" : "Turn Viventium's sound off"}
            title={
              speakerOff
                ? "Viventium's sound is off here. Its words are in the transcript."
                : "Viventium's sound"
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
        <Button
          asChild
          variant="ghost"
          size="icon"
          className={cn(
            'size-9 shrink-0',
            variant === 'livekit' && 'bg-accent hover:bg-foreground/10 rounded-full'
          )}
        >
          <a href="/settings" target="viventium-settings" aria-label="Settings" title="Settings">
            <Settings />
          </a>
        </Button>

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
    </div>
  );
}
