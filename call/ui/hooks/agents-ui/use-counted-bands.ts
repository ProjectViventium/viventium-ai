import { useEffect, useMemo, useState } from 'react';
import { Track } from 'livekit-client';
import type { TrackReferenceOrPlaceholder } from '@livekit/components-react';
import { BARS, callLevel, shown } from '@/lib/call-level';
import { macWindow } from '@/lib/start-call';

/** The bars of a track in the Mac app's window, from the call's own count (lib/sound-graph.ts): the microphone's on its button,
 * and hers where her face is off. Elsewhere none: they measure for themselves there. */
export function useCountedBands(
  from: Track | TrackReferenceOrPlaceholder | undefined,
  count: number
) {
  const [high, setHigh] = useState(0);
  const track = from instanceof Track ? from : from?.publication?.track;
  useEffect(() => {
    if (!macWindow() || !track) return;
    const level = callLevel(track);
    const timer = setInterval(
      () => setHigh((old) => Math.floor(500 * (old + shown(level.db(), BARS))) / 1000),
      50
    );
    return () => {
      clearInterval(timer);
      level.close();
      setHigh(0);
    };
  }, [track]);
  const bands = useMemo(() => new Array<number>(count).fill(high), [count, high]);
  return macWindow() ? bands : undefined;
}
