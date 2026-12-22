'use client';

import {
  type ReactNode,
  createContext,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
} from 'react';
import { type Room, RoomEvent } from 'livekit-client';
import { PencilLine } from 'lucide-react';
import { nativePair, watchCallReturn } from '@/lib/native-call';
import { catchUpSuggestion } from './conversation-state';

// Keep an unsent draft with its live page, above the room's reconnect boundary. No browser
// storage, synchronization, upload or automatic retry. Closing this page releases the files.
function usePageDraft() {
  const [message, setMessage] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [notice, setNotice] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [sent, setSent] = useState(0); // attachment progress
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
    isSending,
    setIsSending,
    sent,
    setSent,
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
}: {
  children: ReactNode;
  room: Room;
  joining: boolean;
}) {
  const draft = usePageDraft();
  const pending = useRef(false);
  useLayoutEffect(() => {
    pending.current = joining || draft.isSending;
  }, [joining, draft.isSending]);
  useLayoutEffect(() => {
    if (!nativePair()) return;
    const guard = watchCallReturn(room, () => pending.current);
    room.on(RoomEvent.ConnectionStateChanged, guard.stateChanged);
    return () => {
      guard.dispose();
      room.off(RoomEvent.ConnectionStateChanged, guard.stateChanged);
    };
  }, [room]);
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
