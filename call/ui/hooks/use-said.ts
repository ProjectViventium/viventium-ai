'use client';

import { useEffect, useRef, useState } from 'react';
import { type Track, TrackEvent } from 'livekit-client';
import { Said, pitch } from '@/lib/said';
import { closeGraph, mayOpen, openGraph, quietOn, soundless } from '@/lib/sound-graph';
import { macWindow } from '@/lib/start-call';

const EVERY = 50; // ms between two looks at the microphone's sound

/** 'late' while a sentence said here has waited a moment too long for its words, 'lost' once nothing came of it (lib/said.ts),
 * 'none' while no sound at all comes from the microphone any more (lib/sound-graph.ts), '' otherwise. `words`: what changes when words of theirs come. `typed`: the newest line they typed. `over`: when her agent was last through with a sentence, words or none.
 * `kept`: she is not here yet, and this page keeps what is said for her. `answers`: 'thinks' once their turn is hers, 'speaks' from
 * her first word on. In the Mac's window the ear is closed from then until neither she nor they are to be heard
 * (lib/sound-graph.ts): it never listened while she spoke, and opening it in the middle of their word would cost a piece of it.
 * Where no quiet comes, in a street or a full room, it opens all the same after 8 s. */
export function useSaid(
  track: Track | undefined,
  on: boolean,
  sheSpeaks: boolean,
  words: string,
  typed: string | undefined,
  over: number,
  kept: boolean,
  answers: '' | 'thinks' | 'speaks'
) {
  const [state, setState] = useState<'' | 'late' | 'lost' | 'none'>('');
  const said = useRef<Said>(undefined);
  const speaks = useRef(sheSpeaks);
  speaks.current = sheSpeaks;
  const waits = useRef(kept);
  waits.current = kept;
  const hers = useRef(answers);
  hers.current = answers;
  const previous = useRef(track);
  useEffect(() => {
    const fresh = previous.current !== track;
    previous.current = track;
    if (!on || !track || track.kind !== 'audio') return;
    let context: AudioContext | undefined;
    let source: MediaStreamAudioSourceNode | undefined;
    let analyser: AnalyserNode | undefined;
    let deaf = false; // (no sound graph here: until her next answer her agent's own word is all there is)
    const close = () => {
      source?.disconnect();
      source = undefined;
      closeGraph(context);
      context = analyser = undefined;
    };
    const open = () => {
      close();
      try {
        context = openGraph(true);
        if (!context) return;
        const meter = context.createAnalyser();
        meter.fftSize = 2 ** Math.ceil(Math.log2(context.sampleRate / 24));
        source = context.createMediaStreamSource(new MediaStream([track.mediaStreamTrack]));
        source.connect(meter);
        analyser = meter;
      } catch {
        close();
        deaf = true;
      }
    };
    const quiet = macWindow() ? quietOn(track) : undefined;
    let gone = soundless();
    let off = 0; // (how long the browser itself has said that nothing comes from it)
    const anew = () => {
      gone = soundless();
      quiet?.anew();
      if (quiet) close();
      else open();
    };
    // Talk opens a new track even after joining. Only a microphone already listening needs a pause.
    if (!quiet || ((fresh || waits.current) && !hers.current && !speaks.current)) open();
    track.on(TrackEvent.Restarted, anew); // (another microphone, headphones: the same track with a new sound)
    const heard = (said.current = new Said());
    let last = performance.now();
    let since = 0; // (when the ear was to open or to close, and waits for a quiet moment)
    let sound = new Float32Array(0);
    const look = setInterval(() => {
      const now = performance.now();
      const ms = Math.min(now - last, 2 * EVERY);
      let db = quiet ? quiet.db() : -Infinity;
      if (quiet) {
        if (hers.current) deaf = false;
        const due = hers.current ? !!context : !context && !deaf && mayOpen();
        since = due ? since || now : 0;
        const still = quiet.now(since && now - since);
        if (due && (still || hers.current === 'speaks')) (hers.current ? close : open)();
      }
      if (context && analyser) {
        if (context.state === 'suspended') void context.resume().catch(() => undefined);
        if (sound.length !== analyser.fftSize) sound = new Float32Array(analyser.fftSize);
        analyser.getFloatTimeDomainData(sound);
        const heardNow = pitch(sound, context.sampleRate);
        heard.hear(heardNow, ms, now, speaks.current);
        if (!quiet && context.state === 'running')
          db = 20 * Math.log10(Math.max(heardNow[1], 1e-5));
      }
      last = now;
      off = track.mediaStreamTrack.muted && !track.isMuted ? off + ms : 0;
      // (nobody knows while she speaks, for her voice is taken out of it, and all else with it; nor while the menu bar has Talk,
      // and this one is muted by us)
      const none = gone(speaks.current || track.isMuted ? -Infinity : db, ms) || off > 3000;
      setState(
        heard.late(now, waits.current) ? 'late' : heard.lost(now) ? 'lost' : none ? 'none' : ''
      );
    }, EVERY);
    return () => {
      clearInterval(look);
      track.off(TrackEvent.Restarted, anew);
      quiet?.close();
      said.current = undefined;
      setState('');
      close();
    };
  }, [track, on]);
  useEffect(() => said.current?.answered(performance.now()), [words]);
  useEffect(() => said.current?.typed(performance.now()), [typed]);
  useEffect(() => {
    if (over) said.current?.answered(performance.now(), true);
  }, [over]);
  return state;
}
