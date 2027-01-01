'use client';

import {
  type ReactNode,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  ConnectionState,
  ParticipantKind,
  type RemoteParticipant,
  type Room,
  RoomEvent,
} from 'livekit-client';
import { useChat } from '@livekit/components-react';
import { givesReceipts } from '@/lib/chat-receipt';
import {
  keepUnsent,
  leftBefore,
  macWindow,
  nativePair,
  noteStorage,
  notesBefore,
  unsentBefore,
  watchCallReturn,
} from '@/lib/native-call';
import { NOT_SAVED, Outbox, isGif, queued } from '@/lib/outbox';

type Edit = {
  turn: string;
  revision: string;
  text?: string;
  was?: number;
  conflict?: string | null;
};
// What a message said, as a number: enough to know it again after a restart, nothing to read.
// (cyrb53, 53 bits: two texts that share one would lose their correction)
const mark = (words: string) => {
  let [a, b] = [0xdeadbeef, 0x41c6ce57];
  for (const one of words.trim()) {
    const n = one.codePointAt(0)!;
    a = Math.imul(a ^ n, 2654435761);
    b = Math.imul(b ^ n, 1597334677);
  }
  a = Math.imul(a ^ (a >>> 16), 2246822507) ^ Math.imul(b ^ (b >>> 13), 3266489909);
  b = Math.imul(b ^ (b >>> 16), 2246822507) ^ Math.imul(a ^ (a >>> 13), 3266489909);
  return 4294967296 * (2097151 & b) + (a >>> 0);
};
const undone = ({ text, was }: Edit, words: string) =>
  text === undefined ? was === mark(words) : text.trim() === words.trim();
type Capture = [boolean, (active: boolean) => void];
const StartEdit = createContext<((target: Edit) => void) | undefined>(undefined);
export const useStartEdit = () => useContext(StartEdit);

// A keyboard can reset the newly focused field after paint. Stop on the first
// change, user action, or newer caret request.
let placing: AbortController | undefined;
export function placeCaret(field: HTMLTextAreaElement, at: number) {
  placing?.abort();
  field.setSelectionRange(at, at);
  if (!at || !navigator.maxTouchPoints || document.activeElement !== field) return;
  const text = field.value;
  const guard = new AbortController();
  placing = guard;
  const cancel = () => guard.abort();
  const options = { capture: true, signal: guard.signal };
  for (const event of [
    'pointerdown',
    'keydown',
    'compositionstart',
    'beforeinput',
    'input',
    'blur',
  ])
    document.addEventListener(event, cancel, options);
  const check = () => {
    if (document.activeElement !== field || field.value !== text) return cancel();
    if (field.selectionStart === at && field.selectionEnd === at) return;
    cancel();
    if (!field.selectionStart && !field.selectionEnd) field.setSelectionRange(at, at);
  };
  document.addEventListener('selectionchange', check, options);
  setTimeout(cancel, 150);
}

// Keep a draft, and what was sent and is not hers yet (lib/outbox.ts), with their live page, above the room's reconnect
// boundary. A draft has no storage, synchronization or upload. Closing this page releases the files.
function usePageDraft([recording, setRecording]: Capture) {
  // (a line with a file that the closed window took with it: its words stand in the box again, and what to add to it)
  const [left] = useState(leftBefore);
  const lost = left.flatMap((line) => line.names ?? []);
  const [message, setMessage] = useState(() =>
    left
      .map((line) => line.text)
      .filter(Boolean)
      .join('\n')
  );
  const [files, setFiles] = useState<File[]>([]);
  const [addingGif, setAddingGif] = useState(false);
  const [helpDraft, setHelpDraft] = useState(false);
  const [edit, setEdit] = useState<Edit | undefined>(left[0]?.edit);
  const [replacement, setReplacement] = useState(left[0]?.edit?.replacement ?? '');
  const [notice, setNotice] = useState(
    lost.length
      ? `${lost.join(', ')}: not sent. Please add ${lost.length > 1 ? 'them' : 'it'} again.`
      : ''
  );
  const [outbox] = useState(() => {
    const phone = nativePair();
    const mac = phone ? window.vivMac || '' : undefined;
    return new Outbox(unsentBefore(), !!phone || macWindow(), notesBefore(), mac);
  });
  const [unsent, setUnsent] = useState(outbox.lines);
  const [accepted, setAccepted] = useState(0); // completed message deliveries
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const caret = useRef<{ start: number; end: number } | null>(null);
  const editCaret = useRef<typeof caret.current>(null);
  // Only the text field needs every character. Re-rendering the room here measures the entire
  // transcript and updates the face on every key, even when nothing else has changed.
  const writing = Boolean(message || recording || edit);
  const begin = useCallback(
    (target: Edit) => {
      if (recording || edit) return;
      editCaret.current = null;
      setEdit(target);
      setReplacement(target.text ?? '');
      inputRef.current?.focus({ preventScroll: true });
    },
    [recording, edit]
  );
  const draft = useMemo(
    () => ({
      left,
      writing,
      recording,
      setRecording,
      edit,
      setEdit,
      setMessage: edit ? setReplacement : setMessage,
      files,
      setFiles,
      addingGif,
      setAddingGif,
      helpDraft,
      setHelpDraft,
      notice,
      setNotice,
      outbox,
      unsent,
      setUnsent,
      isSending: unsent.some(queued),
      isLeaving: unsent.some((line) => !line.later && queued(line)), // (one kept for later is not on its way yet)
      accepted,
      setAccepted,
      caret: edit ? editCaret : caret,
      inputRef,
    }),
    [
      left,
      writing,
      recording,
      setRecording,
      files,
      addingGif,
      helpDraft,
      notice,
      outbox,
      unsent,
      accepted,
      edit,
    ]
  );
  return { message, draft, begin, replacement };
}

const Draft = createContext<ReturnType<typeof usePageDraft>['draft'] | null>(null);
const Words = createContext('');
export const useDraftText = () => useContext(Words);

export function ConversationDraft({
  children,
  room,
  joining,
  onWaits,
  capture,
}: {
  children: ReactNode;
  room: Room;
  joining: boolean;
  onWaits: (sent: boolean) => void;
  capture: Capture;
}) {
  const { draft, message, begin, replacement } = usePageDraft(capture);
  const pending = useRef(false);
  const { outbox, setUnsent, setAccepted, setNotice, recording, files, unsent, edit } = draft;
  // (kept until they do something with them, so a page that is drawn anew once more still has them)
  const left = useRef(draft.left);
  const [stored, setStored] = useState(left.current.length > 0); // (the box stands as the next page's would begin)
  const store = useCallback(
    async (lines = outbox.lines, box = left.current) => {
      const saved = await keepUnsent(lines, box, outbox.mirror);
      if (saved) outbox.wordsSaved(lines);
      return saved;
    },
    [outbox]
  );
  const again = useRef({ message, files });
  const now = useRef({ message, files, edit, replacement });
  useLayoutEffect(() => {
    const was = again.current;
    const changed = message !== was.message || files !== was.files;
    if (changed) again.current = { message, files };
    const editing = edit && replacement !== now.current.replacement;
    now.current = { message, files, edit, replacement };
    if ((changed || editing) && window.vivKeeps && nativePair()) {
      // Replace the box in one write. A quit between clearing and refilling it loses the whole line.
      if (changed) left.current = [];
      setStored(false);
      window.dispatchEvent(new Event('viv:keep', { cancelable: true }));
      return;
    }
    if (!left.current.length) return;
    if (changed) left.current = [];
    else if (!edit && left.current[0].edit) {
      const [first, ...rest] = left.current;
      left.current =
        first.text || first.names?.length ? [{ ...first, edit: undefined }, ...rest] : rest;
    } else return;
    if (!left.current.length) setStored(false);
    void store();
  }, [message, files, edit, replacement, store]);
  // A message that is gone (forgotten on another screen, or this phone's access removed) leaves the box with it. New words
  // of theirs in its place stay, to copy; an edit from before a restart goes with this phone's access.
  const { setEdit } = draft;
  const gone = edit?.conflict === null;
  useEffect(() => {
    const leave = (event?: Event) => {
      const { edit: open, replacement: words } = now.current;
      if (open && (undone(open, words) || (event && open.text === undefined))) setEdit(undefined);
    };
    if (gone) leave();
    window.addEventListener('viv:unpaired', leave);
    return () => window.removeEventListener('viv:unpaired', leave);
  }, [gone, setEdit]);
  // An app that is put away, or goes to another Mac's code, asks for what stands in the box (Shell.keepBox): iOS may end the
  // page behind the app. The words come back into the box, never sent by themselves; of a file only what it was called.
  useEffect(() => {
    const keep = (event: Event) => {
      // Paired.keepPage retains words in memory even on a full phone. Only a recording needs its local copy.
      if (outbox.lines.some((line) => line.note && !line.saved)) event.preventDefault();
      if (!nativePair() || !window.vivKeeps) return;
      const { message: text, files: added, edit: open, replacement } = now.current;
      // One with nothing changed in it is the sent message itself: a phone removed from the Mac must not keep that.
      const edit = open && undone(open, replacement) ? undefined : open;
      if (!left.current.length && (text || added.length || edit)) {
        const names = added.map((file) => file.name);
        left.current = [{ key: 'box', text, at: Date.now(), names }];
      }
      if (edit) {
        const { turn, revision, text, conflict } = edit;
        const was = text === undefined ? edit.was : mark(text);
        const [first, ...rest] = left.current;
        left.current = [
          { ...first, edit: { turn, revision, was, conflict, replacement } },
          ...rest,
        ];
      } else if (left.current[0]?.edit) {
        const [first, ...rest] = left.current;
        left.current =
          first.text || first.names?.length ? [{ ...first, edit: undefined }, ...rest] : rest;
        if (!left.current.length) setStored(false); // (what they type next is not kept yet)
      }
      const box = left.current;
      void store().then((saved) => {
        if (left.current !== box || !box.length) return;
        setStored(saved);
        if (!saved) {
          left.current = [];
          setNotice('Draft not saved. Keep this page open.');
        }
      });
    };
    window.addEventListener('viv:keep', keep);
    window.vivSavesInput = true;
    return () => {
      delete window.vivSavesInput;
      window.removeEventListener('viv:keep', keep);
    };
  }, [outbox, setNotice, store]);
  useLayoutEffect(() => {
    pending.current = joining;
  }, [joining]);
  useLayoutEffect(() => {
    outbox.onProblem = setNotice;
    outbox.keepWords = async (lines) => {
      if (!(await store(lines, []))) {
        // A refused write may still be in the app's memory for its next wake (Paired.keepPage).
        void store();
        return false;
      }
      outbox.releaseDraft();
      return true;
    };
    outbox.releaseDraft = () => {
      left.current = [];
      setStored(false);
    };
    outbox.onChange = (lines, told, lost, write = true) => {
      setUnsent(lines);
      if (lost)
        setNotice(`${lost.map((file) => file.name).join(', ')}: could not be read. Not sent.`);
      if (told) setAccepted((count) => count + 1);
      const words = () => outbox.lines.some((line) => !line.note && !line.saved && queued(line));
      if (!words()) setNotice((now) => (now === NOT_SAVED ? '' : now));
      if (!write) return;
      const saved = store(lines);
      // (a full phone keeps nothing: what still waits is in this page alone, and they are told: at once while the Mac is
      // away, else only when nobody took it in a moment)
      const say = () => {
        if (words()) setNotice(NOT_SAVED);
      };
      void saved.then((done) => {
        if (done) return;
        if (room.state === ConnectionState.Connected) setTimeout(say, 2_000);
        else say();
      });
      return saved;
    };
    outbox.restore();
    setUnsent(outbox.lines); // (a line typed before the page was drawn is in it already: lib/letters.ts)
    if (outbox.lines.length) void store();
    const answer = (
      data: Uint8Array,
      sender?: RemoteParticipant,
      _kind?: unknown,
      topic?: string
    ) => {
      if (sender?.kind !== ParticipantKind.AGENT) return;
      if (topic === 'viv.chat.saved') outbox.told(new TextDecoder().decode(data));
      if (topic === 'viv.chat.retry') outbox.rejected(new TextDecoder().decode(data));
      if (topic === 'viv.chat.working') outbox.working(new TextDecoder().decode(data));
    };
    room.on(RoomEvent.DataReceived, answer);
    return () => {
      room.off(RoomEvent.DataReceived, answer);
    };
  }, [room, outbox, setUnsent, setAccepted, setNotice, store]);
  useLayoutEffect(() => {
    if (!nativePair()) return;
    const guard = watchCallReturn(room, () => pending.current || outbox.busy);
    room.on(RoomEvent.ConnectionStateChanged, guard.stateChanged);
    return () => {
      guard.dispose();
      room.off(RoomEvent.ConnectionStateChanged, guard.stateChanged);
    };
  }, [room, outbox]);
  const { isSending } = draft;
  useEffect(() => onWaits(isSending), [isSending, onWaits]);
  // A room reconnect keeps this provider alive. Only the existence of a draft
  // crosses the boundary. Never copy files or auto-submit.
  const busy = Boolean(draft.writing || files.length || unsent.length || draft.addingGif);
  const heldNote = recording || unsent.some((line) => line.note && !line.saved);
  const storage = outbox.noteStorage;
  const opening = useRef(true);
  useLayoutEffect(() => {
    if (recording) return;
    if (noteStorage(storage) && opening.current)
      setNotice('The last recording could not finish saving here.');
    opening.current = false;
  }, [recording, storage, setNotice]);
  const holds = Boolean(
    recording ||
      draft.helpDraft ||
      draft.addingGif ||
      draft.edit ||
      (message && !stored) ||
      files.length ||
      unsent.some((line) => !line.saved || (!line.note && !window.vivKeeps))
  );
  useLayoutEffect(() => {
    if (!nativePair() && !heldNote && !draft.edit && !draft.helpDraft) return;
    // Access can be revoked before IndexedDB answers. Keep this page until we know what is here.
    window.vivDraft = busy || !!outbox.reading;
    window.vivHolds = holds;
    return () => {
      delete window.vivDraft;
      delete window.vivHolds;
    };
  }, [busy, holds, heldNote, draft.edit, draft.helpDraft, outbox, outbox.reading]);
  return (
    <Draft.Provider value={draft}>
      <StartEdit.Provider value={draft.edit ? undefined : begin}>
        <Words.Provider value={draft.edit ? replacement : message}>{children}</Words.Provider>
      </StartEdit.Provider>
    </Draft.Provider>
  );
}

export function useConversationDraft() {
  const draft = useContext(Draft);
  if (!draft) throw new Error('A conversation draft must belong to a page.');
  return draft;
}

/** Her turn ends now (her agent's "viv.stop": LiveKit's own interrupt of what she is thinking or saying). */
export function stopHer(room: Room) {
  room.localParticipant.sendText('stop', { topic: 'viv.stop' }).catch(() => undefined);
}

/** What waits goes to her while she is here (`on`): words and files as one chat message, LiveKit's own attachments (each
 * file a byte stream the message names), which her agent keeps whole and reads (core/attachments.py). */
export function useSending(room: Room, on: boolean) {
  const { outbox, files, setFiles, edit, addingGif } = useConversationDraft();
  // (one object for a room: LiveKit makes its chat anew for a new one, and says so to the page, which then draws again)
  const options = useMemo(() => ({ room }), [room]);
  const { send } = useChat(options);
  const way = useRef(send);
  useLayoutEffect(() => {
    way.current = send;
  }, [send]);
  useEffect(() => {
    if (!on) return;
    outbox.here({
      send: ({ key, text, files, beside, note, at }) =>
        way.current(text, {
          attributes: {
            'viv.turn': key,
            ...(beside
              ? { 'viv.beside': beside }
              : { 'viv.ageMs': String(Math.max(0, Date.now() - at)) }),
            ...(note ? { 'viv.note': note, 'viv.noteAt': String(at) } : {}),
            ...(!beside &&
              files.some(isGif) &&
              (files.length === 1
                ? { 'viv.gif': '1' }
                : { 'viv.gifs': files.map((file) => (isGif(file) ? '1' : '0')).join('') })),
          },
          ...(files.length ? { attachments: files } : {}),
        }),
      receipts: () => givesReceipts(room),
      stop: () => stopHer(room),
    });
    return () => outbox.here(undefined);
  }, [on, room, outbox]);
  // A photo in the box goes along with what they say to her, as it does with the arrow: she is told that something lies
  // there, and asks for it once they have spoken (call/agent.py in_the_box). What they typed stays in the box.
  // A GIF, its caption and any files beside it wait for Send. An older speech request
  // must not take them or a replacement file with the same name.
  const offered = useMemo(
    () =>
      !edit && !addingGif && files.length && !files.some(isGif)
        ? { files, revision: crypto.randomUUID() }
        : { files: [], revision: '0' },
    [files, edit, addingGif]
  );
  const { revision } = offered;
  const box = useRef(offered);
  useLayoutEffect(() => {
    box.current = offered;
  }, [offered]);
  useEffect(() => {
    if (!on) return;
    let current = true;
    let retry: number | undefined;
    const tell = () => {
      void room.localParticipant.sendText(revision, { topic: 'viv.box' }).catch(() => {
        if (current) retry = window.setTimeout(tell, 1000);
      });
    };
    tell();
    return () => {
      current = false;
      window.clearTimeout(retry);
    };
  }, [room, on, revision]);
  useEffect(() => {
    room.registerRpcMethod('viv.box', async ({ callerIdentity, payload }) => {
      const [turn, asked] = payload.split(':');
      const { files, revision } = box.current;
      const caller = room.getParticipantByIdentity(callerIdentity);
      if (!files.length || caller?.kind !== ParticipantKind.AGENT) return '';
      if (!turn || asked !== revision) return '';
      box.current = { files: [], revision: '0' };
      setFiles([]);
      outbox.add('', files, turn);
      return '1';
    });
    return () => room.unregisterRpcMethod('viv.box');
  }, [room, outbox, setFiles]);
}
