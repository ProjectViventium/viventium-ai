'use client';

import { useId, useState } from 'react';
import { Check as CheckIcon, ChevronDown } from 'lucide-react';
import type { GrokVoice, Option } from '../lib/api';
import { Expand, Play, useChoiceKeys } from './glass';
import './voices.css';

// Grok has more voices than Eve. Its row stays one row: the name in it opens the others in place, each to hear and to
// pick. xAI's own list (core/grok_voices.py): the few it names for an assistant first, the rest behind More choices.

export const voiceOf = (option: Option) => option.voices?.find((v) => v.id === option.voice);

export function VoiceName({
  name,
  open,
  controls,
  onOpen,
}: {
  name: string;
  open: boolean;
  controls: string;
  onOpen: () => void;
}) {
  return (
    <button
      type="button"
      className="vs-voice-open"
      aria-label={`${name}: other voices`}
      aria-expanded={open}
      aria-controls={open ? controls : undefined}
      onClick={(e) => {
        e.stopPropagation();
        onOpen();
      }}
    >
      <span className="vs-name">{name}</span>
      <ChevronDown aria-hidden="true" />
    </button>
  );
}

// few: the ones shown first when it was opened, null while it is closed. (A pick from More choices stays where it was
// pressed; opened the next time, it is among the few.)
export function Voices({
  option,
  on,
  few,
  id,
  silent,
  onSilent,
  onPick,
}: {
  option: Option;
  on: boolean;
  few: string[] | null;
  id: string;
  silent: string;
  onSilent: (id: string) => void;
  onPick: (voice: string) => void;
}) {
  const [more, setMore] = useState(false);
  const keys = useChoiceKeys<HTMLDivElement>();
  const rest = useId();
  const all = option.voices ?? [];
  const mine = (voice: GrokVoice) => `${option.id}/${voice.id}`; // (apart from its row's own button)
  const mute = all.find((v) => mine(v) === silent);
  const one = (voice: GrokVoice) => {
    const picked = on && voice.id === option.voice;
    return (
      <div key={voice.id} className="vs-voice">
        {voice.sample && (
          <Play
            sample={voice.sample}
            by={option.id}
            name={voice.name}
            onSilent={(none) => onSilent(none ? mine(voice) : '')}
          />
        )}
        <button
          type="button"
          role="radio"
          aria-checked={picked}
          aria-label={voice.name}
          className="vs-voice-pick"
          onClick={() => !picked && onPick(voice.id)}
        >
          <span>
            <span className="vs-name">{voice.name}</span>
            {voice.says && <small>{voice.says}</small>}
          </span>
          {picked && <CheckIcon strokeWidth={3} aria-hidden="true" />}
        </button>
      </div>
    );
  };
  const later = all.filter((v) => !few?.includes(v.id));
  return (
    <div className="vs-voices" onClick={(e) => e.stopPropagation()}>
      <Expand open={!!few}>
        <div
          className="vs-voices-in"
          id={id}
          role="radiogroup"
          aria-label={`Voices of ${option.provider}`}
          ref={keys.ref}
          onKeyDown={keys.onKeyDown}
        >
          <div className="vs-voices-few">{all.filter((v) => few?.includes(v.id)).map(one)}</div>
          <Expand open={more}>
            <div className="vs-voices-few" id={rest}>
              {later.map(one)}
            </div>
          </Expand>
          {(later.length > 0 || mute) && (
            <div className="vs-voices-foot">
              <small className="vs-warn" role="status">
                {mute && `${mute.name} could not be played just now.`}
              </small>
              {later.length > 0 && (
                <button
                  type="button"
                  className="vs-co-link"
                  aria-expanded={more}
                  aria-controls={more ? rest : undefined}
                  onClick={() => setMore(!more)}
                >
                  {more ? 'Fewer choices' : 'More choices'}
                </button>
              )}
            </div>
          )}
        </div>
      </Expand>
    </div>
  );
}
