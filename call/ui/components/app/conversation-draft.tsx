'use client';

import {
  type ReactNode,
  createContext,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { ParticipantKind, type RemoteParticipant, type Room, RoomEvent } from 'livekit-client';
import { useChat } from '@livekit/components-react';
import { givesReceipts } from '@/lib/chat-receipt';
import {
  keepUnsent,
  leftBefore,
  nativePair,
  unsentBefore,
  watchCallReturn,
} from '@/lib/native-call';
import { Outbox } from '@/lib/outbox';

// Keep a draft, and what was sent and is not hers yet (lib/outbox.ts), with their live page, above the room's reconnect
// boundary. A draft has no storage, synchronization or upload. Closing this page releases the files.
function usePageDraft() {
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
  const [notice, setNotice] = useState(
    lost.length
      ? `${lost.join(', ')}: not sent. Please add ${lost.length > 1 ? 'them' : 'it'} again.`
      : ''
  );
  const [outbox] = useState(() => new Outbox(unsentBefore()));
  const [unsent, setUnsent] = useState(outbox.lines);
  const [accepted, setAccepted] = useState(0); // completed message deliveries
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const caret = useRef<{ start: number; end: number } | null>(null);
  return {
    left,
    message,
    setMessage,
    files,
    setFiles,
    notice,
    setNotice,
    outbox,
    unsent,
    setUnsent,
    isSending: unsent.length > 0,
    isLeaving: unsent.some((line) => !line.later), // (one kept for later is not on its way yet)
    accepted,
    setAccepted,
    caret,
    inputRef,
  };
}

const Draft = createContext<ReturnType<typeof usePageDraft> | null>(null);

export function ConversationDraft({
  children,
  room,
  joining,
  onWaits,
}: {
  children: ReactNode;
  room: Room;
  joining: boolean;
  onWaits: (sent: boolean) => void;
}) {
  const draft = usePageDraft();
  const pending = useRef(false);
  const { outbox, setUnsent, setAccepted, setNotice, message, files, unsent, notice } = draft;
  // (kept until they do something with them, so a page that is drawn anew once more still has them)
  const left = useRef(draft.left);
  const [stored, setStored] = useState(left.current.length > 0); // (the box stands as the next page's would begin)
  const again = useRef({ message, files, notice });
  const now = useRef(again.current);
  useEffect(() => {
    const was = again.current;
    now.current = { message, files, notice };
    if (!left.current.length) return;
    if (message === was.message && files === was.files && notice === was.notice) return;
    left.current = [];
    setStored(false);
    keepUnsent(outbox.lines);
  }, [message, files, notice, outbox]);
  // An app that is put away, or goes to another Mac's code, asks for what stands in the box (Shell.keepBox): iOS may end the
  // page behind the app. The words come back into the box, never sent by themselves; of a file only what it was called.
  useEffect(() => {
    const keep = () => {
      if (!nativePair() || !window.vivKeeps) return;
      const { message: text, files: added } = now.current;
      if (!left.current.length && (text || added.length)) {
        const names = added.map((file) => file.name);
        left.current = [{ key: 'box', text, at: Date.now(), names }];
        again.current = now.current;
        setStored(true);
      }
      keepUnsent(outbox.lines, left.current);
    };
    window.addEventListener('viv:keep', keep);
    return () => window.removeEventListener('viv:keep', keep);
  }, [outbox]);
  useLayoutEffect(() => {
    pending.current = joining;
  }, [joining]);
  useEffect(() => {
    outbox.onChange = (lines, told, lost) => {
      setUnsent(lines);
      keepUnsent(lines, left.current);
      if (lost)
        setNotice(`${lost.map((file) => file.name).join(', ')}: could not be read. Not sent.`);
      if (told) setAccepted((count) => count + 1);
    };
    setUnsent(outbox.lines); // (a line typed before the page was drawn is in it already: lib/letters.ts)
    if (outbox.lines.length) keepUnsent(outbox.lines, left.current);
    const answer = (
      data: Uint8Array,
      sender?: RemoteParticipant,
      _kind?: unknown,
      topic?: string
    ) => {
      if (sender?.kind !== ParticipantKind.AGENT) return;
      if (topic === 'viv.chat.saved') outbox.told(new TextDecoder().decode(data));
      if (topic === 'viv.chat.working') outbox.working(new TextDecoder().decode(data));
    };
    room.on(RoomEvent.DataReceived, answer);
    return () => {
      room.off(RoomEvent.DataReceived, answer);
    };
  }, [room, outbox, setUnsent, setAccepted, setNotice]);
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
  const busy = Boolean(draft.message || draft.files.length || draft.isSending);
  useLayoutEffect(() => {
    if (!nativePair()) return;
    window.vivDraft = busy;
    window.vivHolds = Boolean(
      (message && !stored) ||
        files.length ||
        unsent.some((line) => line.files.length || !window.vivKeeps)
    );
    return () => {
      delete window.vivDraft;
      delete window.vivHolds;
    };
  }, [busy, message, stored, files, unsent]);
  return <Draft.Provider value={draft}>{children}</Draft.Provider>;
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
  const { outbox, files, setFiles } = useConversationDraft();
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
      send: ({ key, text, files, beside }) =>
        way.current(text, {
          attributes: { 'viv.turn': key, ...(beside ? { 'viv.beside': beside } : {}) },
          ...(files.length ? { attachments: files } : {}),
        }),
      receipts: () => givesReceipts(room),
      stop: () => stopHer(room),
    });
    return () => outbox.here(undefined);
  }, [on, room, outbox]);
  // A photo in the box goes along with what they say to her, as it does with the arrow: she is told that something lies
  // there, and asks for it once they have spoken (call/agent.py in_the_box). What they typed stays in the box.
  const box = useRef(files);
  useLayoutEffect(() => {
    box.current = files;
  }, [files]);
  const lies = files.length > 0;
  const told = useRef<boolean>(undefined); // (said once at every coming, also that the box is empty)
  useEffect(() => {
    if (!on) told.current = undefined;
    if (!on || lies === told.current) return;
    told.current = lies;
    void room.localParticipant.sendText(lies ? '1' : '0', { topic: 'viv.box' }).catch(() => {});
  }, [room, on, lies]);
  useEffect(() => {
    room.registerRpcMethod('viv.box', async ({ callerIdentity, payload }) => {
      const files = box.current;
      const caller = room.getParticipantByIdentity(callerIdentity);
      if (!files.length || caller?.kind !== ParticipantKind.AGENT) return '';
      box.current = [];
      setFiles([]);
      outbox.add('', files, payload);
      return '1';
    });
    return () => room.unregisterRpcMethod('viv.box');
  }, [room, outbox, setFiles]);
}
