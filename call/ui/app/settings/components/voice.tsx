'use client';

import { ChevronDown } from 'lucide-react';
import type { Option, Settings } from '../lib/api';
import { Pair, type Save } from './choices';
import { Pane, Segmented } from './glass';

// What each call mode does, as her agent does it (call/agent.py switch_to, brain/queen.py): Talk answers and brings
// things up; Quiet keeps what it hears, answers only words said to it, and puts finished work in the chat, telling it aloud only
// once spoken to or back in Talk; Listen never
// speaks (it stops at once) and puts finished work in the chat. A mode is for calls: typed messages are always answered.
const MODE_SAYS: Record<string, string> = {
  talk: 'A normal conversation. Viventium AI answers what you say, and can bring things up by itself.',
  wing: 'For when you talk with other people. Viventium AI hears and remembers it all, answers only when you speak to it, and puts finished work in the chat without interrupting.',
  listen:
    'Viventium AI hears and remembers, and never speaks. It stops at once if it is talking. Finished work goes into the chat.',
};

// A plan's row has the name its account has in Accounts (Grok), never the company behind it.
function named(option: Option, settings: Settings): Option {
  const product =
    option.where === 'plan' && settings.accounts.find((a) => a.id === option.account)?.product;
  if (!product || product === option.provider) return option;
  return {
    ...option,
    provider: product,
    title: option.title === option.provider ? product : option.title,
  };
}

// Ears and voice, side by side, sharing their groups: what works now first, the rest one click away; a recording to
// hear a voice first; and the call mode.
export function Voice({
  settings,
  current,
  save,
}: {
  settings: Settings;
  current: boolean;
  save: Save;
}) {
  const mode = settings.call_modes.find((m) => m.id === settings.call_mode);
  const tips = Object.fromEntries(
    settings.call_modes
      .filter((m) => MODE_SAYS[m.id])
      .map((m) => [
        m.id,
        <>
          <b className="vs-tip-name">{m.name}</b>
          <span>{MODE_SAYS[m.id]}</span>
          <span className="vs-tip-foot">While your microphone is on.</span>
        </>,
      ])
  );
  const column = (part: 'listen' | 'talk') => ({
    name: settings.parts[part].name,
    hint: settings.parts[part].hint,
    options: settings.parts[part].options.map((o) => named(o, settings)),
    chosen: settings.choices[part].id,
    // (voice: one of Grok's, picked in its row. It is the same on each row of Grok's.)
    choose: (option: { id: string }, voice?: string) =>
      save({ [part]: { id: option.id, ...(voice && { voice }) } }, (s) => ({
        ...s,
        choices: { ...s.choices, [part]: { id: option.id } },
        parts: !voice
          ? s.parts
          : {
              ...s.parts,
              [part]: {
                ...s.parts[part],
                options: s.parts[part].options.map((o) => (o.voices ? { ...o, voice } : o)),
              },
            },
      })),
  });
  return (
    <Pane title="Voice" id="voice">
      <Pair
        left={column('listen')}
        right={column('talk')}
        settings={settings}
        folds="More with a key or sign-in"
        current={current}
      />
      <div className="vs-foot">
        <span className="vs-kv">
          <span className="vs-h3">Mode</span>
          <span className="vs-hint">{mode?.hint}</span>
        </span>
        <Segmented
          label="Mode"
          value={settings.call_mode}
          options={settings.call_modes}
          tips={tips}
          onChange={(id) => save({ call_mode: id }, (s) => ({ ...s, call_mode: id }))}
        />
      </div>
    </Pane>
  );
}

// Photos and videos: which tool makes them when you ask. The same table as Voice, on purpose, in a card that is closed
// until its title is pressed.
export function Media({
  settings,
  save,
  open,
  onOpen,
}: {
  settings: Settings;
  save: Save;
  open: boolean;
  onOpen: (open: boolean) => void;
}) {
  const column = (kind: 'photos' | 'videos') => ({
    name: settings.media.parts[kind].name,
    hint: settings.media.parts[kind].hint,
    options: settings.media.parts[kind].options,
    chosen: settings.media.choices[kind],
    choose: (option: { id: string }) =>
      save({ media: { kind, id: option.id } }, (s) => ({
        ...s,
        media: { ...s.media, choices: { ...s.media.choices, [kind]: option.id } },
      })),
  });
  return (
    <Pane id="media" className="vs-media">
      <h2 className="vs-title">
        <button
          type="button"
          aria-expanded={open}
          aria-controls="media-choices"
          onClick={() => onOpen(!open)}
        >
          Photos and videos <ChevronDown aria-hidden="true" />
        </button>
      </h2>
      <div id="media-choices" hidden={!open}>
        <Pair left={column('photos')} right={column('videos')} settings={settings} />
      </div>
    </Pane>
  );
}
