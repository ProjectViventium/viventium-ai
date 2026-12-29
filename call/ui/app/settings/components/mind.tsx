'use client';

import { type ReactNode, useEffect, useRef, useState } from 'react';
import {
  Activity,
  Archive,
  Calculator,
  CalendarClock,
  ChevronRight,
  CloudMoon,
  HeartPulse,
  Layers,
  Moon,
  Route,
  Scale,
  ScanSearch,
  Shapes,
  Sparkles,
  Swords,
  Telescope,
  Waves,
} from 'lucide-react';
import { AnimatePresence, MotionConfig, motion } from 'motion/react';
import { Mark } from '@/components/app/mark';
import { type Option, type Settings, program } from '../lib/api';
import { goToAccount } from './choices';
import { Field } from './field';
import { Disc, Expand, Segmented, useChoiceKeys } from './glass';
import { Back, useOnPhone } from './on-phone';
import { useTyped } from './typed';

// What the two pages one step from Brain share (Subconscious, Scheduling): their top, a drawn sign, who runs a
// thing and at what thinking effort, a prompt that keeps itself, and more opened in place.

const SIGNS: Record<string, React.ComponentType<{ strokeWidth?: number }>> = {
  'heart-pulse': HeartPulse,
  waves: Waves,
  archive: Archive,
  scale: Scale,
  'scan-search': ScanSearch,
  swords: Swords,
  layers: Layers,
  shapes: Shapes,
  route: Route,
  calculator: Calculator,
  'calendar-clock': CalendarClock,
  telescope: Telescope,
  sparkles: Sparkles,
  activity: Activity,
  moon: Moon,
  'cloud-moon': CloudMoon,
};
export function Sign({ name }: { name: string }) {
  const Drawn = SIGNS[name] ?? Sparkles;
  return (
    <span className="vsx-sign" aria-hidden="true">
      <Drawn strokeWidth={1.7} />
    </span>
  );
}

// One page: the field, "Saved" where you are looking, the way back, the mark, its name and one line.
export function Sheet({
  title,
  lede,
  note,
  notice,
  saved,
  wide,
  children,
}: {
  title: string;
  lede: string;
  note?: string;
  notice: string;
  saved: number;
  wide?: boolean; // more of a wide screen, for long prompts side by side with their settings
  children: ReactNode;
}) {
  const phone = useOnPhone();
  const [flash, setFlash] = useState(false);
  useEffect(() => {
    if (!saved) return;
    setFlash(true);
    const timer = setTimeout(() => setFlash(false), 1800);
    return () => clearTimeout(timer);
  }, [saved]);
  const said = phone?.offline
    ? 'Mac unavailable. Check the connection to your paired Mac.' // (the reason, before what failed by it)
    : notice;
  const all = (
    <>
      <header className="vs-top">
        <Mark size={96} />
        <span className="vs-word">Viventium AI</span>
        <h1 className="vsx-title">{title}</h1>
        <p className="vsx-lede">{lede}</p>
        {note && (
          <p className="vsx-yet" role="note">
            {note}
          </p>
        )}
      </header>
      {children}
    </>
  );
  return (
    <MotionConfig reducedMotion="user">
      <Field />
      <AnimatePresence>
        {(said || flash) && (
          <motion.div
            key={said || 'saved'}
            className="vs-toast"
            data-tone={said ? 'warn' : ''}
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
          >
            {said || 'Saved'}
          </motion.div>
        )}
      </AnimatePresence>
      <main className={phone ? 'vs-col vs-companion' : 'vs-col'} data-wide={wide || undefined}>
        {/* (one way back: the toolbar's "Settings", as in the approved pictures; on a phone, its own) */}
        <Back />
        {/* (for the eye alone while a phone's Mac is away; the way back stays) */}
        {phone ? (
          <div style={{ display: 'contents' }} inert={phone.offline}>
            {all}
          </div>
        ) : (
          all
        )}
      </main>
    </MotionConfig>
  );
}

// The Worker types ticked in Brain (and the one already chosen here, should it no longer be ticked).
export function workers(settings: Settings, chosen?: string): Option[] {
  const use = settings.choices.hands.use.map((id) => program(settings, id));
  return allWorkers(settings).filter((o) => use.includes(o.id) || o.id === chosen);
}

// A cortex can use any Worker. An option that needs a login links to it.
// (one line a program, under the name of the model it runs: a program runs one at a time, chosen in Brain)
export function allWorkers(settings: Settings): Option[] {
  const { options } = settings.parts.hands;
  const other = (o: Option) =>
    options.find((n) => n.instead === o.id && settings.choices.hands.use.includes(n.id));
  return options.filter((o) => !o.instead).map((o) => ({ ...o, model: (other(o) ?? o).model }));
}
const label = (o: Option) => (o.where === 'mac' ? `${o.model} · this Mac` : o.model);

// A part asked on this Mac's model directly (a cortex, the coordinator) can think or not, though the Worker of the same
// name sets its own: its levels are this Mac's (the coordinator thought at low while its card said "This model
// has one").
export function onThisMac(
  option: Option | undefined,
  levels: string[] | undefined
): Option | undefined {
  if (!option || option.where !== 'mac' || option.efforts?.length || !levels?.length) return option;
  return { ...option, efforts: levels, effort: 'none' };
}

export function Who({
  name,
  value,
  options,
  onChange,
  aside,
}: {
  name: string;
  value: string;
  options: Option[];
  onChange: (id: string) => void;
  aside?: string;
}) {
  const keys = useChoiceKeys<HTMLSpanElement>();
  return (
    <span className="vsx-set">
      <span className="vsx-lab">Runs on{aside && <em>{aside}</em>}</span>
      <span
        className="vsx-pick"
        role="radiogroup"
        aria-label={`${name} runs on`}
        ref={keys.ref}
        onKeyDown={keys.onKeyDown}
      >
        {options.map((o) =>
          o.needs && o.id !== value ? (
            <button
              key={o.id}
              type="button"
              className="vsx-who"
              data-needs="true"
              aria-label={`${o.provider} ${o.model}: ${o.companion ? 'set up on Mac' : 'log in first'}`}
              disabled={o.companion}
              onClick={() => goToAccount(o.account)}
            >
              <Disc mark={o.mark} size="sm" />
              <span>{label(o)}</span>
              <em>{o.companion ? 'Set up on Mac' : 'Log in first'}</em>
            </button>
          ) : (
            <motion.button
              key={o.id}
              type="button"
              role="radio"
              className="vsx-who"
              aria-checked={o.id === value}
              aria-label={`${o.provider} ${o.model}`}
              title={o.detail}
              whileTap={{ scale: 0.96 }}
              onClick={() => o.id !== value && onChange(o.id)}
            >
              <Disc mark={o.mark} size="sm" />
              <span>{label(o)}</span>
            </motion.button>
          )
        )}
      </span>
    </span>
  );
}

export function Thinking({
  name,
  option,
  value,
  names,
  onChange,
}: {
  name: string;
  option?: Option;
  value: string;
  names: Record<string, string>;
  onChange: (level: string) => void;
}) {
  return (
    <span className="vsx-set">
      <span className="vsx-lab">Thinking effort</span>
      {option?.efforts?.length ? (
        <Segmented
          label={`Thinking effort for ${name}`}
          size="sm"
          value={option.efforts.includes(value) ? value : (option.effort ?? option.efforts[0])}
          options={option.efforts.map((id) => ({ id, name: names[id] ?? id }))}
          onChange={onChange}
        />
      ) : (
        <span className="vsx-plain">This model has one.</span>
      )}
    </span>
  );
}

// A prompt that keeps itself as you type. It is as tall as its words, up to a limit; all of it while you are in it.
export function Prompt({
  label,
  value,
  onSave,
  placeholder,
  whole,
  field,
}: {
  label: string;
  value: string;
  onSave: (text: string) => Promise<{ ok: boolean }>;
  placeholder?: string;
  whole?: boolean; // never cut short (a "When" is a few lines)
  field?: string;
}) {
  const { text, change } = useTyped(value, async (words) => (await onSave(words)).ok);
  const box = useRef<HTMLTextAreaElement>(null);
  const measured = useRef({ text: '', width: 0, height: 0 });
  const fit = (all: boolean) => {
    const el = box.current;
    const width = el?.offsetWidth;
    if (!el || !width) return; // (on a page another stands over: it has no height)
    const around = el.parentElement!; // (it keeps its height meanwhile: WebKit moves a page that gets shorter for a moment)
    if (measured.current.text !== text || measured.current.width !== width) {
      around.style.minHeight = `${around.offsetHeight}px`;
      el.style.height = 'auto';
      measured.current = { text, width, height: el.scrollHeight + 2 };
    }
    el.style.height = `${Math.min(measured.current.height, all || whole ? 4000 : 264)}px`;
    around.style.minHeight = '';
  };
  useEffect(() => {
    const el = box.current!;
    const size = () => fit(document.activeElement === el);
    size();
    // (also as a page that was covered is back; a height given by hand stays)
    const observer = new window.ResizeObserver(() => {
      if (measured.current.text !== text || measured.current.width !== el.offsetWidth) size();
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, [text, whole]);
  useEffect(() => {
    // (its letters came after the first look: the same words may stand on other lines now)
    void document.fonts.ready.then(() => {
      measured.current.width = 0;
      fit(document.activeElement === box.current);
    });
  }, []);
  return (
    <textarea
      ref={box}
      className="vs-input vsx-prompt"
      value={text}
      aria-label={label}
      placeholder={placeholder}
      data-field={field}
      onChange={(e) => change(e.target.value)}
      onFocus={whole ? undefined : () => fit(true)}
      onBlur={whole ? undefined : () => fit(false)}
    />
  );
}

// More of the same thing, opened in place by its own name.
export function Open({
  title,
  onOpen,
  children,
}: {
  title: string;
  onOpen?: (open: boolean) => void;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="vsx-open">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
          onOpen?.(!open);
        }}
      >
        <ChevronRight />
        {title}
      </button>
      <Expand open={open}>{children}</Expand>
    </div>
  );
}
