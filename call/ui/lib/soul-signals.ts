// Keep the presentation boundary free of transcripts, filenames, provider state and job IDs.
export const SOUL_SAVED = 'viv:soul-saved';
export const FEELINGS_CHANGED = 'viv:feelings-changed';
export type SoulCue = 'remembering' | 'observing' | 'reflecting' | 'searching';

type Band = { id: string; on?: boolean; now?: number };
type View = {
  palette?: string;
  presence?: { shown?: string; face?: string; art?: string };
  character?: { on?: boolean; bands?: Band[] };
  recent_pending?: boolean;
};
const IDS = new Set([
  'energy',
  'mood',
  'drive',
  'curiosity',
  'vigilance',
  'care',
  'connection',
  'play',
  'openness',
]);

// A complete room observation. An empty object clears disabled bands. Invalid packets do nothing.
export function liveBands(packet: string): Record<string, number> | undefined {
  try {
    const bands: unknown = JSON.parse(packet);
    if (!bands || typeof bands !== 'object' || Array.isArray(bands)) return;
    if (
      Object.entries(bands).every(
        ([key, n]) => IDS.has(key) && typeof n === 'number' && n >= 0 && n <= 100
      )
    )
      return bands as Record<string, number>;
  } catch {
    // A damaged packet leaves the last good observation in place.
  }
}

// One reaction of hers, as call/soul.py says it. A later kind this page does not know does nothing.
const REACTIONS = ['surprise', 'angry', 'sad', 'sigh', 'stressed', 'laugh', 'heart', 'spark'];
export function reaction(packet: string): [kind: string, size: number] | undefined {
  const [word, kind, size, ...more] = packet.split(':');
  if (word === 'feel' && REACTIONS.includes(kind) && /^[123]$/.test(size) && !more.length)
    return [kind, Number(size)];
}

export function soulView(settings: View) {
  const bands: Record<string, number> = {};
  if (settings.character?.on === true && Array.isArray(settings.character?.bands)) {
    for (const band of settings.character.bands) {
      if (
        band &&
        IDS.has(band.id) &&
        band.on !== false &&
        typeof band.now === 'number' &&
        Number.isFinite(band.now)
      )
        bands[band.id] = Math.max(0, Math.min(100, band.now));
    }
  }
  return {
    shown: settings.presence?.shown === 'soulface' ? ('soulface' as const) : ('dots' as const),
    ...(settings.palette && { palette: settings.palette }),
    ...(settings.presence?.face ? { face: settings.presence.face } : {}),
    ...(settings.presence?.art !== undefined ? { art: settings.presence.art } : {}),
    bands,
    ...(settings.recent_pending === true ? { recentPending: true } : {}),
  };
}

export type SoulSignals = {
  joined: boolean;
  lost?: boolean;
  cue?: SoulCue;
  agent: string;
  talking: boolean;
  mode: string;
  speaker: boolean;
  sending: boolean;
  attaching: boolean;
  workload: number;
};

export function performanceState(s: SoulSignals, input: number, output: number) {
  const connected = s.joined && s.agent !== 'disconnected' && s.agent !== 'failed';
  const participation = s.talking && (s.mode === 'wing' || s.mode === 'listen') ? s.mode : 'talk';
  const audio = {
    in: connected && s.talking ? input : 0,
    out: connected && s.speaker && participation !== 'listen' ? output : 0,
  };
  const workload = connected ? s.workload : 0;
  // The microphone switch is permission to listen. The envelope says when sound actually arrives.
  // A text-only reply still uses the same room. Never label a silent or muted stream as speech.
  let activity = 'present';
  if (!connected) activity = s.lost || s.agent === 'failed' || s.joined ? 'limited' : 'resting';
  else if (['connecting', 'initializing', 'pre-connect-buffering'].includes(s.agent))
    activity = 'waiting';
  else if (audio.in > 0.05) activity = 'listening';
  else if (audio.out > 0.025) activity = 'speaking';
  else if (s.sending) activity = s.attaching ? 'gathering' : 'waiting';
  else if (s.cue && s.agent !== 'speaking') activity = s.cue;
  else if (s.agent === 'thinking') activity = 'thinking';
  else if (workload > 0 && s.agent !== 'speaking') activity = 'working';
  return { activity, participation, audio, workload };
}
