'use client';

import { type ReactNode, useId, useLayoutEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';

/** Keep the player in reach. Measure the actual words, including wrapping, line breaks and text size. */
export function NoteCaption({ text, children }: { text: string; children: ReactNode }) {
  const id = useId();
  const caption = useRef<HTMLDivElement>(null);
  const words = useRef<HTMLDivElement>(null);
  const [preview, setPreview] = useState('');
  const [expanded, setExpanded] = useState(false);
  const open = !!preview && expanded;

  useLayoutEffect(() => {
    const el = words.current!;
    const measure = () => {
      const limit = Math.ceil(6 * parseFloat(getComputedStyle(el).lineHeight));
      setPreview(el.offsetHeight > limit ? el.innerText : '');
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [text]);

  // Use the file reader's existing hold so a growing row doesn't jump straight to its last line.
  useLayoutEffect(() => {
    if (!open) return;
    window.dispatchEvent(new CustomEvent('vx-reads', { detail: caption.current }));
    return () => void window.dispatchEvent(new CustomEvent('vx-reads'));
  }, [open]);

  const folded = !!preview && !open;
  return (
    <div ref={caption} className="vx-caption" data-note={open || undefined}>
      {folded && <div className="line-clamp-3 whitespace-pre-wrap">{preview}</div>}
      {preview && (
        <button
          type="button"
          aria-controls={id}
          aria-expanded={open}
          aria-label={open ? 'Show less of transcript' : 'Show more of transcript'}
          onClick={() => setExpanded(!open)}
        >
          {open ? 'Show less' : 'Show more'}
          <ChevronDown size={16} aria-hidden />
        </button>
      )}
      {/* The preview is plain selectable text. Keep the original Markdown measured but its links out of reach. */}
      <div id={id} inert={folded} className={folded ? 'h-0 overflow-clip' : undefined}>
        <div ref={words} className="flow-root">
          {children}
        </div>
      </div>
    </div>
  );
}
