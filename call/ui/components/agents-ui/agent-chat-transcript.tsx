'use client';

import {
  type ComponentProps,
  type RefObject,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { Pencil } from 'lucide-react';
import { Streamdown, defaultRemarkPlugins, parseMarkdownIntoBlocks } from 'streamdown';
import { type AgentState, type ReceivedMessage } from '@livekit/components-react';
import { AgentChatIndicator } from '@/components/agents-ui/agent-chat-indicator';
import type { SentFile } from '@/components/app/attached-files';
import { ChatMedia, SentFiles } from '@/components/app/chat-media';
import { useStartEdit } from '@/components/app/conversation-draft';
import { FileLink, OfferedInReply } from '@/components/app/file-link';
import { NoteCaption } from '@/components/app/note-caption';
import { useWordMenu } from '@/components/app/use-word-menu';
import { type ApprovalReply, EDGE, WorkerApproval } from '@/components/app/worker-approval';
import { Bubble, BubbleContent } from '@/components/ui/bubble';
import { Marker, MarkerContent, MarkerIcon } from '@/components/ui/marker';
import { Message, MessageContent } from '@/components/ui/message';
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
  useMessageScroller,
} from '@/components/ui/message-scroller';
import { numbersAsText } from '@/lib/her-numbers';
import { tagsAsText } from '@/lib/her-tags';
import type { Said } from '@/lib/native-call';
import { nativePair } from '@/lib/native-call';
import { videoCovers } from '@/lib/note-recorder';
import { elsewhere, fileLabel, fileOnlyAnswer, replyFiles } from '@/lib/offered-once';
import { isSpoken } from '@/lib/one-bubble';
import { isGif } from '@/lib/outbox';
import { cn } from '@/lib/shadcn/utils';
import { speechStatus } from '@/lib/speech-status';
import { begins, firstWhole } from '@/lib/whole-lines';

// Every line break she wrote is a line break on screen. Markdown reads a single one inside a paragraph or a list item
// as a space; this turns each into a real break, after Streamdown's own steps (GFM, math, CJK). Her code keeps its own
// lines (code is not text here), and markdown's own line breaks around a list's paragraphs and nested lists stay unseen,
// so her lists look as they always did (keeping every line break in a list item's layout broke them).
type MarkdownNode = {
  type: string;
  value?: string;
  url?: string;
  alt?: string;
  children?: MarkdownNode[];
  data?: { hProperties?: Record<string, string> };
};
function plainArtifactLinks() {
  const visit = (node: MarkdownNode) => {
    if (!node.children) return;
    node.children = node.children.flatMap((child) => {
      visit(child);
      if (!child.url?.startsWith('artifact_sha256:')) return [child];
      if (child.type === 'link') return child.children ?? [];
      if (child.type === 'image') return [{ type: 'text', value: child.alt ?? '' }];
      return [child];
    });
  };
  return visit;
}
// A file link of hers that stands alone in its paragraph (her offer's own row, or a line that is only a link) is marked,
// so a link to a file she never offered is left out there instead of standing as a "Download ..." line that downloads
// nothing (file-link.tsx). Inside her sentence it stays her label, so the sentence still reads.
function markLoneFileLinks() {
  const visit = (node: MarkdownNode) => {
    for (const child of node.children ?? []) {
      if (child.type === 'paragraph') {
        const tail = child.children?.at(-1);
        if (tail?.type === 'text' && tail.value) tail.value = fileLabel(tail.value);
        const parts = (child.children ?? []).filter(
          (part) => part.type !== 'break' && !(part.type === 'text' && !part.value?.trim())
        );
        const [link] = parts;
        if (parts.length === 1 && link.type === 'link' && link.url?.startsWith('#viv-file-'))
          link.data = {
            ...link.data,
            hProperties: { ...link.data?.hProperties, 'data-alone': 'true' },
          };
      }
      visit(child);
    }
  };
  return (tree: MarkdownNode) => visit(tree);
}
function keepLineBreaks() {
  const visit = (node: MarkdownNode) => {
    if (!node.children) return;
    node.children = node.children.flatMap((child) => {
      if (child.type !== 'text' || !child.value?.includes('\n')) {
        visit(child);
        return [child];
      }
      return child.value
        .split('\n')
        .flatMap((part, n) => [
          ...(n ? [{ type: 'break' }] : []),
          ...(part ? [{ type: 'text', value: part }] : []),
        ]);
    });
  };
  return (tree: MarkdownNode) => visit(tree);
}
const HER_MARKDOWN = [
  ...Object.values(defaultRemarkPlugins),
  tagsAsText,
  plainArtifactLinks,
  numbersAsText,
  markLoneFileLinks,
  keepLineBreaks,
];

const PARTS = { a: FileLink };
const NONE: string[] = [];
const noParts = () => NONE; // (it is handed one part, and would draw it a second time to look for more)

/** Her words, drawn in the same picture they come in, part by part, so that a part that is finished is not read again.
 *  (Streamdown's own way for words still being written begins every line empty and fills it in a moment later.) */
function HerWords({ children }: { children: string }) {
  const parts = useMemo(
    () => parseMarkdownIntoBlocks(children).filter((part) => part.trim()),
    [children]
  );
  return (
    <div className="space-y-4 whitespace-normal [&>:has(>[data-streamdown^=heading])]:mb-2">
      {parts.map((part, n) => (
        <Streamdown
          key={n}
          mode="static"
          // This control exports the displayed code. Only FileLink has a published file.
          className="[&_[data-streamdown=code-block-download-button]]:inline-flex [&_[data-streamdown=code-block-download-button]]:items-center [&_[data-streamdown=code-block-download-button]]:gap-1.5 [&_[data-streamdown=code-block-download-button]]:text-xs [&_[data-streamdown=code-block-download-button]]:after:content-['Save_inline_copy']"
          components={PARTS}
          parseIncompleteMarkdown={false}
          parseMarkdownIntoBlocksFn={noParts}
          remarkPlugins={HER_MARKDOWN}
        >
          {part}
        </Streamdown>
      ))}
    </div>
  );
}

function approvalCode(message: ReceivedMessage): string {
  if (message.attributes?.['viv.approval'] !== '3') return '';
  try {
    const code = JSON.parse(message.message)?.approval?.code;
    return typeof code === 'string' ? code : '';
  } catch {
    return '';
  }
}

/** The lines as they came. On a page opened again, which has no card of a request, the word said on that card stands with what
 * was asked, in one line, as in her record: never a bare 'I did not do it'. And one request is one card: shown again on a page
 * that still has the first (a phone back after a lock, its call going on), the newest stands. */
export function withWhatWasAsked(messages: ReceivedMessage[]): ReceivedMessage[] {
  const codes = messages.map(approvalCode);
  const cards = new Map(codes.map((code, at) => [code, at]));
  const once = messages.filter((_, at) => !codes[at] || cards.get(codes[at]) === at);
  return once.map((m) => {
    const asked = !m.from?.isLocal && m.attributes?.['viv.approval.asked'];
    return !asked ||
      cards.has(m.attributes!['viv.approval.code']) ||
      m.message === 'No longer needed.'
      ? m
      : { ...m, message: `${asked} ${m.message}` };
  });
}

/**
 * Props for the AgentChatTranscript component.
 */
export interface AgentChatTranscriptProps
  extends ComponentProps<'div'>,
    ComponentProps<typeof MessageScrollerProvider>,
    ComponentProps<typeof MessageScrollerViewport>,
    ComponentProps<typeof MessageScrollerContent> {
  /**
   * Whether to automatically scroll to the bottom of the transcript when new messages are added.
   * @defaultValue true
   */
  autoScroll?: boolean;
  /** The latest confirmed local chat send in this session, excluding loaded history. */
  localSendId?: string;
  /** Their newest spoken line in this session, excluding loaded history. */
  localSpokenId?: string;
  onApprovalReply?: ApprovalReply;
  localCard?: (hold: (held: boolean) => void) => React.ReactNode;
  /**
   * The scroll anchor to use when auto-scrolling.
   * @defaultValue false
   */
  scrollAnchor?: boolean | 'user' | 'other' | 'any';
  /**
   * The scroll button render function
   */
  scrollButtonRender?: ComponentProps<typeof MessageScrollerButton>['render'];
  /**
   * The scroll button behavior
   */
  scrollButtonBehavior?: ComponentProps<typeof MessageScrollerButton>['behavior'];
  /**
   * The scroll button direction
   */
  scrollButtonDirection?: ComponentProps<typeof MessageScrollerButton>['direction'];
  /**
   * The current state of the agent. When 'thinking', displays a loading indicator.
   */
  agentState?: AgentState;
  /** She is here, and what they sent last is not with her yet. */
  waiting?: boolean;
  /**
   * Array of messages to display in the transcript.
   * @defaultValue []
   */
  messages?: ReceivedMessage[];
  /**
   * Additional CSS class names to apply to the conversation container.
   */
  className?: string;
}

const VIEW = '.vx-thread [data-slot="message-scroller-viewport"]';
const WORDS = '[data-slot="message-scroller-content"]';

function inView(one: Element) {
  const view = document.querySelector(VIEW)?.getBoundingClientRect();
  const at = one.getBoundingClientRect();
  return !!view && at.bottom > view.top && at.top < view.bottom;
}

const notes = () => [...document.querySelectorAll(`${VIEW} [data-note]`)].filter(inView);

/** Whether the Details of an open request, or a note, are open in the view, so that they are being read. `atEnd`: they went
 *  to the end, where a note holds them only in the last line. */
function readsDetails(atEnd = false) {
  // (a line of the talk has a name; the row 'Thinking...' has none)
  const last = [...document.querySelectorAll(`${VIEW} [data-message-id]`)].at(-1);
  return (
    [...document.querySelectorAll(`${VIEW} [data-worker-approval~="open"] details[open]`)].some(
      inView
    ) || notes().some((note) => !atEnd || !!last?.contains(note))
  );
}

/** The talk glides to its newest line, in ms. The scroll itself is done at once, so whoever measures it finds its end; its lines
 *  go the way on the screen, cut off by the talk's own box (conversation.css), so it is never measured higher than it is. */
const GLIDE = 180;
let gliding: Animation[] = [];

/** How far the lines still are from their place, in px. */
function glided() {
  const line = gliding
    .filter((one) => one.playState === 'running')
    .map((one) => (one.effect as KeyframeEffect).target)
    .find((one) => one?.isConnected);
  return line ? new DOMMatrixReadOnly(getComputedStyle(line).transform).m42 : 0;
}

/** Where the talk was put by itself as a request was answered: that move is nobody's hand. */
let put = -1;

function endGlide() {
  gliding.forEach((one) => one.cancel());
  gliding = [];
  document.querySelector(`${VIEW} [data-glides]`)?.removeAttribute('data-glides');
}

function glide(view: HTMLElement, by: number) {
  const words = view.querySelector<HTMLElement>('[data-slot="message-scroller-content"]');
  const from = by + glided();
  endGlide();
  if (!words) return;
  words.dataset.glides = '';
  const way = [{ transform: `translateY(${from}px)` }, { transform: 'none' }];
  // A short line can arrive fast. A media-sized step needs room to accelerate, too.
  const timing =
    from > 80
      ? { duration: GLIDE + 40, easing: 'cubic-bezier(0.32, 0.16, 0.4, 1)' }
      : { duration: GLIDE, easing: 'cubic-bezier(0.16, 1, 0.3, 1)' };
  // (one kept for later stands still at the end as her words grow by a line above it. More would go through it: then it goes along)
  gliding = [...words.querySelectorAll('[data-slot="message-scroller-item"]')]
    .slice(-NEWEST)
    .filter((line) => from > 40 || !line.querySelector('[data-later]'))
    .map((line) => line.animate(way, timing));
  const mine = gliding;
  const last = mine.at(-1);
  if (last) last.onfinish = () => mine === gliding && endGlide();
}

// Reading older messages pauses automatic scrolling. An explicit Send resumes the
// scroller's own follow mode once. Incoming words and history never move a reader.
// onBack: a reader came back to the end while the page stands still.
function FollowLocalSend({
  id,
  follow,
  away,
  onAway,
  onBack,
  onUp,
}: {
  id?: string;
  follow: boolean;
  away: RefObject<boolean>;
  onAway: () => void;
  onBack: () => void;
  onUp: () => void;
}) {
  const { scrollToEnd } = useMessageScroller();
  const previous = useRef(id);
  // The scroller takes every move up with something below it for a reader who scrolled away. A row drawn late moves the view
  // up as well (ui/message-scroller.tsx: counted as 10rem, drawn lower, then growing to its words), and the answer came in
  // below the edge. Only a reader ends the following: a hand on it, or a move while no height changed.
  // The iPhone has no scroll bar: there no move is a reader's before the first touch. Its view shrinks in stages for the
  // keyboard, and who was at the end stays there; who reads further up, in a question's Details too, stays where they are.
  const following = useRef(true);
  const on = useRef(follow);
  on.current = follow;
  useLayoutEffect(() => {
    const viewport = document.querySelector<HTMLElement>(VIEW);
    if (!viewport) return;
    const phone = Boolean(nativePair());
    const size = () => `${viewport.scrollHeight} ${viewport.clientHeight}`;
    const end = () => viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 12;
    let top = viewport.scrollTop;
    let was = size();
    let stood = end();
    let height = viewport.clientHeight;
    let rested = true; // (at the end before the keyboard began to move the view)
    let hand = -Infinity;
    let touched = !phone;
    const keep = (always = false) => {
      // Enlarging a video also resizes the viewport. Keep the chosen clip in view.
      if (
        (always || on.current) &&
        following.current &&
        viewport.clientHeight &&
        !end() &&
        !viewport.querySelector('.vx-movie[data-wide]')
      )
        scrollToEnd({ behavior: 'instant' });
    };
    const moved = () => {
      const up = viewport.scrollTop < top;
      const theirs = touched && (was === size() || performance.now() - hand < 300);
      if (was === size()) drawn = viewport.scrollTop;
      top = viewport.scrollTop;
      was = size();
      if (end() && !stood && !on.current) onBack();
      stood = end();
      if (stood) {
        following.current = true;
        away.current = false;
      } else if (up && theirs) {
        // (in the free room below a request the lines end in view, and the scroller takes them for somebody at the end. Its
        // Details move the talk by themselves as they open, and so does its answer: no hand went up there)
        if (viewport.scrollTop !== put && !readsDetails())
          away.current = !!viewport
            .querySelector<HTMLElement>(WORDS)
            ?.style.getPropertyValue('--room');
        if (away.current && on.current) onAway();
        if (!on.current) onUp();
        following.current &&= !on.current && readsDetails(); // (held: back to its name, to close it)
      } else if (up) keep();
      rested = end() || (rested && height !== viewport.clientHeight);
    };
    // (a line that stays, by its place among the lines: older ones that come in above it move nothing on the screen. Not one kept
    // for later, which goes down with each word above it)
    const newest = () =>
      [...viewport.querySelectorAll<HTMLElement>('[data-message-id]')].findLast(
        (one) => !one.querySelector('[data-later]')
      );
    let line = newest();
    let place = line?.offsetTop ?? 0;
    let drawn = viewport.scrollTop;
    const goes = (resized: boolean) => {
      const by = line?.isConnected ? viewport.scrollTop - drawn - (line.offsetTop - place) : 0;
      // (a request that waits stands still, and nothing glides under a hand that is about to press)
      const still = viewport.querySelector('[data-worker-approval~="open"], [data-pinned]');
      const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (by > 1 && by < viewport.clientHeight && end() && !resized && !still && !calm)
        glide(viewport, by);
      else if (by < -1 || still) endGlide();
      line = newest();
      place = line?.offsetTop ?? 0;
      drawn = viewport.scrollTop;
    };
    const observer = new ResizeObserver(() => {
      const resized = height !== viewport.clientHeight;
      const keyboard = phone && resized;
      height = viewport.clientHeight;
      was = size();
      keep(keyboard && rested);
      goes(resized);
      // (the lines below a held request fade in this very picture, not one later: components/app/worker-approval.tsx)
      if (viewport.querySelector('[data-pinned]')) viewport.dispatchEvent(new Event('scroll'));
      stood = end();
      if (!keyboard && !on.current) rested = stood;
    });
    observer.observe(viewport);
    if (viewport.firstElementChild) observer.observe(viewport.firstElementChild);
    const touch = (event: Event) => {
      // Opening a control can shrink the composer and clamp scrollTop before
      // the next resize. Only a press on the viewport can grab its scrollbar.
      const activate =
        event instanceof KeyboardEvent && (event.key === 'Enter' || event.key === ' ');
      if ((event.type === 'pointerdown' || activate) && event.target !== viewport) return;
      hand = performance.now();
    };
    const first = () => (touched = true);
    const hands = ['wheel', 'touchmove', 'pointerdown', 'keydown'];
    hands.forEach((one) => viewport.addEventListener(one, touch, { passive: true }));
    const firsts = ['pointerdown', 'touchstart', 'wheel', 'keydown'];
    firsts.forEach((one) =>
      document.addEventListener(one, first, { capture: true, passive: true })
    );
    viewport.addEventListener('scroll', moved, { passive: true });
    return () => {
      observer.disconnect();
      hands.forEach((one) => viewport.removeEventListener(one, touch));
      firsts.forEach((one) => document.removeEventListener(one, first, { capture: true }));
      viewport.removeEventListener('scroll', moved);
    };
  }, [scrollToEnd, away, onAway, onBack, onUp]);
  // (let go again, it goes to what was said meanwhile, unless they have moved on themselves)
  const held = useRef(false);
  useEffect(() => {
    if (follow && held.current && following.current) scrollToEnd({ behavior: 'instant' });
    held.current = !follow;
  }, [follow, scrollToEnd]);
  useLayoutEffect(() => {
    if (!id || previous.current === id) return;
    previous.current = id;
    following.current = true;
    away.current = false;
    scrollToEnd({ behavior: 'instant' });
  }, [id, away, scrollToEnd]);
  return null;
}

/** Help's card grows by the person's own press, and the talk follows only what is said in it: Send would stand under the lower
 *  fade. As it comes and as it grows its end is brought above that, unless they read further up. */
function InSight({ children }: { children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const card = box.current;
    const view = card?.closest(VIEW);
    if (!card || !view) return;
    let tall = 0;
    const look = new ResizeObserver(() => {
      const { top, height } = card.getBoundingClientRect();
      const below = view.scrollHeight - view.scrollTop - view.clientHeight;
      if (
        height > tall &&
        (tall ? top < view.getBoundingClientRect().bottom : below < height + 120)
      )
        card.scrollIntoView({ block: 'nearest' });
      tall = height;
    });
    look.observe(card);
    return () => look.disconnect();
  }, []);
  return (
    <div ref={box} className="scroll-mb-12">
      {children}
    </div>
  );
}

/** So much of a high talk is left free below a request as it comes, in px: more than what is said to it as a rule. */
const ROOM = 240;

/** A request takes its place at the talk's upper edge as it comes, and what follows it finds its room below: neither
 *  'Thinking...' nor a line of hers moves its buttons, and with lines enough it is held there (conversation.css). The room stays
 *  when it is answered, until the talk has filled it: nothing moves at the press either. In a lower talk (a phone's keyboard came
 *  up, a smaller window) it is as much smaller, and where the lines end higher (Details closed, a wider window) it begins
 *  higher, so its end never shows the free room alone. */
function RoomBelow() {
  const kept = useRef<HTMLElement>(undefined); // (the request it was made for)
  const met = useRef(new WeakSet<Element>()); // (one that came while another waited keeps its place when that one is answered)
  const at = useRef(0); // (where the talk stood in the last picture)
  const rests = useRef<number>(undefined); // (answered: where the talk stands at its end)
  const look = useRef(() => {});
  look.current = () => {
    const view = document.querySelector<HTMLElement>(VIEW);
    const words = view?.querySelector<HTMLElement>(WORDS);
    if (!view || !words) return;
    // (at its end the talk stands no lower than `from`, and is no higher than `most`)
    const room = (from: number, most: number) => {
      words.style.setProperty('--room-from', `${Math.round(from)}px`);
      words.style.setProperty('--room', `${Math.round(most)}px`);
    };
    const waits = [...words.querySelectorAll('[data-worker-approval~="open"]')];
    if (waits.length) endGlide();
    const item = waits[0]?.closest<HTMLElement>('[data-slot="message-scroller-item"]');
    if (item && !met.current.has(waits[0])) {
      kept.current = item;
      rests.current = undefined;
    }
    waits.forEach((one) => met.current.add(one));
    if (!kept.current) return;
    if (!kept.current.isConnected) {
      kept.current = undefined;
      words.style.removeProperty('--room');
    } else if (item !== kept.current) {
      const over = !!kept.current.dataset.room;
      delete kept.current.dataset.room;
      if (over) rests.current = at.current; // (answered: as high as it was, whatever of the request is gone now)
      const last = [...words.querySelectorAll('[data-message-id]')].at(-1)?.getBoundingClientRect();
      if (rests.current === undefined || !last) return;
      // (of the last line so much stands in view: all of a short one, half a talk of a long one)
      const seen = EDGE + Math.min(last.height, view.clientHeight / 2);
      const most = last.bottom - words.getBoundingClientRect().top - seen;
      const rest = Math.max(0, Math.min(rests.current, most));
      if (over || rest < rests.current) room(rest, rest + view.clientHeight);
      if (over) {
        view.scrollTop = rest;
        put = view.scrollTop;
      }
      rests.current = rest;
    } else if (item.querySelector('details[open]')) {
      // (its room is still there when they are closed)
    } else if (item.hasAttribute('data-goes-by')) {
      words.style.removeProperty('--room');
    } else {
      item.dataset.room = '1';
      const before = item.previousElementSibling?.getBoundingClientRect().bottom;
      const style = getComputedStyle(words);
      const top =
        before === undefined
          ? parseFloat(style.paddingTop)
          : before - words.getBoundingClientRect().top + parseFloat(style.rowGap);
      room(top - EDGE, top + item.offsetHeight + ROOM);
    }
  };
  // (with every line that comes, before it is drawn; and where the window or a line above has another size)
  useLayoutEffect(() => look.current());
  useLayoutEffect(() => {
    const view = document.querySelector<HTMLElement>(VIEW);
    if (!view) return;
    const stood = () => {
      at.current = view.scrollTop;
      if (rests.current !== undefined) look.current();
    };
    const sized = new ResizeObserver(() => look.current());
    sized.observe(view);
    view.addEventListener('scroll', stood, { passive: true });
    return () => {
      sized.disconnect();
      view.removeEventListener('scroll', stood);
    };
  }, []);
  return null;
}

/** Once the talk stands still, no line stands cut under her face (lib/whole-lines.ts). A pinned request has an edge of its own. */
function WholeLines() {
  useLayoutEffect(() => {
    const view = document.querySelector<HTMLElement>(VIEW);
    if (!view) return;
    const look = () => {
      const held = view.querySelector('[data-pinned]'); // (a request that waits: the talk is seen from below it)
      // (while the lines glide: for the place they go to)
      const edge = held
        ? held.getBoundingClientRect().bottom
        : view.getBoundingClientRect().top + glided();
      const lines: Array<[number, number]> = [];
      const range = document.createRange();
      if (view.scrollTop > 0)
        for (const item of view.querySelectorAll("[data-slot='message-scroller-item']")) {
          const at = item.getBoundingClientRect();
          if (item === held || at.bottom < edge) continue;
          if (at.top > edge + 100) break;
          const words = document.createTreeWalker(item, NodeFilter.SHOW_TEXT);
          while (words.nextNode()) {
            const parent = words.currentNode.parentElement!;
            if (parent.closest('details:not([open]) > :not(summary), .vx-caption [inert]'))
              continue;
            // Keep the whole player or disclosure above the fade, including the area above its text.
            const control = parent.closest('.vx-note, .vx-caption > button');
            if (control) {
              const box = control.getBoundingClientRect();
              if (box.top >= edge) lines.push([box.top - edge, box.bottom - edge]);
              continue;
            }
            const limit = parent.classList.contains('line-clamp-3')
              ? parent.getBoundingClientRect().bottom
              : Infinity;
            range.selectNodeContents(words.currentNode);
            const bubble = parent
              .closest(
                "[data-slot='bubble']:not([data-variant='ghost']) > [data-slot='bubble-content']"
              )
              ?.getBoundingClientRect().top;
            for (const one of range.getClientRects())
              if (one.width > 1 && one.top < limit)
                lines.push([begins(one.top, one.bottom, bubble) - edge, one.bottom - edge]);
          }
        }
      const from = firstWhole(lines);
      if (from) view.style.setProperty('--whole', `${from}px`);
      else view.style.removeProperty('--whole');
      view.toggleAttribute('data-whole', !!from);
    };
    let rest: ReturnType<typeof setTimeout>;
    let picture = 0;
    const moved = () => {
      clearTimeout(rest);
      cancelAnimationFrame(picture);
      // (as the next picture is made: between two of them a glide can be over by its clock and its lines not yet at their place)
      rest = setTimeout(() => (picture = requestAnimationFrame(look)), 100);
    };
    look();
    // (a line more: its edge at once, or the one of the lines before stood over it and cut them)
    const observer = new ResizeObserver(() => {
      look();
      moved();
    });
    observer.observe(view);
    if (view.firstElementChild) observer.observe(view.firstElementChild);
    const pinned = new MutationObserver(moved); // (a request held at the edge, or let go)
    pinned.observe(view, { subtree: true, attributeFilter: ['data-pinned'] });
    view.addEventListener('scroll', moved, { passive: true });
    return () => {
      clearTimeout(rest);
      cancelAnimationFrame(picture);
      observer.disconnect();
      pinned.disconnect();
      view.removeEventListener('scroll', moved);
    };
  }, []);
  return null;
}

// Her answer takes the place of 'Thinking...': the row stays until a new word of hers is there, under a line of hers too.
// Gone before it, the whole talk fell and jumped up again. Where no word comes it goes by itself, soon if she does not
// speak either (a mind that failed says so half a second later). Under a finished line of hers it comes only if it lasts.
// Under a line of theirs its place stays then (`place`): somebody who goes on after a pause is thought about again and again,
// and the talk went down and up each time. What she still says to the line before it stands above, and takes neither away.
// `told`: that line was spoken. Where she stops thinking about it without a word, they went on: the row goes at once.
// `asked`: the newest line that is drawn is theirs; `hers`: her newest one, a laugh without a word too.
function useThinking(
  thinks: boolean,
  speaks: boolean,
  asked: boolean,
  told: boolean,
  hers: string
) {
  const [row, setRow] = useState(''); // (it stands, below these last words of hers)
  const [lasts, setLasts] = useState('');
  const written = useRef(false); // (she says something while she thinks)
  const on = thinks
    ? asked || lasts === hers
    : !!row && (speaks || !told) && (asked || row === hers);
  if (row !== (on ? hers : '')) setRow(on ? hers : '');
  const [stood, setStood] = useState(false);
  const place = on || (asked && stood);
  if (stood !== place) setStood(place);
  useEffect(() => {
    if (!thinks) return void (written.current = false);
    const start = setTimeout(() => setLasts(hers), written.current ? 1000 : 250);
    written.current = true;
    return () => {
      clearTimeout(start);
      setLasts('');
    };
  }, [thinks, hers]);
  useEffect(() => {
    if (thinks || !row) return;
    const end = setTimeout(() => setRow(''), speaks ? 3000 : 1200);
    return () => clearTimeout(end);
  }, [thinks, speaks, row]);
  return { thinking: on, place };
}

// The newest rows, more than any view holds, are always drawn: left to the browser (content-visibility), lines in view went
// blank for a moment as a new one came.
const DRAWN = '[content-visibility:visible]';
const NEWEST = 40;
/** 'Thinking...': behind what she thinks about, and before a line that is kept for later. */
const THINKS = { id: 'thinking' } as ReceivedMessage;

/**
 * A chat transcript component that displays a conversation between the user and agent.
 * Shows messages with timestamps and origin indicators, plus a thinking indicator
 * when the agent is processing.
 *
 * @extends ComponentProps<'div'>, ComponentProps<typeof MessageScrollerProvider>, ComponentProps<typeof MessageScrollerViewport>, ComponentProps<typeof MessageScrollerContent>
 *
 *
 * @example
 * ```tsx
 * <AgentChatTranscript
 *   agentState={agentState}
 *   messages={chatMessages}
 * />
 * ```
 */
export function AgentChatTranscript({
  scrollAnchor,
  autoScroll = true,
  localSendId,
  localSpokenId,
  onApprovalReply,
  localCard,
  scrollMargin,
  scrollEdgeThreshold,
  preserveScrollOnPrepend,
  scrollPreviousItemPeek,
  defaultScrollPosition = 'last-anchor',
  scrollButtonRender,
  scrollButtonBehavior,
  scrollButtonDirection,
  spacerClassName,
  agentState,
  waiting = false,
  messages = [],
  className,
  ...props
}: AgentChatTranscriptProps) {
  const menu = useWordMenu();
  const files = useMemo(() => replyFiles(messages), [messages]);
  // A request's answer stands in the request itself, and nowhere else: a line of its own below it said the same again.
  const asked = new Set(messages.map(approvalCode));
  asked.delete('');
  const results = new Map<string, ReceivedMessage>(); // (the newest word on each)
  for (const m of messages) {
    const code = !m.from?.isLocal && m.attributes?.['viv.approval.code'];
    if (code) results.set(code, m);
  }
  // While the pointer is on an open request the page stands still, so nothing slides under it. It follows again
  // shortly after the pointer has left or the request is answered, and at once when a message is sent.
  // `spoken`: their newest spoken line as a note opened. A newer one lets the talk go on: they talk on, and read no more. Without
  // it nothing said lets go: under a pointer on a request, or once a hand went up from the note.
  const [held, setHeld] = useState<{ send?: string; spoken?: string }>();
  const spoken = useRef(localSpokenId);
  spoken.current = localSpokenId;
  const up = useRef(false);
  const away = useRef(false); // (they read further up while a request has its free room below)
  const letGo = useRef<ReturnType<typeof setTimeout>>(undefined);
  const hold = useCallback(
    (on: boolean, wait = 1000, note = false) => {
      clearTimeout(letGo.current);
      const listens = () => (notes().length && !up.current ? (spoken.current ?? '') : undefined);
      if (note) up.current = false;
      if (on) setHeld({ send: localSendId, spoken: note ? (spoken.current ?? '') : undefined });
      else
        letGo.current = setTimeout(
          () =>
            setHeld((h) =>
              h && (away.current || readsDetails()) ? { ...h, spoken: listens() } : undefined
            ),
          wait
        );
    },
    [localSendId]
  );
  // (Details left open further up hold nobody who has gone on to the end; those in view, or a pointer on the request, do)
  const back = useCallback(() => {
    // (under a finger nothing rests there: the last thing touched stays 'hovered' until the next touch)
    const pointed =
      window.matchMedia('(hover: hover)').matches &&
      document.querySelector(`${VIEW} [data-worker-approval~="open"]:hover`);
    if (!readsDetails(true) && !pointed) setHeld(undefined);
    else if (!pointed && notes().length) {
      up.current = false;
      setHeld((h) => h && { ...h, spoken: spoken.current ?? '' });
    }
  }, []);
  const send = useRef(localSendId);
  send.current = localSendId;
  const reads = useCallback(() => {
    clearTimeout(letGo.current);
    setHeld({ send: send.current });
  }, []);
  const wentUp = useCallback(() => {
    up.current = true;
    setHeld((h) => (h?.spoken === undefined ? h : { send: h.send })); // (once, not at every step of the way)
  }, []);
  useEffect(() => () => clearTimeout(letGo.current), []);
  // A note that opens or closes says so before the page is drawn with it (app/file-text.tsx). One that opens comes into view
  // below its name and stays there; whatever comes after it is offered by the button to the end.
  useLayoutEffect(() => {
    let notice: MutationObserver | undefined;
    const reads = (event: Event) => {
      notice?.disconnect();
      const note = (event as CustomEvent<HTMLElement | null>).detail;
      if (!note) return hold(false, 0);
      const view = note.closest<HTMLElement>(VIEW);
      if (!view || !inView(note.parentElement!.firstElementChild!)) return; // (they have gone on while it came)
      hold(true, 0, true);
      view.dispatchEvent(new WheelEvent('wheel', { bubbles: true }));
      let top = view.scrollTop;
      const fit = () => {
        if (!note.isConnected || view.scrollTop !== top) return notice?.disconnect();
        const at = view.getBoundingClientRect();
        // (clear of the fade at either edge, and of the arrow's place at the lower one: conversation.css)
        const style = getComputedStyle(view);
        const px = (name: string) => parseFloat(style.getPropertyValue(name)) || 0;
        const edge = Math.max(68, px('--clear-under') + px('--fade-under'));
        const below = note.getBoundingClientRect().bottom + edge - at.bottom;
        const held = view.querySelector('[data-pinned]')?.getBoundingClientRect().bottom; // (a request that waits)
        const clear = held ? held + 28 - at.top : 32;
        const above = note.parentElement!.getBoundingClientRect().top - clear - at.top;
        view.scrollTop += Math.max(0, Math.min(below, above));
        top = view.scrollTop;
      };
      fit();
      // Even a one-line notice lifts the arrow without resizing the view.
      const told = document.querySelector('.vx-told');
      if (!told) return;
      notice = new MutationObserver(fit);
      notice.observe(told, {
        childList: true,
        subtree: true,
        attributeFilter: ['data-problem', 'data-late'],
      });
    };
    window.addEventListener('vx-reads', reads);
    return () => {
      notice?.disconnect();
      window.removeEventListener('vx-reads', reads);
    };
  }, [hold]);
  const wentOn = held?.spoken !== undefined && !!localSpokenId && localSpokenId !== held.spoken;
  const follow = autoScroll && !(held && held.send === localSendId && !wentOn);
  // (and while she is at a line that is not hers yet, or has not come to it: lib/outbox.ts)
  // (what is said in another window is no answer to this one's line)
  const own = messages.filter((m) => !elsewhere(m));
  const hers = own.findLast((m) => !m.from?.isLocal);
  // A new reply isn't part of the send animation. Settle the question before painting it.
  useLayoutEffect(() => {
    if (gliding.length) endGlide();
  }, [hers?.id]);
  // (one they pressed Stop on asks for nothing more, and one kept for later for nothing yet)
  const drawn = own.filter(
    (m) =>
      !m.attributes?.['viv.stopped'] &&
      !m.attributes?.['viv.later'] &&
      (m.from?.isLocal || m.message.trim())
  );
  const { thinking, place } = useThinking(
    agentState === 'thinking' || waiting || messages.some((m) => m.attributes?.['viv.working']),
    agentState === 'speaking',
    !!drawn.at(-1)?.from?.isLocal,
    isSpoken(drawn.at(-1)),
    `${hers?.id} ${hers?.message.length}`
  );
  const now = messages.findLastIndex((m) => !m.attributes?.['viv.later']) + 1;
  // Keep one line of room for each earlier typed answer. Its first words
  // must not push the newer question up.
  let firstWaiting = now;
  while (place && firstWaiting > 0) {
    const line = messages[firstWaiting - 1];
    if (!line.from?.isLocal || !line.attributes?.['viv.turn'] || line.attributes['viv.stopped'])
      break;
    firstWaiting--;
  }
  const rows = place ? messages.toSpliced(now, 0, THINKS) : messages;
  const latestEdit = rows.findLastIndex((row) => 'edit' in row && !!row.edit);
  const startEdit = useStartEdit();
  return (
    <MessageScrollerProvider
      autoScroll={follow}
      scrollMargin={scrollMargin}
      defaultScrollPosition={defaultScrollPosition}
      scrollEdgeThreshold={scrollEdgeThreshold}
      scrollPreviousItemPeek={scrollPreviousItemPeek}
    >
      <MessageScroller className={className} {...props}>
        <MessageScrollerViewport preserveScrollOnPrepend={preserveScrollOnPrepend}>
          <MessageScrollerContent
            spacerClassName={spacerClassName}
            aria-busy={agentState === 'thinking'}
          >
            {rows.map((receivedMessage, index) => {
              if (receivedMessage === THINKS)
                return (
                  <MessageScrollerItem
                    key="thinking"
                    className={cn(DRAWN, !thinking && 'invisible')}
                  >
                    <Marker role="status" className="vx-thinking">
                      <MarkerIcon>
                        <AgentChatIndicator size="sm" />
                      </MarkerIcon>
                      <MarkerContent className="shimmer">Thinking...</MarkerContent>
                    </Marker>
                  </MessageScrollerItem>
                );
              const { id, from, message } = receivedMessage;
              const {
                note,
                noteError,
                preparing,
                edit,
                attachedFiles = [],
              } = receivedMessage as ReceivedMessage &
                Pick<Said, 'note' | 'noteError' | 'preparing' | 'edit'> & {
                  attachedFiles?: SentFile[];
                };
              const local = attachedFiles[0];
              // A repaired movie must replace the recorder's broken timeline on this page too.
              const localNote = local instanceof File && !note?.retime ? local : undefined;
              const flags = receivedMessage.attributes;
              const pending =
                flags?.['viv.note'] ??
                (attachedFiles.length === 1 &&
                !flags?.['viv.beside'] &&
                (isGif(local) || flags?.['viv.gif'] === '1')
                  ? 'gif'
                  : undefined);
              if (
                receivedMessage.attributes?.['viv.approval.choice'] ||
                (receivedMessage.attributes?.['viv.approval.code'] &&
                  // (opened again, a page has no card: that nobody needs it any more is nothing to tell there)
                  (asked.has(receivedMessage.attributes['viv.approval.code']) ||
                    receivedMessage.message === 'No longer needed.'))
              )
                return null;
              // (a note that waits and whose recording is not read back: nothing to show yet)
              if (flags?.['viv.note'] && !note && !local && !message && !noteError) return null;
              const interruption = speechStatus(receivedMessage);
              if (interruption === 'live')
                return (
                  <MessageScrollerItem key={id} messageId={id} className={DRAWN}>
                    <Marker role="status" className="text-xs" variant="separator">
                      <MarkerContent>Speech interrupted</MarkerContent>
                    </Marker>
                  </MessageScrollerItem>
                );
              const isUser = from?.isLocal;
              const approvalFormat = receivedMessage.attributes?.['viv.approval'];
              const media = note?.kind ?? preparing ?? pending;
              // (a laugh alone is a message of hers without a word: heard, and nothing to read)
              if (
                !isUser &&
                !approvalFormat &&
                !message.trim() &&
                receivedMessage.type === 'agentTranscript'
              )
                return null;
              const result = results.get(approvalCode(receivedMessage));
              const words =
                message &&
                (isUser ? (
                  <p className="[overflow-wrap:anywhere] whitespace-pre-wrap">
                    {menu && message.includes('@') ? <menu.SentPlaces text={message} /> : message}
                  </p>
                ) : (
                  <OfferedInReply.Provider
                    value={fileOnlyAnswer(messages, index) ? 'only' : files.get(receivedMessage)}
                  >
                    <HerWords>{message}</HerWords>
                  </OfferedInReply.Provider>
                ));
              let _scrollAnchor = false;

              if (
                scrollAnchor === 'any' ||
                (scrollAnchor === 'user' && isUser) ||
                (scrollAnchor === 'other' && !isUser)
              ) {
                _scrollAnchor = true;
              }

              return (
                <MessageScrollerItem
                  key={id}
                  messageId={id}
                  scrollAnchor={_scrollAnchor}
                  className={index >= messages.length - NEWEST ? DRAWN : undefined}
                >
                  <Message align={isUser ? 'end' : 'start'}>
                    <MessageContent>
                      <Bubble
                        align={isUser ? 'end' : 'start'}
                        variant={isUser ? 'secondary' : 'ghost'}
                        data-unsent={receivedMessage.attributes?.['viv.unsent']}
                        data-later={receivedMessage.attributes?.['viv.later']}
                      >
                        <BubbleContent>
                          {/* Files sent with a chat message (LiveKit's attachments), above its words */}
                          {preparing ? (
                            <div role="status">
                              <span className="sr-only">Preparing {preparing} reply…</span>
                              <div aria-hidden>
                                <ChatMedia kind={preparing} reply />
                              </div>
                            </div>
                          ) : note || (pending && localNote) ? (
                            <ChatMedia
                              key={isUser && localNote ? id : note?.id}
                              reply={!isUser}
                              note={note}
                              turn={id}
                              file={localNote}
                              cover={local instanceof File ? videoCovers.get(local) : undefined}
                              kind={note?.kind ?? pending!}
                            />
                          ) : attachedFiles.length && !noteError ? (
                            <SentFiles
                              files={attachedFiles}
                              caption={!!message}
                              mask={flags?.['viv.beside'] ? '' : flags?.['viv.gifs']}
                            />
                          ) : null}
                          {noteError && (
                            <span role="status" className="text-muted-foreground text-xs">
                              {noteError}
                            </span>
                          )}
                          {/* The user's words exactly as they typed them (pasted code too: never read as markdown), every
                              line break and space kept. Hers keep their markdown, with every line break she wrote
                              (HER_MARKDOWN), read as written: Streamdown's repair of unfinished markdown added a stray _
                              after code with _ in it (while she is still writing, an unclosed mark shows for a moment). */}
                          {message &&
                            (approvalFormat === '1' ||
                            approvalFormat === '2' ||
                            approvalFormat === '3' ? (
                              <WorkerApproval
                                message={message}
                                structured={approvalFormat !== '1'}
                                onReply={onApprovalReply}
                                onHold={hold}
                                result={result?.message}
                                said={result?.id}
                              />
                            ) : media === 'voice' || media === 'video' ? (
                              <NoteCaption text={message}>{words}</NoteCaption>
                            ) : (
                              words
                            ))}
                          {edit !== undefined && edit !== '0' && (
                            <span className="vx-edited">Edited</span>
                          )}
                        </BubbleContent>
                        {isUser && edit && startEdit && (
                          <button
                            type="button"
                            className="vx-edit"
                            data-latest={index === latestEdit || undefined}
                            aria-label="Edit message"
                            onClick={() => startEdit({ turn: id, revision: edit, text: message })}
                          >
                            <Pencil size={15} />
                          </button>
                        )}
                      </Bubble>
                      {interruption === 'history' && (
                        <Marker className="text-xs">
                          <MarkerContent>Speech interrupted</MarkerContent>
                        </Marker>
                      )}
                    </MessageContent>
                  </Message>
                  {index >= firstWaiting && index < now - 1 && (
                    <div aria-hidden className="vx-thinking mt-[12px]" />
                  )}
                </MessageScrollerItem>
              );
            })}
            {localCard && (
              <MessageScrollerItem className={DRAWN}>
                <Message align="start">
                  <MessageContent>
                    <Bubble align="start" variant="ghost">
                      <BubbleContent>
                        <InSight>{localCard(hold)}</InSight>
                      </BubbleContent>
                    </Bubble>
                  </MessageContent>
                </Message>
              </MessageScrollerItem>
            )}
          </MessageScrollerContent>
        </MessageScrollerViewport>

        {autoScroll && (
          <FollowLocalSend
            id={localSendId}
            follow={follow}
            away={away}
            onAway={reads}
            onBack={back}
            onUp={wentUp}
          />
        )}
        <RoomBelow />
        <WholeLines />

        {/* Scroll to bottom button */}
        <MessageScrollerButton
          variant="outline"
          className="rounded-full"
          render={scrollButtonRender}
          behavior={follow ? scrollButtonBehavior : 'instant'} // (held, a slow way there ends short of a new line)
          direction={scrollButtonDirection}
        />
      </MessageScroller>
    </MessageScrollerProvider>
  );
}
