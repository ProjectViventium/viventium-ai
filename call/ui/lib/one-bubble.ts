// What somebody says in one go, in one bubble. Her hearing hands a speech over piece by piece, at every short pause, and each
// piece comes as a message of its own. Joined for the eye alone: the messages the page holds, and their numbers, stay as they
// came. What she says in parts comes the same way, and a sentence of hers cut in its middle stands as one line too.
type Line = {
  id: string;
  message: string;
  timestamp?: number; // ms: when its words came
  type?: string;
  from?: { isLocal?: boolean };
  attributes?: Record<string, string>;
  attachedFiles?: unknown[];
  note?: unknown;
  noteError?: string;
  preparing?: string;
};

const PAUSE = 8_000; // ms without a word: what is said then is something new
const LETTER = 80; // ms it takes to say one
const PARTS = 30_000; // ms from one part of hers to the next, at most
// When each piece began, by its number: a hearing that writes along sends a piece again with every word, longer and later each
// time, and where it stands is settled once.
const began = new Map<string, number>();
const since = (line: Line) => {
  const piece = line.attributes?.['lk.segment_id'];
  const known = piece ? began.get(piece) : undefined;
  if (known !== undefined) return known;
  // (a sentence said without a pause comes only when it is over: that long nobody was silent)
  const at = (line.timestamp ?? NaN) - line.message.length * LETTER;
  if (piece && !Number.isNaN(at)) began.set(piece, at);
  return at;
};

/** (components/app/earlier.ts sets the attribute on what her record says was spoken) */
export const isSpoken = (line?: Line): boolean =>
  !!line?.from?.isLocal &&
  (line.type === 'userTranscript' || !!line.attributes?.['viv.spoken']) &&
  !line.attachedFiles?.length;

/** Whether these are the words of a whole piece of theirs: what is written along while they still say it is not. */
export const isWhole = (line: Line): boolean =>
  line.type === 'userTranscript' && line.attributes?.['lk.transcription_final'] !== 'false';

// A recording owns its own words and replay. Removing the line between two notes cannot join them.
const hers = (line: Line) =>
  !line.from?.isLocal &&
  line.type === 'agentTranscript' &&
  !line.attributes?.['viv.approval'] &&
  !line.note &&
  !line.noteError &&
  !line.preparing;
// PageLines sends the same turn number live and in history. A tool can finish after a
// later question. Keep the answer with its question even then, without changing history.
const replyTo = (line: Line) =>
  /:([0-9a-f]{32})$/.exec(line.attributes?.['viv.turn'] ?? line.id)?.[1];

export function underQuestions<T extends Line>(lines: T[]): T[] {
  // every row stays in the part of the talk it came in; only an answer that stands under another question moves to its own
  const parts: T[][] = [[]];
  const of = new Map<string, T[]>();
  for (const line of lines) {
    if (line.from?.isLocal) {
      const part = [line];
      parts.push(part);
      of.set(line.id, part);
    } else (of.get(replyTo(line) ?? '') ?? parts[parts.length - 1]).push(line);
  }
  return parts.flat();
}

const goesOn = (before: Line, line: Line, until: number) =>
  hers(before) &&
  hers(line) &&
  replyTo(before) === replyTo(line) &&
  (line.timestamp ?? NaN) - until < PARTS &&
  !before.attributes?.['viv.speech.interrupted'] &&
  /[\p{L}\p{N},;]\s*$/u.test(before.message) &&
  /^\s*\p{Ll}/u.test(line.message);

/** `lines` with each speech as one, under the first piece's id; the same list where there is nothing to join. A line of hers
 * between two pieces keeps them apart, and what is typed always stands alone. */
export function oneBubble<T extends Line>(lines: T[]): T[] {
  const shown: T[] = [];
  let until = NaN; // (when the last piece's words came)
  for (const line of lines) {
    // (written along while they spoke, and then their sound held no words: call/ears.py Along)
    if (isSpoken(line) && !line.message.trim()) continue;
    const before = shown.at(-1);
    const from = since(line);
    if (before && isSpoken(before) && isSpoken(line) && from - until < PAUSE)
      shown[shown.length - 1] = {
        ...before,
        message: `${before.message.trimEnd()} ${line.message.trim()}`,
      };
    else if (before && goesOn(before, line, until))
      // (how far it is said, and whether it was broken off, is told of its last part)
      shown[shown.length - 1] = {
        ...line,
        id: before.id,
        timestamp: before.timestamp,
        message: `${before.message.trimEnd()} ${line.message.trimStart()}`,
      };
    else shown.push(line);
    until = line.timestamp ?? NaN;
  }
  return shown.length === lines.length ? lines : shown;
}
