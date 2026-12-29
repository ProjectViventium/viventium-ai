'use client';

import { type RefObject, useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import {
  ChevronUp,
  Flame,
  FolderOpen,
  Frown,
  Heart,
  Laugh,
  PartyPopper,
  Search,
  Smile,
  ThumbsDown,
  ThumbsUp,
  X,
  Zap,
} from 'lucide-react';
import * as Popover from '@radix-ui/react-popover';
import { Button } from '@/components/ui/button';
import { onlineGifs } from '@/lib/gif-search';
import { GifPoster, useGifMotion } from './attached-files';
import { placeCaret, useConversationDraft } from './conversation-draft';
import { type FirstGif, GifPicker } from './gif-picker';

const gifs: Record<string, string> = {
  Heart: 'love like',
  Wave: 'hi hello',
  Wow: 'amazing surprise',
  Thanks: 'thank_you',
  Party: 'celebrate birthday',
  Thinking: 'hmm typing',
  Yes: 'okay done check',
  Laugh: 'lol haha funny',
  Night: 'moon sleep good_night',
};
const quick = [
  '❤️',
  '👍',
  '😂',
  '🔥',
  '🙌',
  '✨',
  '😊',
  '🙏',
  '🎉',
  '👏',
  '😁',
  '🤔',
  '😍',
  '🥹',
  '👌',
  '💯',
  '😅',
  '🤝',
  '👀',
  '😎',
  '🚀',
];
let recent: string[] = []; // session only
const moods = [
  ['Love', Heart],
  ['Yes', ThumbsUp],
  ['No', ThumbsDown],
  ['Celebrate', PartyPopper],
  ['Laugh', Laugh],
  ['Wow', Zap],
  ['Sad', Frown],
  ['Fire', Flame],
] as const;
type Index = Record<string, string[]>;

function emojiResults(index: Index, query: string, lately: string[]) {
  const all = new Set([...lately, ...quick, ...Object.keys(index)]);
  if (!query) return [...all];
  const exact = [],
    words = [],
    related = [];
  for (const glyph of all) {
    const names = index[glyph];
    const title = names?.[0];
    if (glyph === query || title === query) exact.push(glyph);
    else if (title?.includes(query) && title.split('_').includes(query)) words.push(glyph);
    else if (names?.some((word) => word.includes(query))) related.push(glyph);
  }
  return exact.concat(words, related);
}

export function Expressions({
  add,
  command,
  filter,
  caption,
  adding,
  first,
  endCommand,
  browse,
  disabled,
  editing = false,
  empty,
}: {
  add: (files: File[]) => void;
  command?: string;
  filter: (word: string) => void;
  caption: (error?: string, request?: AbortController) => void;
  adding: boolean;
  first: RefObject<FirstGif | null>;
  endCommand: () => void;
  browse: () => void;
  disabled: boolean;
  editing?: boolean;
  empty: boolean; // (nothing stands in the box)
}) {
  const { inputRef, caret, setMessage, setNotice, isSending } = useConversationDraft();
  const [picker, setPicker] = useState(false);
  const [tab, setTab] = useState<'emoji' | 'gif' | 'local'>('emoji');
  const inline = command !== undefined;
  const open = !disabled && (inline || picker);
  const gif = inline || tab !== 'emoji';
  const remote = inline || tab === 'gif';
  function setOpen(next: boolean) {
    setPicker(next);
    if (!next) {
      first.current?.cancel();
      setComposing(false);
      endCommand();
      setTab('emoji');
    }
  }
  const [animates] = useGifMotion();
  const [search, setSearch] = useState('');
  const [full, setFull] = useState(false);
  const drag = useRef<number | null>(null);
  const [composing, setComposing] = useState(false);
  const [limit, setLimit] = useState(70);
  const [index, setIndex] = useState<Index>({});
  const list = useRef<HTMLDivElement>(null);
  const searchBox = useRef<HTMLInputElement>(null);
  const returnHint = useId();
  const keyboard = useRef(false);
  const pending = useRef<AbortController | null>(null);
  const [lately, setLately] = useState(recent); // (no emoji changes its place while the tray is open)
  const putting = useRef(false);
  useLayoutEffect(() => () => pending.current?.abort(), [open, tab, search, inline, editing]);

  useEffect(() => {
    setPicker(false);
    setTab('emoji');
  }, [disabled, editing]);
  // The tray stays open from one emoji to the next. Sent is sent: it closes. So it does for the list of / and @ in its place.
  useEffect(() => {
    if (empty && isSending) setPicker(false);
  }, [empty, isSending]);
  useEffect(() => {
    const field = inputRef.current;
    if (!picker || !field) return;
    const typed = ({ data }: InputEvent) => {
      if (data === '/' || data === '@') setPicker(false);
    };
    field.addEventListener('beforeinput', typed);
    return () => field.removeEventListener('beforeinput', typed);
  }, [picker, inputRef]);
  useEffect(() => {
    if (!open || gif) return;
    void import('emojilib')
      .then(({ default: data }) => setIndex(data))
      .catch(() => setNotice('Emoji search is unavailable.'));
  }, [open, gif, setNotice]);
  useEffect(() => {
    if (!open) {
      setSearch('');
      setFull(false);
      setLately(recent);
    }
    list.current?.scrollTo(0, 0);
    setLimit(70);
  }, [search, gif, open]);

  function insert(emoji: string, key?: HTMLButtonElement) {
    const field = inputRef.current;
    if (!field) return;
    const { start, end } = caret.current ?? {
      start: field.selectionStart,
      end: field.selectionEnd,
    };
    // The phone's tray stands where its keyboard would come up: there the field changes without the focus.
    const phone = document.documentElement.hasAttribute('data-viv-phone');
    if (!phone) {
      putting.current = true;
      field.focus({ preventScroll: true });
      putting.current = false;
      field.setSelectionRange(start, end);
    }
    // The editing command preserves native undo in WebKit and Chromium.
    if (phone || !document.execCommand('insertText', false, emoji))
      field.setRangeText(emoji, start, end, 'end');
    setMessage(field.value);
    if (!phone) placeCaret(field, field.selectionEnd);
    caret.current = { start: field.selectionStart, end: field.selectionEnd };
    recent = [emoji, ...recent.filter((item) => item !== emoji)].slice(0, 14);
    // Picked with the keyboard, the next one is picked from the same place.
    if (key) {
      putting.current = true;
      key.focus({ preventScroll: true });
      putting.current = false;
    }
  }
  function attach(file: File) {
    add([file]);
    setOpen(false);
    inputRef.current?.focus({ preventScroll: true });
  }
  async function choose(name: string) {
    window.vivFeedback?.('snap');
    pending.current?.abort();
    const request = new AbortController();
    pending.current = request;
    caption(undefined, request);
    try {
      const response = await fetch('/reactions/' + name.toLowerCase() + '.gif', {
        signal: request.signal,
      });
      if (!response.ok) throw new Error();
      const blob = await response.blob();
      if (blob.type !== 'image/gif') throw new Error();
      if (request.signal.aborted) return;
      attach(new File([blob], name + '.gif', { type: blob.type }));
    } catch {
      if (!request.signal.aborted) {
        request.abort();
        setNotice('Could not open this GIF. Try a file instead.');
      }
    }
  }

  const query = search.trim().toLowerCase().replaceAll(' ', '_');
  const items =
    !open || remote
      ? []
      : gif
        ? Object.keys(gifs).filter(
            (name) => name.toLowerCase().includes(query) || gifs[name].includes(query)
          )
        : emojiResults(index, query, lately);
  const text = (command ?? search).trim();
  function expand(next: boolean) {
    if (next !== full) window.vivFeedback?.('snap');
    setFull(next);
    if (!next) searchBox.current?.blur();
  }
  function select(next: typeof tab) {
    if (next === tab) return;
    if (document.documentElement.hasAttribute('data-viv-phone')) {
      if (!full) window.vivFeedback?.('selection');
      expand(false);
    }
    setTab(next);
    setSearch('');
  }
  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          disabled={disabled}
          onMouseDown={(e) => e.preventDefault()}
          onClick={(e) => {
            keyboard.current = e.detail === 0;
          }}
          aria-label={editing ? 'Emoji' : 'Emoji and GIFs'}
        >
          <Smile />
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          side="top"
          align="end"
          sideOffset={14}
          collisionPadding={12}
          className="vx-expressions"
          aria-label="Choose a reaction"
          data-full={(remote && full) || undefined}
          data-inline={inline || undefined}
          data-remote={remote || undefined}
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            if (inline) return;
            const phone = document.documentElement.hasAttribute('data-viv-phone');
            if (keyboard.current || (!phone && !navigator.maxTouchPoints))
              searchBox.current?.focus({ preventScroll: true });
            else if (phone) inputRef.current?.blur();
          }}
          onEscapeKeyDown={() => {
            keyboard.current = true;
          }}
          onInteractOutside={(e) => {
            // Focus returns to the caption before the popover sees its new props, and goes to the field with each emoji.
            if (
              putting.current ||
              ((inline ||
                first.current?.pending() ||
                (pending.current && !pending.current.signal.aborted)) &&
                (e.target === inputRef.current ||
                  (e.target instanceof Element && e.target.closest('[data-pick-gif]'))))
            )
              e.preventDefault();
          }}
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            if (
              document.activeElement === document.body &&
              (keyboard.current || !navigator.maxTouchPoints)
            )
              inputRef.current?.focus({ preventScroll: true });
            keyboard.current = false;
          }}
        >
          <div className="vx-choices">
            {inline || (adding && remote) ? (
              <strong>
                GIFs <span>via GifSnap</span>
              </strong>
            ) : (
              <>
                <button type="button" aria-pressed={!gif} onClick={() => select('emoji')}>
                  Emoji
                </button>
                {!editing && onlineGifs && (
                  <button
                    type="button"
                    aria-pressed={remote}
                    onKeyDown={(event) => {
                      if (remote && event.key === 'ArrowDown') {
                        event.preventDefault();
                        first.current?.focus();
                      }
                    }}
                    onClick={() => select('gif')}
                  >
                    GIFs
                  </button>
                )}
                {!editing && (
                  <button
                    type="button"
                    aria-pressed={tab === 'local'}
                    onClick={() => select('local')}
                  >
                    {onlineGifs ? 'On device' : 'GIFs'}
                  </button>
                )}
              </>
            )}
            <Popover.Close aria-label="Close picker">
              <X size={17} />
            </Popover.Close>
          </div>
          {!inline && remote && !adding && (
            <span id={returnHint} hidden>
              Return picks the highlighted GIF.
            </span>
          )}
          <div className="vx-find">
            <button
              type="button"
              className="vx-lift"
              aria-label={full ? 'Collapse picker' : 'Expand picker'}
              aria-expanded={full}
              onPointerDown={(event) => {
                drag.current = event.clientY;
                event.currentTarget.setPointerCapture(event.pointerId);
              }}
              onPointerCancel={() => {
                drag.current = null;
              }}
              onPointerUp={(event) => {
                if (drag.current === null) return;
                const dy = event.clientY - drag.current;
                if (Math.abs(dy) > 18) {
                  drag.current = null;
                  expand(dy < 0);
                }
              }}
              onClick={(event) => {
                if (!event.detail || drag.current !== null) expand(!full);
                drag.current = null;
              }}
            >
              <ChevronUp size={20} />
            </button>
            {!inline && !(adding && remote) && (
              <label className="vx-query">
                <Search size={17} aria-hidden />
                <input
                  type="search"
                  ref={searchBox}
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  aria-label={gif ? 'Search GIFs' : 'Search emoji'}
                  aria-describedby={remote ? returnHint : undefined}
                  placeholder={
                    remote
                      ? full
                        ? 'Search GIFs'
                        : 'Search'
                      : gif
                        ? 'Search on device'
                        : 'Search emoji'
                  }
                  value={search}
                  onFocus={() => {
                    if (remote && document.documentElement.hasAttribute('data-viv-phone'))
                      setFull(true);
                  }}
                  onCompositionStart={() => setComposing(true)}
                  onCompositionEnd={() => setComposing(false)}
                  onKeyDown={(e) => {
                    if (!remote || e.nativeEvent.isComposing || e.keyCode === 229) return;
                    if (e.key !== 'Enter' && e.key !== 'ArrowDown') return;
                    e.preventDefault();
                    if (e.repeat && e.key === 'Enter') return;
                    if (e.key === 'Enter') first.current?.click();
                    else first.current?.focus();
                  }}
                  onChange={(e) => setSearch(e.currentTarget.value)}
                />
              </label>
            )}
            {remote && !adding && (
              <div role="group" aria-label="GIF reactions" className="vx-moods">
                {moods.map(([word, Icon]) => {
                  const active = text === word;
                  return (
                    <button
                      type="button"
                      key={word}
                      aria-label={word + ' GIFs'}
                      aria-pressed={active}
                      onClick={() => {
                        (inline ? filter : setSearch)(active ? '' : word);
                        window.vivFeedback?.('selection');
                      }}
                    >
                      <Icon size={19} strokeWidth={1.7} />
                    </button>
                  );
                })}
              </div>
            )}
          </div>
          {remote ? (
            !composing && (
              <GifPicker
                key={text}
                query={text}
                motion={animates}
                inline={inline}
                first={first}
                choose={attach}
                caption={caption}
                back={() => (inline ? inputRef : searchBox).current?.focus()}
              />
            )
          ) : (
            <div
              ref={list}
              className="vx-glyphs"
              data-gifs={gif || undefined}
              onScroll={({ currentTarget: box }) => {
                if (
                  limit < items.length &&
                  box.scrollHeight - box.scrollTop - box.clientHeight < 80
                )
                  setLimit(limit + 70);
              }}
            >
              {items.slice(0, limit).map((name) =>
                gif ? (
                  <button
                    key={name}
                    type="button"
                    onClick={() => void choose(name)}
                    aria-label={name + ' GIF'}
                  >
                    {animates ? (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        alt={name}
                        width="120"
                        height="84"
                        src={'/reactions/' + name.toLowerCase() + '.gif'}
                      />
                    ) : (
                      <GifPoster src={'/reactions/' + name.toLowerCase() + '.gif'} />
                    )}
                  </button>
                ) : (
                  <button
                    key={name}
                    type="button"
                    onClick={(e) => insert(name, e.detail ? undefined : e.currentTarget)}
                    aria-label={index[name]?.[0]?.replaceAll('_', ' ') ?? name}
                  >
                    {name}
                  </button>
                )
              )}
              {!items.length && <span role="status">No matches</span>}
            </div>
          )}
          {gif && (
            <div className="vx-gif-footer">
              <button
                type="button"
                className="vx-browse"
                aria-label="Choose a GIF from files"
                onClick={() => {
                  if (!inline) setOpen(false);
                  browse();
                }}
              >
                <FolderOpen size={18} /> <span>From files</span>
              </button>
              {remote && !adding && !inline && <span>GifSnap</span>}
            </div>
          )}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
