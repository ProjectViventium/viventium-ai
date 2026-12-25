'use client';

import { Component, type ReactNode, useLayoutEffect, useRef } from 'react';
import { Streamdown, defaultRemarkPlugins } from 'streamdown';
import { numbersAsText } from '@/lib/her-numbers';
import { tagsAsText } from '@/lib/her-tags';

const MOST_READ = 500_000; // (bytes: a longer one is downloaded, as any other file)
const MOST_DRAWN = 20_000; // (letters: a longer note is shown as it is written, for drawing it would hold the page still)

/** Its text; undefined when its bytes are no text after all, or too many: then it is downloaded. */
export async function textOf(blob: Blob): Promise<string | undefined> {
  if (blob.size > MOST_READ) return undefined;
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(await blob.arrayBuffer());
  } catch {
    return undefined;
  }
}

// (what a file says may come from anywhere: a tag in it is letters here, as in her words, and never a part of the page)
const NOTE = [...Object.values(defaultRemarkPlugins), tagsAsText, numbersAsText];
const HEAD = /^---\r?\n[\s\S]*?\r?\n---[ \t]*(\r?\n|$)/; // (a note's own data above it: for programs, not to be read)
const WEB = /^(https?|mailto):/i; // (never a program of theirs, nor a place on this page)

/** A note no drawing can be made of (thousands of signs in each other) is shown as it is written; the talk stays. */
class Drawn extends Component<{ instead: ReactNode; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? this.props.instead : this.props.children;
  }
}

/** A file's text to read: a note without its signs, any other as it is written. It loads no picture from anywhere, and its
 *  links open only at a press. */
export function FileText({ name, text }: { name: string; text: string }) {
  // (the talk stands still while it is read: agent-chat-transcript.tsx)
  const note = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    window.dispatchEvent(new CustomEvent('vx-reads', { detail: note.current }));
    return () => void window.dispatchEvent(new CustomEvent('vx-reads'));
  }, []);
  const written = <span className="block whitespace-pre-wrap">{text}</span>;
  return (
    <span
      ref={note}
      role="region"
      data-note
      aria-label={name}
      tabIndex={0}
      className="bg-muted/40 mt-2 block max-h-[60vh] overflow-y-auto rounded-lg p-3 [overflow-wrap:anywhere]"
    >
      {/\.txt$/i.test(name) || text.length > MOST_DRAWN ? (
        written
      ) : (
        <Drawn instead={written}>
          <Streamdown
            mode="static"
            controls={false}
            parseIncompleteMarkdown={false}
            parseMarkdownIntoBlocksFn={(whole) => [whole]}
            remarkPlugins={NOTE}
            components={{
              a: ({ href, children }) =>
                WEB.test(href ?? '') ? (
                  <a
                    href={href}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="underline underline-offset-2"
                  >
                    {children}
                  </a>
                ) : (
                  <>{children}</>
                ),
              img: ({ alt }) => <>{alt}</>,
            }}
          >
            {text.replace(HEAD, '')}
          </Streamdown>
        </Drawn>
      )}
    </span>
  );
}
