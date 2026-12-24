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
import { PencilLine } from 'lucide-react';
import { useChat } from '@livekit/components-react';
import { givesReceipts } from '@/lib/chat-receipt';
import { keepUnsent, nativePair, unsentBefore, watchCallReturn } from '@/lib/native-call';
import { Outbox } from '@/lib/outbox';
import { catchUpSuggestion } from './conversation-state';

// Keep a draft, and what was sent and is not hers yet (lib/outbox.ts), with their live page, above the room's reconnect
// boundary. A draft has no storage, synchronization or upload. Closing this page releases the files.
function usePageDraft() {
  const [message, setMessage] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [notice, setNotice] = useState('');
  const [outbox] = useState(() => new Outbox(unsentBefore()));
  const [unsent, setUnsent] = useState(outbox.lines);
  const [accepted, setAccepted] = useState(0); // completed message deliveries
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const caret = useRef<{ start: number; end: number } | null>(null);
  return {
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
  const { outbox, setUnsent, setAccepted, setNotice } = draft;
  useLayoutEffect(() => {
    pending.current = joining;
  }, [joining]);
  useEffect(() => {
    outbox.onChange = (lines, told, lost) => {
      setUnsent(lines);
      keepUnsent(lines);
      if (lost)
        setNotice(`${lost.map((file) => file.name).join(', ')}: could not be read. Not sent.`);
      if (told) setAccepted((count) => count + 1);
    };
    setUnsent(outbox.lines); // (a line typed before the page was drawn is in it already: lib/letters.ts)
    if (outbox.lines.length) keepUnsent(outbox.lines);
    const answer = (
      data: Uint8Array,
      sender?: RemoteParticipant,
      _kind?: unknown,
      topic?: string
    ) => {
      if (topic !== 'viv.chat.saved' || sender?.kind !== ParticipantKind.AGENT) return;
      outbox.told(new TextDecoder().decode(data));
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
  // crosses the boundary. Never persist its words, copy files or auto-submit.
  const busy = Boolean(draft.message || draft.files.length || draft.isSending);
  useLayoutEffect(() => {
    if (!nativePair()) return;
    window.vivDraft = busy;
    return () => {
      delete window.vivDraft;
    };
  }, [busy]);
  return <Draft.Provider value={draft}>{children}</Draft.Provider>;
}

export function useConversationDraft() {
  const draft = useContext(Draft);
  if (!draft) throw new Error('A conversation draft must belong to a page.');
  return draft;
}

/** What waits goes to her while she is here (`on`): words and files as one chat message, LiveKit's own attachments (each
 * file a byte stream the message names), which her agent keeps whole and reads (core/attachments.py). */
export function useSending(room: Room, on: boolean) {
  const { outbox } = useConversationDraft();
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
      send: ({ key, text, files }) =>
        way.current(text, {
          attributes: { 'viv.turn': key },
          ...(files.length ? { attachments: files } : {}),
        }),
      receipts: () => givesReceipts(room),
    });
    return () => outbox.here(undefined);
  }, [on, room, outbox]);
}

export function ConversationStarter({ recentPending }: { recentPending?: boolean }) {
  const { message, files, isSending, setMessage, caret, inputRef } = useConversationDraft();
  const suggestion = catchUpSuggestion(message, files.length, isSending);
  if (!suggestion) return null;
  return (
    <>
      {recentPending && (
        <p
          id="vx-recent-pending"
          role="status"
          className="text-center text-sm text-[var(--chat-soft)] [@media(max-height:540px)]:hidden"
        >
          Recent chats may still be loading.
        </p>
      )}
      <button
        type="button"
        className="vx-starter"
        title="Add this question to your draft"
        aria-describedby={recentPending ? 'vx-recent-pending' : undefined}
        onClick={() => {
          setMessage(suggestion);
          caret.current = { start: suggestion.length, end: suggestion.length };
          // A deliberate click or tap may focus the composer. No message is sent here.
          inputRef.current?.focus();
        }}
      >
        Catch me up on today <PencilLine size={15} aria-hidden />
      </button>
    </>
  );
}
