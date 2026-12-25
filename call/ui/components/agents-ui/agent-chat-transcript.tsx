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
import { Streamdown, defaultRemarkPlugins, parseMarkdownIntoBlocks } from 'streamdown';
import { type AgentState, type ReceivedMessage } from '@livekit/components-react';
import { AgentChatIndicator } from '@/components/agents-ui/agent-chat-indicator';
import { AttachedFiles, type SentFile } from '@/components/app/attached-files';
import { FileLink, OfferedInReply } from '@/components/app/file-link';
import { type ApprovalReply, WorkerApproval } from '@/components/app/worker-approval';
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
import { nativePair } from '@/lib/native-call';
import { fileLabel, fileOnlyAnswer, replyFiles } from '@/lib/offered-once';
import { isSpoken } from '@/lib/one-bubble';
import { cn } from '@/lib/shadcn/utils';
import { speechStatus } from '@/lib/speech-status';
import { firstWhole } from '@/lib/whole-lines';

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
  onApprovalReply?: ApprovalReply;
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
    [...document.querySelectorAll(`${VIEW} [data-worker-approval="open"] details[open]`)].some(
      inView
    ) || notes().some((note) => !atEnd || !!last?.contains(note))
  );
}

// Reading older messages pauses automatic scrolling. An explicit Send resumes the
// scroller's own follow mode once. Incoming words and history never move a reader.
// onBack: a reader came back to the end while the page stands still.
function FollowLocalSend({
  id,
  follow,
  onBack,
}: {
  id?: string;
  follow: boolean;
  onBack: () => void;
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
      if ((always || on.current) && following.current && viewport.clientHeight && !end())
        scrollToEnd({ behavior: 'instant' });
    };
    const moved = () => {
      const up = viewport.scrollTop < top;
      const theirs = touched && (was === size() || performance.now() - hand < 300);
      top = viewport.scrollTop;
      was = size();
      if (end() && !stood && !on.current) onBack();
      stood = end();
      if (stood) following.current = true;
      else if (up && theirs)
        following.current &&= !on.current && readsDetails(); // (held: back to its name, to close it)
      else if (up) keep();
      rested = end() || (rested && height !== viewport.clientHeight);
    };
    const observer = new ResizeObserver(() => {
      const keyboard = phone && height !== viewport.clientHeight;
      height = viewport.clientHeight;
      was = size();
      keep(keyboard && rested);
      // (the lines below a held request fade in this very picture, not one later: components/app/worker-approval.tsx)
      if (viewport.querySelector('[data-pinned]')) viewport.dispatchEvent(new Event('scroll'));
      stood = end();
      if (!keyboard && !on.current) rested = stood;
    });
    observer.observe(viewport);
    if (viewport.firstElementChild) observer.observe(viewport.firstElementChild);
    const touch = () => (hand = performance.now());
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
  }, [scrollToEnd, onBack]);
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
    scrollToEnd({ behavior: 'instant' });
  }, [id, scrollToEnd]);
  return null;
}

/** Once the talk stands still, no line stands cut under her face (lib/whole-lines.ts). A pinned request has an edge of its own. */
function WholeLines() {
  useLayoutEffect(() => {
    const view = document.querySelector<HTMLElement>(VIEW);
    if (!view) return;
    const look = () => {
      const held = view.querySelector('[data-pinned]'); // (a request that waits: the talk is seen from below it)
      const edge = held ? held.getBoundingClientRect().bottom : view.getBoundingClientRect().top;
      const lines: Array<[number, number]> = [];
      const range = document.createRange();
      if (view.scrollTop > 0)
        for (const item of view.querySelectorAll("[data-slot='message-scroller-item']")) {
          const at = item.getBoundingClientRect();
          if (item === held || at.bottom < edge) continue;
          if (at.top > edge + 100) break;
          const words = document.createTreeWalker(item, NodeFilter.SHOW_TEXT);
          while (words.nextNode()) {
            if (words.currentNode.parentElement?.closest('details:not([open]) > :not(summary)'))
              continue;
            range.selectNodeContents(words.currentNode);
            for (const one of range.getClientRects())
              if (one.width > 1) lines.push([one.top - edge, one.bottom - edge]);
          }
        }
      const from = firstWhole(lines);
      if (from) view.style.setProperty('--whole', `${from}px`);
      else view.style.removeProperty('--whole');
      view.toggleAttribute('data-whole', !!from);
    };
    let rest: ReturnType<typeof setTimeout>;
    const moved = () => {
      clearTimeout(rest);
      rest = setTimeout(look, 100);
    };
    look();
    const observer = new ResizeObserver(moved);
    observer.observe(view);
    if (view.firstElementChild) observer.observe(view.firstElementChild);
    const pinned = new MutationObserver(moved); // (a request held at the edge, or let go)
    pinned.observe(view, { subtree: true, attributeFilter: ['data-pinned'] });
    view.addEventListener('scroll', moved, { passive: true });
    return () => {
      clearTimeout(rest);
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
  onApprovalReply,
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
  const files = useMemo(() => replyFiles(messages), [messages]);
  // A request's answer stands in the request itself. Where something was said since, that would still be the newest word ('it
  // waits for your press'): there the answer is a line of its own behind it, and the request says it in a word.
  const asked = new Map(messages.map((m, at) => [approvalCode(m), at]));
  asked.delete('');
  const results = new Map<string, { said: string; behind: boolean }>();
  messages.forEach((m, at) => {
    const code = !m.from?.isLocal && m.attributes?.['viv.approval.code'];
    if (!code) return;
    const since = messages.slice((asked.get(code) ?? at) + 1, at);
    const said = (line: ReceivedMessage) =>
      line.message.trim() &&
      !line.attributes?.['viv.approval.choice'] &&
      !line.attributes?.['viv.approval.code'];
    results.set(code, {
      said: m.message,
      // (a yes or a no alone: one that nobody needs any more says so in its place. Behind a second request it would read as the
      // answer to that one)
      behind:
        /^(Allowed|Denied)/.test(m.message) &&
        since.some(said) &&
        !since.some((line) => line.attributes?.['viv.approval']),
    });
  });
  // While the pointer is on an open request the page stands still, so nothing slides under it. It follows again
  // shortly after the pointer has left or the request is answered, and at once when a message is sent.
  const [held, setHeld] = useState<{ send?: string }>();
  const letGo = useRef<ReturnType<typeof setTimeout>>(undefined);
  const hold = useCallback(
    (on: boolean, wait = 1000) => {
      clearTimeout(letGo.current);
      if (on) setHeld({ send: localSendId });
      else letGo.current = setTimeout(() => setHeld((h) => (readsDetails() ? h : undefined)), wait);
    },
    [localSendId]
  );
  // (Details left open further up hold nobody who has gone on to the end; those in view, or a pointer on the request, do)
  const back = useCallback(() => {
    // (under a finger nothing rests there: the last thing touched stays 'hovered' until the next touch)
    const pointed =
      window.matchMedia('(hover: hover)').matches &&
      document.querySelector(`${VIEW} [data-worker-approval="open"]:hover`);
    if (!readsDetails(true) && !pointed) setHeld(undefined);
  }, []);
  useEffect(() => () => clearTimeout(letGo.current), []);
  // A note that opens or closes says so before the page is drawn with it (app/file-text.tsx). One that opens comes into view
  // below its name and stays there; whatever comes after it is offered by the button to the end.
  useLayoutEffect(() => {
    const reads = (event: Event) => {
      const note = (event as CustomEvent<HTMLElement | null>).detail;
      if (!note) return hold(false, 0);
      const view = note.closest<HTMLElement>(VIEW);
      if (!view || !inView(note.parentElement!.firstElementChild!)) return; // (they have gone on while it came)
      hold(true);
      const at = view.getBoundingClientRect();
      const below = note.getBoundingClientRect().bottom + 32 - at.bottom; // (clear of the fade at either edge: conversation.css)
      const held = view.querySelector('[data-pinned]')?.getBoundingClientRect().bottom; // (a request that waits)
      const clear = held ? held + 28 - at.top : 32;
      const above = note.parentElement!.getBoundingClientRect().top - clear - at.top;
      view.dispatchEvent(new WheelEvent('wheel', { bubbles: true }));
      view.scrollTop += Math.max(0, Math.min(below, above));
    };
    window.addEventListener('vx-reads', reads);
    return () => window.removeEventListener('vx-reads', reads);
  }, [hold]);
  const follow = autoScroll && !(held && held.send === localSendId);
  // (and while she is at a line that is not hers yet, or has not come to it: lib/outbox.ts)
  const hers = messages.findLast((m) => !m.from?.isLocal);
  const drawn = messages.filter((m) => m.from?.isLocal || m.message.trim());
  const { thinking, place } = useThinking(
    agentState === 'thinking' || waiting || messages.some((m) => m.attributes?.['viv.working']),
    agentState === 'speaking',
    !!drawn.at(-1)?.from?.isLocal,
    isSpoken(drawn.at(-1)),
    `${hers?.id} ${hers?.message.length}`
  );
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
            {messages.map((receivedMessage, index) => {
              const { id, from, message } = receivedMessage;
              if (
                receivedMessage.attributes?.['viv.approval.choice'] ||
                (receivedMessage.attributes?.['viv.approval.code'] &&
                  asked.has(receivedMessage.attributes['viv.approval.code']) &&
                  !results.get(receivedMessage.attributes['viv.approval.code'])?.behind)
              )
                return null;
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
              // (a laugh alone is a message of hers without a word: heard, and nothing to read)
              if (
                !isUser &&
                !approvalFormat &&
                !message.trim() &&
                receivedMessage.type === 'agentTranscript'
              )
                return null;
              const result = results.get(approvalCode(receivedMessage));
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
                      >
                        <BubbleContent>
                          {/* Files sent with a chat message (LiveKit's attachments), above its words */}
                          <AttachedFiles
                            files={
                              (receivedMessage as { attachedFiles?: SentFile[] }).attachedFiles ??
                              []
                            }
                            className={message ? 'mb-1' : undefined}
                          />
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
                                result={result?.said}
                                brief={result?.behind}
                              />
                            ) : isUser ? (
                              <p className="[overflow-wrap:anywhere] whitespace-pre-wrap">
                                {message}
                              </p>
                            ) : (
                              <OfferedInReply.Provider
                                value={
                                  fileOnlyAnswer(messages, index)
                                    ? 'only'
                                    : files.get(receivedMessage)
                                }
                              >
                                <HerWords>{message}</HerWords>
                              </OfferedInReply.Provider>
                            ))}
                        </BubbleContent>
                      </Bubble>
                      {interruption === 'history' && (
                        <Marker className="text-xs">
                          <MarkerContent>Speech interrupted</MarkerContent>
                        </Marker>
                      )}
                    </MessageContent>
                  </Message>
                </MessageScrollerItem>
              );
            })}

            {/* Agent is thinking indicator */}
            {place && (
              <MessageScrollerItem className={cn(DRAWN, !thinking && 'invisible')}>
                <Marker role="status" className="vx-thinking">
                  <MarkerIcon>
                    <AgentChatIndicator size="sm" />
                  </MarkerIcon>
                  <MarkerContent className="shimmer">Thinking...</MarkerContent>
                </Marker>
              </MessageScrollerItem>
            )}
          </MessageScrollerContent>
        </MessageScrollerViewport>

        {autoScroll && <FollowLocalSend id={localSendId} follow={follow} onBack={back} />}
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
