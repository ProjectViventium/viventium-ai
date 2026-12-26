'use client';

import { useEffect, useRef, useState } from 'react';
import { type LocalAudioTrack, type Track, TrackEvent, createAudioAnalyser } from 'livekit-client';
import { Said, pitch } from '@/lib/said';

const EVERY = 50; // ms between two looks at the microphone's sound

/** 'late' while a sentence said here has waited a moment too long for its words, 'lost' once nothing came of it, ''
 * otherwise (lib/said.ts). `words`: what changes when words of theirs come. `typed`: the newest line they typed. `over`: when her agent was last through with a sentence, words or none.
 * `kept`: she is not here yet, and this page keeps what is said for her. */
export function useSaid(
  track: Track | undefined,
  on: boolean,
  sheSpeaks: boolean,
  words: string,
  typed: string | undefined,
  over: number,
  kept: boolean
) {
  const [state, setState] = useState<'' | 'late' | 'lost'>('');
  const said = useRef<Said>(undefined);
  const speaks = useRef(sheSpeaks);
  speaks.current = sheSpeaks;
  const waits = useRef(kept);
  waits.current = kept;
  useEffect(() => {
    if (!on || !track || track.kind !== 'audio') return;
    let meter: ReturnType<typeof createAudioAnalyser> | undefined;
    const close = () => void meter?.cleanup().catch(() => undefined);
    const open = () => {
      close();
      meter = undefined;
      try {
        meter = createAudioAnalyser(track as LocalAudioTrack, { cloneTrack: false });
        meter.analyser.fftSize = 2 ** Math.ceil(Math.log2(meter.analyser.context.sampleRate / 24));
      } catch {
        // No sound graph here: her agent's own word is all there is.
      }
    };
    open();
    track.on(TrackEvent.Restarted, open); // (another microphone, headphones: the same track with a new sound)
    const heard = (said.current = new Said());
    let last = performance.now();
    let sound = new Float32Array(0);
    const look = setInterval(() => {
      const now = performance.now();
      if (meter) {
        const { analyser } = meter;
        if (analyser.context.state === 'suspended')
          void (analyser.context as AudioContext).resume().catch(() => undefined);
        if (sound.length !== analyser.fftSize) sound = new Float32Array(analyser.fftSize);
        analyser.getFloatTimeDomainData(sound);
        const heardNow = pitch(sound, analyser.context.sampleRate);
        heard.hear(heardNow, Math.min(now - last, 2 * EVERY), now, speaks.current);
      }
      last = now;
      setState(heard.late(now, waits.current) ? 'late' : heard.lost(now) ? 'lost' : '');
    }, EVERY);
    return () => {
      clearInterval(look);
      track.off(TrackEvent.Restarted, open);
      said.current = undefined;
      setState('');
      close();
    };
  }, [track, on]);
  useEffect(() => said.current?.answered(performance.now()), [words]);
  useEffect(() => said.current?.typed(performance.now()), [typed]);
  useEffect(() => said.current?.answered(performance.now(), true), [over]);
  return state;
}
