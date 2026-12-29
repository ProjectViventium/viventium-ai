// Include the CSS module types even before Next writes next-env.d.ts.
/// <reference types="next/types/global" />
import { useId, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react';
import { createPortal } from 'react-dom';
import { AppWindow, Globe, Monitor } from 'lucide-react';
import { onlineGifs } from '@/lib/gif-search';
import { appIcons } from '@/lib/word-icons';
import { type Row, providers, wordList } from '@/lib/word-list';
import {
  type GifRange,
  type Menu,
  gifRange,
  placeAtDelete,
  placeWords,
  watchWords,
} from '@/lib/word-menu';
import { placeCaret, useConversationDraft } from './conversation-draft';
import styles from './word-menu.module.css';

const list = wordList();
const icons = appIcons(list);
// A command has a line under its name. A place has not: Computer, two apps and three sites are in sight at once.
const heights = { '/': 52, '@': 44 };

// The same SVG files as Settings, served with no-store. Mount the three
// sources once after first paint. Changing options only adds local references.
export const providerMarks = (
  <svg width="0" height="0" style={{ position: 'absolute' }} aria-hidden="true">
    {Object.values(providers).map(([, mark]) => (
      <image key={mark} id={'word-' + mark} href={`/marks/${mark}.svg`} width="20" height="20" />
    ))}
  </svg>
);

const badges = Object.fromEntries(
  Object.entries(providers).map(([source, [name, mark]]) => [
    source,
    <svg className={styles.provider} key={source} viewBox="0 0 20 20" role="img" aria-label={name}>
      <title>{name}</title>
      <use href={'#word-' + mark} />
    </svg>,
  ])
);

function PlaceMark({ row, image }: { row: Row; image?: string }) {
  if (image) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img className={styles.mark} src={image} alt="" aria-hidden="true" />;
  }
  const Icon = row.kind === 'computer' ? Monitor : row.kind === 'website' ? Globe : AppWindow;
  return <Icon className={styles.mark} aria-hidden="true" strokeWidth={1.7} />;
}

export function SentPlaces({ text }: { text: string }) {
  const images = useSyncExternalStore(icons.subscribe, icons.current);
  const places = useSyncExternalStore(list.subscribe, list.places);
  return placeWords(text, places).map((part, i) =>
    typeof part === 'string' ? (
      part
    ) : (
      <span className={styles.place} key={i}>
        <PlaceMark row={part} image={images.get(part.id)} />
        {'@' + part.name}
      </span>
    )
  );
}

// The textarea still owns every character, selection, keyboard and undo step.
// Paint only a matching draft and use the same marks as the sent message.
export function DraftPlaces({ text }: { text: string }) {
  const { inputRef, setMessage } = useConversationDraft();
  const images = useSyncExternalStore(icons.subscribe, icons.current);
  const places = useSyncExternalStore(list.subscribe, list.places);
  const parts = placeWords(text, places);
  const visible = parts.length > 1;
  const ink = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const field = inputRef.current;
    const box = ink.current;
    if (!visible || !field || !box) return;
    const scroll = () => {
      box.scrollTop = field.scrollTop;
      box.scrollLeft = field.scrollLeft;
    };
    const layout = () => {
      const style = getComputedStyle(field);
      Object.assign(box.style, {
        left: field.offsetLeft + 'px',
        top: field.offsetTop + 'px',
        width: field.clientWidth + 'px',
        height: field.clientHeight + 'px',
        font: style.font,
        padding: style.padding,
        letterSpacing: style.letterSpacing,
      });
      scroll();
    };
    const remove = (event: InputEvent) => {
      const backward = event.inputType === 'deleteContentBackward';
      if (
        (!backward && event.inputType !== 'deleteContentForward') ||
        !event.cancelable ||
        event.isComposing ||
        field.readOnly ||
        field.selectionStart !== field.selectionEnd ||
        field.hasAttribute('aria-activedescendant')
      )
        return;
      const hit = placeAtDelete(field.value, places, field.selectionStart, backward);
      if (!hit) return;
      event.preventDefault();
      field.setSelectionRange(hit.start, hit.end);
      // WebKit applies its original range after beforeinput unless we take this edit.
      if (!document.execCommand('delete')) {
        field.setRangeText('', hit.start, hit.end, 'end');
        setMessage(field.value);
      }
    };
    layout();
    const size = new ResizeObserver(layout);
    size.observe(field);
    field.addEventListener('scroll', scroll, { passive: true });
    field.addEventListener('beforeinput', remove);
    return () => {
      size.disconnect();
      field.removeEventListener('scroll', scroll);
      field.removeEventListener('beforeinput', remove);
    };
  }, [inputRef, setMessage, places, visible]);
  if (!visible) return null;
  return (
    <div ref={ink} className={styles.ink} aria-hidden="true">
      {parts.map((part, i) =>
        typeof part === 'string' ? (
          part
        ) : (
          <span className={styles.place} key={i}>
            <span className={styles.logo}>
              @<PlaceMark row={part} image={images.get(part.id)} />
            </span>
            {part.name}
          </span>
        )
      )}
      {text.endsWith('\n') && '\u200b'}
    </div>
  );
}

export function WordMenu({
  setRange,
  setCommand,
}: {
  setRange: (range: GifRange) => void;
  setCommand: (value: string) => void;
}) {
  const { inputRef, setMessage, caret } = useConversationDraft();
  const [menu, setMenu] = useState<Menu>();
  const [leaving, setLeaving] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();
  const [top, setTop] = useState(0);
  const tall = useRef(0);
  const images = useSyncExternalStore(icons.subscribe, icons.current);
  const height = heights[menu?.sign ?? '/'];
  useLayoutEffect(() => {
    const field = inputRef.current;
    if (!field) return;
    function show(next?: Menu) {
      const fade =
        !next &&
        !!panel.current &&
        window.matchMedia('(prefers-reduced-motion: no-preference)').matches;
      setLeaving(fade);
      if (!fade) setMenu(next);
    }
    return watchWords(field, list, show, ({ start, end, text, gif }) => {
      const { value } = field;
      field.focus({ preventScroll: true });
      field.setSelectionRange(start, end);
      // Match the emoji picker so that one Undo restores the typed word.
      if (!document.execCommand('insertText', false, text))
        field.setRangeText(text, start, end, 'end');
      const at = start + text.length;
      setMessage(field.value);
      placeCaret(field, at);
      caret.current = { start: at, end: at };
      if (gif && onlineGifs) {
        setRange(gifRange(value.slice(0, start), value.slice(end)));
        setCommand(field.value);
      }
    });
  }, [inputRef, setMessage, caret, setRange, setCommand]);

  useLayoutEffect(() => {
    const field = inputRef.current;
    const box = panel.current;
    if (!menu || leaving || !field || !box) return;
    // Rows that came late stand above: what was in sight stays where it was.
    if (menu.late) box.scrollTop += menu.late * height - (box.clientHeight - tall.current);
    tall.current = box.clientHeight;
    const moved = menu.late;
    const y = menu.index * height;
    field.setAttribute('aria-autocomplete', 'list');
    field.setAttribute('aria-controls', id);
    field.setAttribute('aria-activedescendant', id + menu.index);
    if (moved !== undefined) {
      // (scrolled by hand: the chosen row may be out of sight, and stays there)
    } else if (y < box.scrollTop) box.scrollTop = y;
    else if (y + height + 10 > box.scrollTop + box.clientHeight)
      box.scrollTop = y + height + 10 - box.clientHeight;
    setTop(Math.floor(box.scrollTop / height));
    return () => {
      field.removeAttribute('aria-autocomplete');
      field.removeAttribute('aria-controls');
      field.removeAttribute('aria-activedescendant');
    };
  }, [menu, leaving, inputRef, id, height]);

  // The animated row clips its contents. Its parent is the whole composer.
  const composer = inputRef.current?.closest('.vx-composer');
  if (!menu || !composer) return null;
  // Keep a few rows beyond either edge and the active option for VoiceOver.
  const indices: number[] = [];
  for (let i = Math.max(0, top - 4); i < Math.min(menu.rows.length, top + 10); i++) indices.push(i);
  if (!indices.includes(menu.index)) indices.push(menu.index);
  return createPortal(
    <div
      ref={panel}
      id={id}
      className={leaving ? styles.menu + ' ' + styles.leaving : styles.menu}
      inert={leaving}
      onAnimationEnd={(e) => {
        if (leaving && e.target === e.currentTarget) setMenu(undefined);
      }}
      role="listbox"
      aria-label={menu.sign === '/' ? 'Commands' : 'Places'}
      onScroll={(e) => setTop(Math.floor(e.currentTarget.scrollTop / height))}
      onPointerDown={(e) => {
        // Cancelling touch here suppresses the click in WebKit. Keep keyboard focus on mousedown.
        if (e.pointerType !== 'touch') e.preventDefault();
      }}
      onMouseDown={(e) => e.preventDefault()}
    >
      <div style={{ height: menu.rows.length * height, position: 'relative' }}>
        {indices.map((i) => {
          const row = menu.rows[i];
          return (
            <div
              key={row.kind + row.id}
              id={id + i}
              style={{ top: i * height, height }}
              role="option"
              aria-posinset={i + 1}
              aria-setsize={menu.rows.length}
              aria-selected={menu.index === i}
              onClick={() => menu.take(i)}
            >
              <span className={styles.symbol} aria-hidden="true">
                {menu.sign === '/' ? '/' : <PlaceMark row={row} image={images.get(row.id)} />}
              </span>
              <span className={styles.label}>
                <strong>
                  {menu.sign === '@' && <span className={styles.at}>@ </span>}
                  {row.name}
                </strong>
                {menu.sign === '/' && <small>{row.about || 'Skill'}</small>}
              </span>
              {row.from.map((source) => badges[source])}
            </div>
          );
        })}
      </div>
    </div>,
    composer
  );
}
