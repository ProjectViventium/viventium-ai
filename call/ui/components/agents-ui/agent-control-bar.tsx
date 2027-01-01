'use client';

import {
  type ComponentProps,
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import { usePathname } from 'next/navigation';
import { ConnectionState, type LocalAudioTrack, RpcError, Track } from 'livekit-client';
import {
  ArrowUp,
  Check,
  Loader,
  MessageSquareTextIcon,
  Paperclip,
  Phone,
  Settings2,
  Square,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { type MotionProps, motion } from 'motion/react';
import { useRemoteParticipants, useRoomContext } from '@livekit/components-react';
import { AgentDisconnectButton } from '@/components/agents-ui/agent-disconnect-button';
import { AgentTrackControl, microphoneName } from '@/components/agents-ui/agent-track-control';
import {
  AgentTrackToggle,
  agentTrackToggleVariants,
} from '@/components/agents-ui/agent-track-toggle';
import { AttachedFiles, MAX_FILE_BYTES, fileSize } from '@/components/app/attached-files';
import {
  placeCaret,
  stopHer,
  useConversationDraft,
  useDraftText,
} from '@/components/app/conversation-draft';
import { Expressions } from '@/components/app/expressions';
import { editPeer } from '@/components/app/file-link';
import type { FirstGif } from '@/components/app/gif-picker';
import { HEARING_COMES, cannotHear, useHearing } from '@/components/app/mind-line';
import { NoteButton } from '@/components/app/note-button';
import { useWordMenu } from '@/components/app/use-word-menu';
import { Button } from '@/components/ui/button';
import { Toggle } from '@/components/ui/toggle';
import { Tip } from '@/components/ui/tooltip';
import {
  type UseInputControlsProps,
  useInputControls,
  usePublishPermissions,
} from '@/hooks/agents-ui/use-agent-control-bar';
import { setSpeakerOff, useSpeakerOff } from '@/hooks/use-speaker';
import { HELLO_ASKED, HELLO_MS, HELLO_OVER, HELLO_SAID_MS, helloOver } from '@/lib/first-hello';
import { type FirstWords, appLetsGo, firstWords, pressTalk } from '@/lib/first-words';
import { gifCommand } from '@/lib/gif-search';
import { endMenuVoice, menuVoice } from '@/lib/menu-voice';
import { cameOnByItself, meantOn, pressing, wishMicrophone, wishedOn } from '@/lib/microphone-wish';
import { MODES, tapMode } from '@/lib/mode-tap';
import {
  type InlineDial,
  KEPT_MS,
  START_MS,
  TOO_LATE,
  YOU_CAN_TALK,
  handOff,
  inlineCalls,
  nativeCall,
  noVoice,
  stands,
  whenHere,
} from '@/lib/native-call';
import { NOT_SAVED, isGif, noteName, pickedGif } from '@/lib/outbox';
import { useAway } from '@/lib/put-away';
import { cn } from '@/lib/shadcn/utils';
import { StartProblem, macWindow } from '@/lib/start-call';
import type { GifRange } from '@/lib/word-menu';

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
  initial: false, // (a page that opens shows the box whole: her face is being made, and a movement would stand still half way)
  transition: {
    duration: 0.3,
    ease: 'easeOut',
  },
};

interface AgentChatInputProps {
  inCall: boolean;
  noteStill: boolean;
  chatOpen: boolean;
  /** Viventium has not joined yet (a typed chat): what is sent stands in the conversation and goes to her when she is. */
  waiting?: boolean;
  /** Pairing was removed. Only words can wait in the phone's outbox. */
  closed?: boolean;
  /** She is thinking or answering: Stop takes Send's place, and stands left of it once there is a draft. */
  busy?: boolean;
  /** Stop her turn now. */
  onStop?: () => void;
  /** Files were dropped while the chat was closed: open it. */
  onWantOpen?: () => void;
  className?: string;
}

function AgentChatInput({
  inCall,
  noteStill,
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
  const fileCommand = useRef<string | undefined>(undefined);
  function pick(gif = false) {
    const picker = pickerRef.current;
    if (!picker) return;
    cancelChoice();
    fileCommand.current = gif && inlineGif && !adding ? message : undefined;
    picker.accept = gif ? 'image/gif,.gif,image/webp,.webp' : '';
    picker.multiple = !gif;
    picker.click();
  }
  const message = useDraftText();
  const [actionNotice, setActionNotice] = useState('');
  const [command, setCommand] = useState<string | { picked?: string; local?: AbortController }>();
  const adding = typeof command === 'object';
  const local = adding ? command.local : undefined;
  useLayoutEffect(() => () => local?.abort(), [local]);
  const firstGif = useRef<FirstGif>(null);
  const cancelChoice = useCallback(() => {
    firstGif.current?.cancel();
    setCommand((now) => (typeof now === 'object' ? undefined : now));
  }, []);
  const room = useRoomContext();
  const [saving, setSaving] = useState(false);
  const waitingToSave = useRef<AbortController | null>(null);
  const editSent = useRef(false);
  const {
    setMessage,
    files: draftFiles,
    setFiles,
    setAddingGif,
    notice,
    setNotice,
    outbox,
    unsent,
    caret,
    inputRef,
    recording,
    edit,
    setEdit,
  } = useConversationDraft();
  const unsaved = unsent.findLast((line) => line.note && line.saved === false);
  const unsentNotes = unsent.filter((line) => line.note && (line.failed || line.stalled));
  const failed = unsentNotes.at(-1);
  const more = unsentNotes.length - 1; // (each comes into the line as the one after it is settled)
  const lastRetry = useRef(-Infinity);
  const [discarding, setDiscarding] = useState('');
  const asks = !!failed && discarding === failed.key;
  if (discarding && !asks) setDiscarding('');
  const files = edit ? [] : draftFiles;
  const [reading, setReading] = useState(0);
  const choosing = adding || reading > 0;
  useLayoutEffect(() => {
    if (!choosing) return;
    setAddingGif(true);
    return () => setAddingGif(false);
  }, [choosing, setAddingGif]);
  const hint = adding || files.some(isGif) ? 'Add a caption' : 'What’s on your mind?';
  // Text insertion can move the caret without React firing onSelect.
  function rememberSelection({ currentTarget }: React.SyntheticEvent<HTMLTextAreaElement>) {
    caret.current = { start: currentTarget.selectionStart, end: currentTarget.selectionEnd };
  }
  const canPick = !edit && here && chatOpen && !closed;
  const words = useWordMenu();
  const [range, setRange] = useState<GifRange>();
  const matchGif = range?.match ?? gifCommand;
  const active = range ? range.query(message) : message;
  const query = adding ? command.picked : command === message ? active : undefined;
  const inlineGif = canPick && query !== undefined;
  const searching = inlineGif && !adding;
  const composingSearch = useRef(false);
  if (range && typeof command !== 'string' && !composingSearch.current) setRange(undefined);
  const returnHint = useId();
  // A choice seals the search. Typing during a slow download belongs to the caption.
  function caption(error?: string, request?: AbortController) {
    if (request) {
      setCommand({ local: request });
      request.signal.onabort = () =>
        setCommand((now) => (typeof now === 'object' && now.local === request ? undefined : now));
    } else if (!error && !adding) {
      setCommand({ picked: query });
      if (inlineGif) {
        setMessage(range?.caption ?? '');
        caret.current = null;
      }
    } else if (error && query === undefined) {
      setCommand(undefined);
    } else if (error && inputRef.current?.value) {
      setNotice('GIF not added. ' + error);
      setCommand(undefined);
    } else if (error && query !== undefined) {
      setMessage(query);
      setCommand(query);
    }
  }
  function search(next?: string) {
    if (adding && next === undefined) return;
    if (adding) firstGif.current?.cancel();
    setCommand(next);
  }
  useLayoutEffect(() => {
    if (!adding) return;
    if (!canPick) setCommand(undefined);
    else inputRef.current?.focus({ preventScroll: true });
  }, [adding, canPick, inputRef]);
  useLayoutEffect(() => {
    if (!edit?.turn) return;
    const field = inputRef.current;
    if (field) placeCaret(field, field.value.length);
  }, [edit?.turn, inputRef]);
  // An older WebKit (macOS 15.0) does not know `field-sizing`: there the box is given the height of its words.
  useLayoutEffect(() => {
    const field = inputRef.current;
    if (!field || getComputedStyle(field).getPropertyValue('field-sizing') === 'content') return;
    const row = field.parentElement!;
    let width = 0;
    const fit = () => {
      if (!field.offsetWidth || field.offsetWidth === width) return;
      width = field.offsetWidth;
      row.style.minHeight = `${row.offsetHeight}px`; // (the talk above keeps still while it is measured)
      field.style.height = 'auto';
      field.style.height = `${field.scrollHeight}px`;
      row.style.minHeight = '';
    };
    fit();
    const sizes = new ResizeObserver(fit);
    sizes.observe(field);
    return () => sizes.disconnect();
  }, [message, inputRef]);
  useEffect(() => () => waitingToSave.current?.abort(), [edit?.turn, room]);
  const isDisabled =
    (closed && (!window.vivKeeps || !!edit || files.length > 0)) ||
    edit?.conflict === null ||
    saving ||
    choosing ||
    (message.trim().length === 0 && files.length === 0);
  // While she thinks or answers she can be stopped, with a draft or without; a draft can be sent meanwhile too.
  const stops = busy && !!onStop && !waiting;
  const drafted = !!edit || choosing || message.trim().length > 0 || files.length > 0;
  // Recorder and edit guidance leave the draft's attachment warning intact.
  useEffect(() => setActionNotice(''), [drafted, inCall]);
  const stopped = actionNotice === 'Recording stopped. Nothing was sent.';
  useEffect(() => {
    if (!stopped) return;
    const timer = window.setTimeout(() => setActionNotice(''), 6000);
    return () => window.clearTimeout(timer);
  }, [stopped]);
  const status =
    edit?.conflict === null
      ? 'That message is no longer editable.'
      : (edit && actionNotice) || notice || actionNotice;
  // Once the Mac has the edit it may already be saved: its answer closes the box then, never a Cancel that was too late.
  const cancelEdit = () => {
    if (!editSent.current) closeEdit();
  };
  const closeEdit = () => {
    waitingToSave.current?.abort();
    waitingToSave.current = null;
    setSaving(false);
    setActionNotice('');
    setEdit(undefined);
    setMessage('');
    inputRef.current?.focus({ preventScroll: true });
  };
  async function saveEdit() {
    if (!edit) return;
    if (!edit.conflict && edit.text === message.trim()) return closeEdit();
    const payload = JSON.stringify({
      turn: edit.turn,
      revision: edit.conflict ?? edit.revision,
      text: message.trim(),
    });
    if (
      new TextEncoder().encode(payload).length > 14_000 ||
      new TextEncoder().encode(message.trim()).length > 12_000
    )
      return setActionNotice('This edit is too long. Shorten it to save.');
    setSaving(true);
    const pending = new AbortController();
    waitingToSave.current = pending;
    try {
      const peer = await editPeer(room, pending.signal);
      if (pending.signal.aborted) return;
      if (!peer) return setActionNotice('Viventium AI is reconnecting. Try again in a moment.');
      editSent.current = true;
      await room.localParticipant.performRpc({
        destinationIdentity: peer.identity,
        method: 'viv.edit',
        payload,
      });
      if (!pending.signal.aborted) closeEdit();
    } catch (error) {
      if (pending.signal.aborted) return;
      setActionNotice(
        error instanceof RpcError && error.code === 2000
          ? error.message
          : 'Could not confirm this edit. Try again.'
      );
    } finally {
      editSent.current = false;
      if (waitingToSave.current === pending) {
        waitingToSave.current = null;
        setSaving(false);
      }
    }
  }
  // Once Stop has stood beside a draft its place stays free until the draft is gone, so the words do not wrap anew.
  const [besides, setBesides] = useState(false);
  const beside = drafted && (stops || besides);
  if (besides !== beside) setBesides(beside);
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
    if (closed || !chatOpen || recording || edit) return window.vxBox?.(null);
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
  }, [here, closed, chatOpen, outbox, setMessage, inputRef, recording, edit]);

  const add = useCallback(
    (picked: Iterable<File> | ArrayLike<File>) => {
      if (closed) return 0;
      const fits: File[] = [];
      const over: string[] = [];
      for (const file of Array.from(picked)) {
        if (file.size > MAX_FILE_BYTES) over.push(file.name);
        else fits.push(file);
      }
      const attach = () => setFiles((now) => [...now, ...fits]);
      // A saved reaction comes back as a new File. Until its header settles, speech cannot take this batch.
      if (fits.some((file) => file.type === 'image/webp' && !isGif(file))) {
        setReading((n) => n + 1);
        void Promise.all(fits.map(pickedGif))
          .then(attach, () => setNotice('Could not read the files. Choose them again.'))
          .finally(() => setReading((n) => n - 1));
      } else if (fits.length) attach();
      setNotice(
        over.length ? `${over.join(', ')}: over the ${fileSize(MAX_FILE_BYTES)} chat limit.` : ''
      );
      return fits.length;
    },
    [closed, setFiles, setNotice]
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
      if (closed || edit || recording || !event.dataTransfer?.files.length) return;
      cancelChoice();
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
  }, [add, here, onWantOpen, inputRef, recording, edit, closed, cancelChoice]);

  // (`later`, with Command and Return: it waits until what she says now is over)
  const handleSend = async (later = false) => {
    if (isDisabled || recording) return;
    if (inlineGif) return firstGif.current?.click();
    if (edit) return void saveEdit();
    setNotice('');
    helloOver(); // (she answers this first)
    const text = message.trim();
    if (closed) {
      setSaving(true);
      const kept = await outbox.add(text, [], undefined, later, undefined, undefined, true);
      setSaving(false);
      if (!kept) return setNotice(NOT_SAVED);
    } else {
      // The first queue save must not also restore the submitted words in the box.
      outbox.releaseDraft();
      outbox.add(text, files, undefined, later);
    }
    setMessage('');
    if (files.length) setFiles([]);
    caret.current = null;
  };

  // (behind a full stop and a space a phone's keyboard is about to write a capital, and says Shift with Return though nobody
  // pressed it: on a touch screen only a Shift key that went down makes a new line)
  const shift = useRef(false);
  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    // (one that closed the open emoji tray does not end the edit too)
    if (edit && e.key === 'Escape') return void (e.defaultPrevented || cancelEdit());
    if (inlineGif && !adding && e.key === 'ArrowDown' && firstGif.current) {
      e.preventDefault();
      firstGif.current.focus();
      return;
    }
    if (
      !edit &&
      !adding &&
      !message &&
      !files.length &&
      e.key === 'ArrowUp' &&
      !e.shiftKey &&
      !e.metaKey
    ) {
      const buttons = document.querySelectorAll<HTMLButtonElement>('.vx-thread .vx-edit');
      if (buttons.length) e.preventDefault();
      buttons[buttons.length - 1]?.click();
      return;
    }
    if (e.key === 'Shift') shift.current = true;
    const newLine = e.shiftKey && (shift.current || !touchScreen());
    if (e.key === 'Enter' && !newLine) {
      e.preventDefault();
      // Holding Return to pick a GIF must never send it as soon as it arrives.
      if (!e.repeat && !edit?.conflict) handleSend(e.metaKey);
    }
  };

  return (
    <div className={cn('vx-draft flex min-w-0 grow flex-col gap-2 text-sm', className)}>
      <AttachedFiles
        files={files}
        onRemove={(index) => {
          setFiles((now) => now.filter((_, n) => n !== index));
          inputRef.current?.focus({ preventScroll: true });
        }}
        onClear={() => {
          setFiles([]);
          inputRef.current?.focus({ preventScroll: true });
        }}
      />
      {unsaved && (
        <p role="status" className="vx-take">
          <span aria-hidden>Not saved yet</span>
          <span className="sr-only">{`Your ${noteName(unsaved)} is not saved. Keep this page open.`}</span>
          <button
            type="button"
            className="vx-retry"
            aria-label="Retry save"
            onClick={() => outbox.retrySave(unsaved.key)}
          >
            Try again
          </button>
        </p>
      )}
      {failed && (
        <p role="status" className="vx-take">
          <span aria-hidden>
            {asks && 'Discard '}
            {failed.otherMac ? (
              'Note for another Mac'
            ) : (
              <>
                {failed.note === 'video' ? 'Video' : 'Voice'}{' '}
                {new Date(failed.at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}
              </>
            )}
            {asks ? '?' : ' · Not sent'}
            {!asks && more > 0 && ` +${more}`}
            {failed.stalled && !asks && ' ·'}
          </span>
          <span className="sr-only">
            {asks
              ? `Discard the ${noteName(failed)}?`
              : `Your ${noteName(failed)} was not sent.` +
                (more ? ` ${more} more ${more > 1 ? 'wait' : 'waits'}.` : '')}
          </span>
          {(asks || !failed.otherMac) && (
            <button
              type="button"
              className={cn(
                'min-h-11 min-w-11 disabled:opacity-50',
                asks ? 'mr-6 ml-auto' : 'vx-retry'
              )}
              disabled={inCall && !asks}
              onClick={(event) => {
                if (asks) {
                  setDiscarding('');
                  return void outbox.discard(failed.key);
                }
                // Two taps can both have a click count of one.
                const at = event?.timeStamp ?? Date.now();
                const repeat = event?.detail > 1 || at - lastRetry.current < 500;
                lastRetry.current = at;
                if (!repeat) outbox.retry(failed.key);
              }}
            >
              {asks ? 'Discard' : failed.stalled ? 'Try again' : 'Retry'}
            </button>
          )}
          {/* A second tap in the same place keeps the only copy, and one after the answer hits nothing. */}
          <button
            type="button"
            className={cn('min-h-11 min-w-11', !asks && 'ml-auto')}
            onClick={() => setDiscarding(asks ? '' : failed.key)}
          >
            {asks ? 'Keep' : 'Discard'}
          </button>
        </p>
      )}
      {edit?.conflict && (
        <p role="status" className="px-1 text-xs">
          Changed on another screen. Tap Replace to use your version.
        </p>
      )}
      {status && (
        <p role="status" className="text-muted-foreground mx-4 mt-2 text-xs">
          {stopped && status === actionNotice ? 'Recording stopped' : status}
        </p>
      )}
      <div
        className="vx-typing flex grow items-end rounded-md"
        data-recording={recording || undefined}
      >
        <input
          ref={pickerRef}
          type="file"
          multiple
          hidden
          aria-hidden
          tabIndex={-1}
          onChange={(e) => {
            if (e.target.files && add(e.target.files) && fileCommand.current === message) {
              setMessage(range?.caption ?? '');
              setCommand(undefined);
              caret.current = null;
            }
            fileCommand.current = undefined;
            e.target.value = ''; // (the same file can be chosen again)
          }}
        />
        {edit ? (
          <Button
            type="button"
            size="icon"
            variant="ghost"
            aria-label="Cancel edit"
            onClick={cancelEdit}
          >
            <X />
          </Button>
        ) : !closed ? (
          <Tip text="Attach files, or drop them anywhere">
            <Button
              size="icon"
              type="button"
              variant="ghost"
              disabled={!chatOpen}
              aria-label="Attach files"
              onClick={() => pick()}
              className="self-end disabled:cursor-not-allowed"
            >
              <Paperclip />
            </Button>
          </Tip>
        ) : null}
        {words?.providerMarks}
        {words && canPick && !recording && !adding && !searching && !range && (
          <words.WordMenu setRange={setRange} setCommand={setCommand} />
        )}
        {searching && (
          <span id={returnHint} hidden>
            Return picks the highlighted GIF. You can add a caption before sending.
          </span>
        )}
        <textarea
          ref={inputRef}
          rows={1}
          data-editing={!!edit || undefined}
          autoCorrect={searching ? 'off' : undefined}
          autoCapitalize={searching ? 'none' : undefined}
          spellCheck={searching ? false : undefined}
          aria-label={edit ? 'Edit message' : searching ? 'Search GIFs' : hint}
          aria-describedby={searching ? returnHint : undefined}
          value={message}
          readOnly={saving}
          disabled={!chatOpen || recording}
          placeholder={hint}
          onKeyDown={handleKeyDown}
          onKeyUp={(e) => {
            if (e.key === 'Shift') shift.current = false;
          }}
          onSelect={rememberSelection}
          onCompositionStart={() => {
            composingSearch.current = !edit && !adding && (inlineGif || '/gif'.startsWith(message));
          }}
          onCompositionEnd={(e) => {
            search(matchGif(e.currentTarget.value, composingSearch.current, '', null));
            composingSearch.current = false;
          }}
          onChange={(e) => {
            rememberSelection(e);
            const value = e.target.value;
            setMessage(value);
            const ev = e.nativeEvent as InputEvent;
            search(
              edit || ev.isComposing ? undefined : matchGif(value, searching, ev.inputType, ev.data)
            );
          }}
          onPaste={(e) => {
            if (!e.clipboardData.files.length) return;
            cancelChoice();
            e.preventDefault(); // (a pasted screenshot or file joins the message as a file)
            if (!edit) add(e.clipboardData.files);
          }}
          className="field-sizing-content max-h-16 min-h-8 flex-1 resize-none [scrollbar-width:thin] py-2 focus:outline-none disabled:cursor-not-allowed disabled:opacity-50 supports-[-webkit-touch-callout:none]:text-base"
        />
        {words && !recording && !searching && message.includes('@') && (
          <words.DraftPlaces text={message} />
        )}
        {!recording && (
          <Expressions
            command={inlineGif ? query.slice(4).trim() : undefined}
            filter={(word) => {
              const command = '/gif ' + word;
              const value = range?.wrap(command) ?? command;
              setMessage(value);
              search(value);
            }}
            caption={caption}
            adding={adding}
            first={firstGif}
            endCommand={() => setCommand(undefined)}
            editing={!!edit}
            empty={!drafted}
            add={add}
            browse={() => pick(true)}
            disabled={!here || closed || !chatOpen || saving}
          />
        )}
        {!recording && (stops || beside) && (
          <Button
            size="icon"
            type="button"
            variant="default"
            aria-label="Stop"
            onClick={onStop}
            className={cn('vx-primary self-end', !stops && 'invisible transition-none')}
          >
            <Square className="fill-current" />
          </Button>
        )}
        {drafted && !recording ? (
          <Button
            size="icon"
            type="button"
            disabled={isDisabled}
            data-pick-gif={inlineGif || adding || undefined}
            variant={isDisabled ? 'secondary' : 'default'}
            aria-label={
              adding
                ? 'Adding GIF'
                : inlineGif
                  ? 'Choose highlighted GIF'
                  : edit?.conflict
                    ? 'Replace'
                    : edit
                      ? 'Save edit'
                      : 'Send'
            }
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              inputRef.current?.focus({ preventScroll: true });
              handleSend();
            }}
            className={cn(
              'vx-primary self-end disabled:cursor-not-allowed',
              // A press on the spinner must not pass through and dismiss the picker.
              adding && 'disabled:pointer-events-auto',
              edit?.conflict && 'vx-replace'
            )}
          >
            {saving || adding ? (
              <Loader />
            ) : edit?.conflict ? (
              'Replace'
            ) : edit || inlineGif ? (
              <Check />
            ) : (
              <ArrowUp />
            )}
          </Button>
        ) : (
          !closed &&
          (!stops || recording) && (
            <NoteButton
              blocked={inCall}
              still={noteStill}
              disabled={!here || !chatOpen}
              setNotice={setActionNotice}
            />
          )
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
  /** ...and the page says that she could not come. */
  failed?: boolean;
  /** The native phone call can outlast the pending dial in the page. */
  onCall?: boolean;
  /** The phone needs to pair again before anything can leave. */
  closed?: boolean;
  /** She is thinking or answering: she can be stopped from the message box. */
  busy?: boolean;
  noteStill?: boolean;
  /** Stop was pressed. */
  onStop?: () => void;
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
  /** The microphone that keeps what is said until she is here; nothing once it is thrown away. */
  onKept?: (track?: LocalAudioTrack) => void;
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
  failed = false,
  onCall = false,
  closed = false,
  busy = false,
  noteStill = false,
  onStop,
  leaveLabel = 'End call',
  saveUserChoices = true,
  onDisconnect,
  onDeviceError,
  onAsked,
  onKept,
  onIsChatOpenChange,
  callMode = 'talk',
  modes,
  onMode,
  className,
  ...props
}: AgentControlBarProps & ComponentProps<'div'>) {
  const room = useRoomContext();
  const stop = useCallback(() => {
    stopHer(room);
    onStop?.();
  }, [room, onStop]);
  const speakerOff = useSpeakerOff();
  const publishPermissions = usePublishPermissions();
  const [isChatOpenUncontrolled, setIsChatOpenUncontrolled] = useState(isChatOpen);
  const {
    microphoneTrack,
    microphoneChoice,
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
      window.dispatchEvent(new Event('viv:pause-note'));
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
  const met = useRef(false); // (she has been here on this page)
  useEffect(() => {
    if (!waiting) met.current = true;
    now.current = { here: !waiting && !hearing, hearing: waiting ? '' : hearing, mode: callMode };
  }, [waiting, hearing, callMode]);
  const kept = useRef<AbortController | null>(null);
  const until = useRef(0); // (20 s from the last tap on the bar; longer while her ears are on their way, or what they say is kept)
  const early = useRef(false); // (a tap ended before her ears were there)
  const told = useRef(0); // (the line that says they are there now goes by itself)
  const back = useRef(false); // (it was on, and nobody turned it off: on again by itself, below)
  const unheard = useRef(false); // (a mode chosen here while she was not there to be told)
  const [coming, setComing] = useState(false); // (on its way: the mode is lit at the tap)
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
  const press = useRef<(() => void) | undefined>(undefined);
  const endPress = useCallback(() => {
    press.current?.();
    press.current = undefined;
  }, []);
  useEffect(() => endPress, [endPress, room]);
  useEffect(() => {
    if (!on || callMode !== 'talk') endPress();
  }, [on, callMode, endPress]);
  const handleMicrophonePicked = useCallback(
    (id: string) => {
      endPress();
      handleAudioDeviceChange(id);
      setPicks((n) => n + 1);
    },
    [handleAudioDeviceChange, endPress]
  );
  useEffect(() => {
    if (!keeps || now.current.here || !kept.current) return;
    const mine = (words.current = firstWords(room.localParticipant, onKept));
    return () => {
      if (words.current !== mine) return; // (on its way to her)
      words.current = null;
      mine.drop();
    };
  }, [keeps, room, picks, onKept]);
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
    if (!deaf && !away) return;
    endPress();
    // (over, so it is not kept as on either; what was on before she went comes back once she hears here again)
    if (away ? back.current || kept.current : kept.current && !back.current) {
      back.current = false;
      wishMicrophone(room.localParticipant, false);
    }
    if (!kept.current) return;
    kept.current.abort();
    kept.current = null;
    setComing(false);
  }, [deaf, away, room, endPress]);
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
  // Behind setup her window stands before she does, and Talk goes on by itself once her first hello is said: Talk and the
  // microphone show that they come until then (lib/first-hello.ts), and never that they are on: nothing is heard yet, and a press
  // turns Talk on, with what is said kept from that press.
  const [hello, setHello] = useState<'' | 'comes' | 'said' | 'asked'>('');
  useLayoutEffect(() => {
    if (away) return; // (made ready out of sight: the app says it as the window opens)
    setHello(window.vivHello ? 'comes' : '');
    const asked = () => setHello((was) => was && 'asked');
    const over = () => setHello('');
    window.addEventListener(HELLO_ASKED, asked);
    window.addEventListener(HELLO_OVER, over);
    return () => {
      window.removeEventListener(HELLO_ASKED, asked);
      window.removeEventListener(HELLO_OVER, over);
    };
  }, [away]);
  useEffect(() => {
    if (busy && !waiting) return () => setHello((was) => (was === 'comes' ? 'said' : was));
  }, [busy, waiting]);
  // (never without end: not where she does not come, nor where no hello comes, nor behind one whose answer nobody asks for. While
  // she thinks or speaks it is at work, however long it takes)
  useEffect(() => {
    if (!hello || hello === 'asked') return;
    if (!waiting && (busy || (hearing && hello === 'comes'))) return;
    const most = waiting ? START_MS : hello === 'said' ? HELLO_SAID_MS : HELLO_MS;
    const none = window.setTimeout(helloOver, most);
    return () => window.clearTimeout(none);
  }, [hello, waiting, busy, hearing]);
  const comes = !!hello && !failed && !on && !deaf && callMode === 'talk';
  const toggleMicrophone = useCallback(
    async (on: boolean, pressed?: string) => {
      if (!on && meantOn(room.localParticipant)) return; // (it began before Talk lit by itself)
      helloOver(); // (theirs now)
      if (on && deaf) return;
      if (!on) back.current = false;
      if (!on || pressed) endPress();
      wishMicrophone(room.localParticipant, on); // (the last choice wins over a start in flight)
      // Release private note tracks before opening the native first-word mic.
      const mic = microphoneChoice;
      if (on && !bridge && pressed === 'talk') press.current = pressTalk(mic, microphoneName(mic));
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
          () =>
            (until.current = stands(
              until.current,
              tapped,
              Date.now(),
              !!words.current?.open() || now.current.hearing === HEARING_COMES,
              back.current || (!!window.vivStarts && !met.current) // (only until she has been here once: later that page is as any other)
            ))
        );
        if (kept.current !== mine) return;
        // (tapped before she was in the room: she hears the mode before the microphone opens. Only where they chose one here that
        // she was not told: any other she reads as it is saved, the newest from anywhere, where this page may show an older one)
        const voice = came && !noVoice(room) && !(back.current && there.current); // (never a second microphone)
        if (voice && unheard.current) {
          unheard.current = false;
          await room.localParticipant
            .sendText(now.current.mode, { topic: 'viv.mode' })
            .catch(() => (unheard.current = true));
        }
        const said = words.current;
        words.current = null;
        if (voice) await said?.send(mine.signal);
        else said?.drop();
        if (kept.current !== mine) return; // (taken back)
        kept.current = null;
        if (!voice) {
          endPress();
          setComing(false);
          if (came || !back.current) wishMicrophone(room.localParticipant, false); // (it ends dark: not kept as on)
          back.current &&= !came;
          if (back.current) return; // (she takes longer still: it stays on its way, below)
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
      back.current = false;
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
    [bridge, microphoneToggle, microphoneChoice, room, onDeviceError, onAsked, deaf, endPress]
  );
  // Talk, Quiet or Listen was on as the Mac's app ended (window.vivTalks), or as her room went from under this window (an
  // update, a crash of hers): on again by itself in the same mode, lit at once, as a press would do it. Nobody has to press
  // it a second time. What they turned off stays off.
  const connected = room.state === ConnectionState.Connected; // isConnected also includes a reconnect in progress
  useEffect(() => {
    // The Mac window keeps first words while it reconnects. A browser resumes only once back in the room.
    if (bridge || !wishedOn(room.localParticipant)) return;
    if (connected || (macWindow() && !isConnected)) back.current = true;
  }, [isConnected, connected, room, bridge]);
  useEffect(() => {
    const lights = !!window.vivTalks;
    if (lights && !away) {
      delete window.vivTalks;
      back.current = true;
    }
    if (!back.current || coming || deaf || away) return;
    if (menu || (isConnected && microphoneToggle.enabled)) {
      back.current = false;
      return;
    }
    void toggleMicrophone(true);
    if (lights) cameOnByItself(room.localParticipant); // (a press on its way to it in this moment does not turn it off)
  });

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
    <div
      className="vx-call-controls flex items-center gap-1"
      onPointerDownCapture={() => pressing(room.localParticipant, Date.now())}
      onKeyDownCapture={(e) => !e.repeat && pressing(room.localParticipant, Date.now())}
      onClick={() => pressing(room.localParticipant)}
    >
      {/* Mode: Talk, Quiet, Listen, as in the menu bar. A tap turns her voice on in it, another changes it, the lit one
          turns it off (lib/mode-tap.ts). Their phone's app has its own buttons below. */}
      {visibleControls.microphone && !bridge && onMode && (
        <div className="vx-mode" role="group" aria-label="Mode">
          <span aria-hidden>Mode</span>
          <div className="vx-mode-choices">
            {MODES.map(([id, label]) => {
              const hint = modes?.find((m) => m.id === id)?.hint;
              const still =
                microphoneToggle.pending || (deaf && !microphoneToggle.enabled && !menu);
              return (
                <Tip key={id} text={hint}>
                  <button
                    type="button"
                    aria-pressed={on && id === callMode}
                    aria-busy={(onItsWay || comes) && id === callMode}
                    disabled={still}
                    title={still ? hint : undefined} // (a button that takes no press gets no tip of ours)
                    onClick={() =>
                      void tapMode(on, callMode, id, {
                        choose: (mode) => {
                          if (mode !== 'talk') endPress();
                          until.current = Date.now() + KEPT_MS;
                          // (what was kept in Listen was not said to her, by this page or the app: another mode begins anew)
                          if (callMode === 'listen' && mode !== 'listen') {
                            appLetsGo();
                            setPicks((n) => n + 1);
                          }
                          unheard.current =
                            waiting || !!hearing || room.state !== ConnectionState.Connected;
                          onMode(mode);
                        },
                        microphone: (on) => toggleMicrophone(on, id),
                      })
                    }
                  >
                    {label}
                  </button>
                </Tip>
              );
            })}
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
            pending={(onItsWay || comes) && !microphoneToggle.enabled}
            disabled={microphoneToggle.pending || (deaf && !microphoneToggle.enabled && !menu)}
            audioTrack={microphoneTrack}
            onPressedChange={(on) => toggleMicrophone(on, callMode)}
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
        <Tip
          text={
            speakerOff
              ? "Viventium AI's sound is off here. Its words are in the transcript."
              : "Viventium AI's sound"
          }
        >
          <Toggle
            variant={variant === 'outline' ? 'outline' : 'default'}
            pressed={!speakerOff}
            aria-label={
              speakerOff ? "Turn Viventium AI's sound on" : "Turn Viventium AI's sound off"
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
        </Tip>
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
          inCall={onCall || on || !!dial || comes}
          noteStill={noteStill}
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
