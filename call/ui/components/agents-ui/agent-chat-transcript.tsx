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
import { Streamdown, defaultRemarkPlugins } from 'streamdown';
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
import { speechStatus } from '@/lib/speech-status';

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

// Reading older messages pauses automatic scrolling. An explicit Send resumes the
// scroller's own follow mode once. Incoming words and history never move a reader.
function FollowLocalSend({ id }: { id?: string }) {
  const { scrollToEnd } = useMessageScroller();
  const previous = useRef(id);
  useLayoutEffect(() => {
    if (!nativePair()) return;
    const viewport = document.querySelector<HTMLElement>(
      '.vx-thread [data-slot="message-scroller-viewport"]'
    );
    if (!viewport) return;
    // WebKit shrinks the transcript in stages for the keyboard. Follow only
    // when the reader was already at the end before the first size change.
    // It opens at its end and stays there until somebody touches it: rows drawn late
    // while the view changes its height move the scroll too, which is no reader's doing.
    let height = viewport.clientHeight;
    let following = true;
    let touched = false;
    const read = () => {
      if (viewport.clientHeight !== height) return;
      const end = viewport.scrollHeight - viewport.scrollTop - height < 12;
      if (end || touched) following = end;
    };
    const observer = new ResizeObserver(() => {
      if (height === viewport.clientHeight && touched) return;
      height = viewport.clientHeight;
      if (following && height) scrollToEnd({ behavior: 'instant' });
    });
    observer.observe(viewport);
    if (viewport.firstElementChild) observer.observe(viewport.firstElementChild);
    const touch = () => (touched = true);
    const hands = ['pointerdown', 'touchstart', 'wheel', 'keydown'];
    hands.forEach((hand) =>
      document.addEventListener(hand, touch, { capture: true, passive: true })
    );
    viewport.addEventListener('scroll', read, { passive: true });
    return () => {
      observer.disconnect();
      hands.forEach((hand) => document.removeEventListener(hand, touch, { capture: true }));
      viewport.removeEventListener('scroll', read);
    };
  }, [scrollToEnd]);
  useLayoutEffect(() => {
    if (!id || previous.current === id) return;
    previous.current = id;
    scrollToEnd({ behavior: 'instant' });
  }, [id, scrollToEnd]);
  return null;
}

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
  messages = [],
  className,
  ...props
}: AgentChatTranscriptProps) {
  const files = useMemo(() => replyFiles(messages), [messages]);
  const codes = new Set(messages.map(approvalCode).filter(Boolean));
  const results = new Map(
    messages
      .filter((m) => !m.from?.isLocal && m.attributes?.['viv.approval.code'])
      .map((m) => [m.attributes!['viv.approval.code'], m.message])
  );
  // While the pointer is on an open request the page stands still, so nothing slides under it. It follows again
  // shortly after the pointer has left or the request is answered, and at once when a message is sent.
  const [held, setHeld] = useState<{ send?: string }>();
  const letGo = useRef<ReturnType<typeof setTimeout>>(undefined);
  const hold = useCallback(
    (on: boolean) => {
      clearTimeout(letGo.current);
      if (on) setHeld({ send: localSendId });
      else letGo.current = setTimeout(() => setHeld(undefined), 1000);
    },
    [localSendId]
  );
  useEffect(() => () => clearTimeout(letGo.current), []);
  return (
    <MessageScrollerProvider
      autoScroll={autoScroll && !(held && held.send === localSendId)}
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
              const { id, timestamp, from, message } = receivedMessage;
              if (
                receivedMessage.attributes?.['viv.approval.choice'] ||
                (receivedMessage.attributes?.['viv.approval.code'] &&
                  codes.has(receivedMessage.attributes['viv.approval.code']))
              )
                return null;
              const interruption = speechStatus(receivedMessage);
              if (interruption === 'live')
                return (
                  <MessageScrollerItem key={id} messageId={id}>
                    <Marker role="status" className="text-xs" variant="separator">
                      <MarkerContent>Speech interrupted</MarkerContent>
                    </Marker>
                  </MessageScrollerItem>
                );
              const time = new Date(timestamp);
              const isUser = from?.isLocal;
              const approvalFormat = receivedMessage.attributes?.['viv.approval'];
              const locale = typeof navigator !== 'undefined' ? navigator.language : 'en-US';
              const result = results.get(approvalCode(receivedMessage));
              // (none over a request without its answer: under a resting pointer the label came up right on its buttons)
              const title =
                approvalFormat && !result
                  ? undefined
                  : time.toLocaleTimeString(locale, { timeStyle: 'full' });
              let _scrollAnchor = false;

              if (
                scrollAnchor === 'any' ||
                (scrollAnchor === 'user' && isUser) ||
                (scrollAnchor === 'other' && !isUser)
              ) {
                _scrollAnchor = true;
              }

              return (
                <MessageScrollerItem key={id} messageId={id} scrollAnchor={_scrollAnchor}>
                  <Message align={isUser ? 'end' : 'start'} title={title}>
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
                                result={result}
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
                                <Streamdown
                                  // This control exports the displayed code. Only FileLink has a published file.
                                  className="[&_[data-streamdown=code-block-download-button]]:inline-flex [&_[data-streamdown=code-block-download-button]]:items-center [&_[data-streamdown=code-block-download-button]]:gap-1.5 [&_[data-streamdown=code-block-download-button]]:text-xs [&_[data-streamdown=code-block-download-button]]:after:content-['Save_inline_copy']"
                                  components={{ a: FileLink }}
                                  parseIncompleteMarkdown={false}
                                  remarkPlugins={HER_MARKDOWN}
                                >
                                  {message}
                                </Streamdown>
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
            {agentState === 'thinking' && (
              <MessageScrollerItem>
                <Marker role="status">
                  <MarkerIcon>
                    <AgentChatIndicator size="sm" />
                  </MarkerIcon>
                  <MarkerContent className="shimmer">Thinking...</MarkerContent>
                </Marker>
              </MessageScrollerItem>
            )}
          </MessageScrollerContent>
        </MessageScrollerViewport>

        {autoScroll && <FollowLocalSend id={localSendId} />}

        {/* Scroll to bottom button */}
        <MessageScrollerButton
          variant="outline"
          className="rounded-full"
          render={scrollButtonRender}
          behavior={scrollButtonBehavior}
          direction={scrollButtonDirection}
        />
      </MessageScroller>
    </MessageScrollerProvider>
  );
}
