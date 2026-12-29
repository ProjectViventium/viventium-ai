'use client';

import { type ReactNode, createContext, useEffect, useRef, useState } from 'react';
import { Check, Download, MoreHorizontal, RotateCcw, Share, Trash2 } from 'lucide-react';
import * as Popover from '@radix-ui/react-popover';
import { nativePair } from '@/lib/native-call';
import { noteName } from '@/lib/outbox';
import { useConversationDraft } from './conversation-draft';
import { NoteHold, type NotePress } from './note-player';

export type Clip = { bytes: Blob; url: string; name?: string };

// A call, spoken answer or recording takes priority over opening another app.
export const LiveAudio = createContext(false);
const dragDistance = 10;

function attachment({ bytes: blob, name: original }: Clip) {
  const type = blob.type.split(';')[0];
  const ext =
    { 'audio/mp4': 'm4a', 'audio/x-wav': 'wav', 'audio/mpeg': 'mp3' }[type] || type.split('/')[1];
  const name = type.startsWith('image/')
    ? 'Reaction'
    : type.startsWith('audio/')
      ? 'Voice note'
      : 'Video note';
  return new File([blob], original ?? name + '.' + ext, { type });
}

/** Forward through the system's destination chooser. Never publish a draft, room URL or transcript. */
export function NoteActions({
  turn,
  clip,
  busy,
  downloadOnly = false,
  children,
}: {
  turn?: string;
  clip: Clip;
  busy: boolean;
  downloadOnly?: boolean;
  children: ReactNode;
}) {
  const { outbox, unsent } = useConversationDraft();
  const failed = unsent.find((line) => line.key === turn && line.note && line.failed);
  const [open, setOpen] = useState(false);
  // Keep replaces Discard in place. Confirm in the Retry row so the menu stays the same size.
  const [discarding, setDiscarding] = useState('');
  const asks = !!failed && discarding === failed.key;
  useEffect(() => setDiscarding(''), [open, failed?.key]);
  useEffect(() => {
    if (open) window.vivFeedback?.('snap');
  }, [open]);
  const [error, setError] = useState(false);
  const hold = useRef<(NotePress & { timer: number; id: number; x: number; y: number }) | null>(
    null
  );
  const held = useRef(false);
  const touchSeek = useRef<EventTarget | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const cancel = () => {
    window.clearTimeout(hold.current?.timer);
    hold.current = null;
  };
  const abandon = (e: React.PointerEvent) => {
    if (hold.current?.id !== e.pointerId) return;
    held.current = true;
    cancel();
  };
  useEffect(() => {
    setOpen(false);
    return cancel;
  }, [busy, clip, failed?.key]);
  const file = open ? attachment(clip) : null;
  // During a call the phone can download a chat file, but cannot present the note picker.
  const saveToFiles = !downloadOnly && nativePair();
  const Body = clip.name ? 'span' : 'div';
  let share = false;
  if (!downloadOnly && file && typeof navigator.share === 'function') {
    try {
      share = !!navigator.canShare?.({ files: [file] });
    } catch {
      // An embedded browser can reject the capability check. Download is still available.
    }
  }
  return (
    <Body
      className="vx-note-body"
      onContextMenu={(e) => {
        if (busy) return;
        e.preventDefault();
        if (hold.current) {
          window.clearTimeout(hold.current.timer);
          held.current = true;
        }
        setOpen(true);
      }}
      onPointerDown={(e) => {
        if (!e.isPrimary) return;
        touchSeek.current = null;
        held.current = false;
        cancel();
        if (busy || e.button !== 0 || (e.target as Element).closest('.vx-more, .vx-actions'))
          return;
        hold.current = {
          id: e.pointerId,
          x: e.clientX,
          y: e.clientY,
          timer: window.setTimeout(() => {
            held.current = true;
            setOpen(true);
          }, 480),
        };
      }}
      onPointerMove={(e) => {
        const p = hold.current;
        if (!p || p.id !== e.pointerId || held.current) return;
        const dx = Math.abs(e.clientX - p.x);
        const dy = Math.abs(e.clientY - p.y);
        if (Math.hypot(dx, dy) > dragDistance) {
          held.current = true;
          if (dx >= dy) {
            cancel();
            if (!busy) p.seek?.();
          } else window.clearTimeout(p.timer);
        }
      }}
      onPointerCancel={abandon}
      onPointerUp={(e) => {
        const p = hold.current;
        if (p?.id !== e.pointerId) return;
        cancel();
        if (busy || held.current) return;
        if (p.tap) {
          held.current = true;
          // A quick swipe may finish before the first move event.
          if (Math.hypot(e.clientX - p.x, e.clientY - p.y) <= dragDistance) p.tap();
        } else if (p.seek) {
          p.seek();
          if (e.pointerType === 'touch') touchSeek.current = e.target;
        }
      }}
      onPointerLeave={abandon}
      onMouseDownCapture={(e) => {
        // iOS can send a mouse press after the range has already handled the touch.
        const afterSeek = e.target === touchSeek.current;
        touchSeek.current = null;
        if (
          held.current ||
          (document.activeElement instanceof HTMLTextAreaElement &&
            (afterSeek || (e.target as Element).closest('.vx-more, .vx-actions')))
        )
          e.preventDefault();
      }}
      onClickCapture={(e) => {
        // Delayed clicks can arrive during or after the next tap. Keyboard clicks have no count.
        if ((held.current || hold.current) && e.detail !== 0) {
          e.stopPropagation();
          e.preventDefault();
        }
      }}
    >
      <NoteHold.Provider value={hold}>{children}</NoteHold.Provider>
      <Popover.Root
        open={open && !busy}
        onOpenChange={(next) => {
          setOpen(next);
          setError(false);
        }}
      >
        <Popover.Trigger
          ref={trigger}
          type="button"
          className="vx-more"
          disabled={busy}
          aria-label="Media actions"
        >
          <MoreHorizontal size={17} />
        </Popover.Trigger>
        {file && (
          <Popover.Portal>
            <Popover.Content
              ref={panel}
              className="vx-actions"
              align="end"
              side="top"
              sideOffset={5}
              collisionPadding={{ top: 12, left: 12, right: 12, bottom: 84 }}
              aria-label="Media actions"
              onOpenAutoFocus={(e) => {
                e.preventDefault();
                // Moving focus closes the phone keyboard and shifts the menu under the next tap.
                if (document.activeElement instanceof HTMLTextAreaElement) return;
                panel.current
                  ?.querySelector<HTMLElement>('button,a')
                  ?.focus({ preventScroll: true });
              }}
              onInteractOutside={(e) => {
                if (held.current && trigger.current?.parentElement?.contains(e.target as Node))
                  e.preventDefault();
              }}
              onCloseAutoFocus={(e) => {
                e.preventDefault();
                if (!busy && document.activeElement === document.body)
                  trigger.current?.focus({ preventScroll: true });
              }}
            >
              {failed && !failed.otherMac && (
                <button
                  type="button"
                  aria-label={asks ? `Discard the ${noteName(failed)}?` : undefined}
                  onClick={() => (asks ? outbox.discard(failed.key) : outbox.retry(failed.key))}
                >
                  {asks ? <Trash2 size={17} /> : <RotateCcw size={17} />}
                  {asks ? 'Discard?' : 'Retry'}
                </button>
              )}
              {share && (
                <button
                  type="button"
                  onClick={async () => {
                    try {
                      await navigator.share({ files: [file] });
                      setOpen(false);
                    } catch (e) {
                      if ((e as Error)?.name !== 'AbortError') setError(true);
                    }
                  }}
                >
                  <Share size={17} />
                  Share or forward…
                </button>
              )}
              {error && <p role="status">Sharing failed. Try saving instead.</p>}
              <a
                href={saveToFiles ? clip.url + '#viv-note' : clip.url}
                download={file.name}
                onClick={() => setOpen(false)}
              >
                <Download size={17} />
                {saveToFiles ? 'Save to Files' : 'Download'}
              </a>
              {failed && (
                <button type="button" onClick={() => setDiscarding(asks ? '' : failed.key)}>
                  {asks ? <Check size={17} /> : <Trash2 size={17} />}
                  {asks ? 'Keep' : 'Discard'}
                </button>
              )}
            </Popover.Content>
          </Popover.Portal>
        )}
      </Popover.Root>
    </Body>
  );
}
