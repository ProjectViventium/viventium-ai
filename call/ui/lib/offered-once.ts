// Each file she offers, shown once where her words carry it. Telling a Worker's result, her agent offers its file first
// (call/agent.py show_file: a row that is only the file's link, as core/attachments.py link() writes it), and then she
// tells the result; when her words carry the same file's link (a model copies it from the result), the page showed it
// twice, live and again from her record. Decided on the offer row's exact form and the
// file's id, never on her words: what she wrote and the record stay exactly as they are.

// (an offer row: one link to a file of hers, nothing else; its label as link() escapes it)
const OFFER = /^\[(?:\\.|[^\\[\]\n])*\]\(#viv-file-([a-f0-9]{32})\)$/;
// (her code, where a link is her literal text, not a link)
const CODE = /```[\s\S]*?(?:```|$)|`[^`\n]*`/g;

// LiveKit may deliver a download destination a few characters at a time. Show the
// label while Markdown still sees plain paragraph text. Only a complete FileLink
// can turn the label into a download. Never change a caption or its saved bytes.
export function fileLabel(text: string): string {
  return text.replace(/\[([^\[\]\n]+)\]\((#[^\s)]*)$/, (source, label, href) =>
    '#viv-file-'.startsWith(href) || href.startsWith('#viv-file-') ? label + '…' : source
  );
}

type Said = {
  id?: string;
  message: string;
  timestamp?: number;
  type?: string;
  from?: { isLocal?: boolean };
  attributes?: Record<string, string>;
};

/** The mark of a line said in another window or on Telegram (components/app/earlier.ts useEarlier). It stands among this
 * window's own by its time (amongst), and is read as a talk of its own: her answer here is never the answer to it. */
export const ELSEWHERE = 'viv.elsewhere';
export const elsewhere = (line: Said) => !!line.attributes?.[ELSEWHERE];

/** A reply that consists entirely of a file reference must not silently disappear.
 * Other standalone paragraphs in a longer report can still be omitted as before. */
export function fileOnlyAnswer(messages: Said[], index: number): boolean {
  const row = messages[index];
  if (row.from?.isLocal || !OFFER.test(row.message?.trim() ?? '')) return false;
  const near = (step: number) => {
    let at = index + step;
    while (messages[at] && elsewhere(messages[at]) !== elsewhere(row)) at += step;
    return messages[at];
  };
  const next = near(1);
  return !!near(-1)?.from?.isLocal && (!next || !!next.from?.isLocal);
}

/** The messages as shown: an offer row is left out when a later message of hers, before their next one, links the same named
 *  file outside code (her words carry it). An offer she does not repeat stays, as does every other message. */
export function offeredOnce<T extends Said>(messages: T[]): T[] {
  return messages.filter((said, n) => {
    if (said.from?.isLocal) return true;
    const row = said.message?.trim() ?? '';
    if (!OFFER.test(row)) return true;
    for (const later of messages.slice(n + 1)) {
      if (later.from?.isLocal) return true;
      // The same target under a different name is not a replacement for the real offer.
      if ((later.message ?? '').replace(CODE, '').includes(row)) return false;
    }
    return true;
  });
}

/** The mark of a line of her record that was put in the chat, not said (components/app/earlier.ts). */
export const PUT_THERE = 'viv.put_there';
const putThere = (line: Said) =>
  !line.attributes?.['viv.approval'] &&
  (line.type === 'chatMessage' || !!line.attributes?.[PUT_THERE]);
const bareWords = (line: Said) => line.message.replace(/\s+/g, '');

/** The messages as shown: a result written in the chat and said aloud later, word for word, is that same line being said, as
 * far as she is with it, so no second one stands for it, whatever was said between. Only what comes behind a line of hers: an
 * answer to them always stands. Said to its end once, the same words later are something new. Fewer words are the same line
 * only while she still says them (`saying`, its id: hooks/use-thought.ts useSaying): "Done." is a line of its own. */
export function saidOnce<T extends Said>(messages: T[], saying = ''): T[] {
  const written: string[] = [];
  return messages.filter((line, n) => {
    const words = bareWords(line);
    if (line.from?.isLocal || !words) return true;
    if (putThere(line)) {
      written.push(words);
      return true;
    }
    const before = messages[n - 1];
    const answers = !before || !!before.from?.isLocal;
    const begun = !!saying && line.id === saying;
    const at = answers
      ? -1
      : written.findLastIndex((one) => one === words || (begun && one.startsWith(words)));
    if (at >= 0 && written[at] === words) written.splice(at, 1);
    // (her record keeps an offered file as its bare link, with no mark: it stands there as well)
    if (at < 0 && OFFER.test(line.message.trim())) written.push(words);
    return at < 0;
  });
}

// The agent sends a file row before its report. A second URL labelled with that same
// filename is ambiguous. Keep the native download and render the other label as text.
// Use the exact serialized offer (core.attachments.link) within this reply only.
const DELIVERY = /^\[Download ((?:\\.|[^\\[\]\n])+)\]\(#viv-file-([a-f0-9]{32})\)$/;
export type ReplyFiles = ReadonlyMap<string, string>;

export function replyFiles<T extends Said>(messages: T[]): Map<T, ReplyFiles> {
  const byReply = new Map<T, ReplyFiles>();
  const waiting = new Map<boolean, Map<string, string>>(); // (offered and not reported yet: in this window, or elsewhere)
  for (const line of messages) {
    const files = waiting.get(elsewhere(line));
    if (line.from?.isLocal) {
      waiting.delete(elsewhere(line));
      continue;
    }
    const row = DELIVERY.exec(line.message?.trim() ?? '');
    if (row) {
      const group = files ?? new Map<string, string>();
      group.set(row[1].replace(/\\([\\[\]])/g, '$1'), row[2]);
      waiting.set(elsewhere(line), group);
    } else if (files) {
      byReply.set(line, files);
      waiting.delete(elsewhere(line)); // only the report immediately after this group of offers
    }
  }
  return byReply;
}

export function repeatsDownload(
  label: string,
  files: ReplyFiles | undefined,
  offered: { known: boolean; ids: ReadonlySet<string> }
): boolean {
  const id =
    files?.get(label) ??
    (label.startsWith('Download ') ? files?.get(label.slice('Download '.length)) : undefined);
  return !!id && (!offered.known || offered.ids.has(id));
}

// A line that dropped and came back without the page closing it: her history comes again and holds what this page has
// already received, so those lines are shown once, from the history. A line it does not hold (one just sent, an answer
// still being said) stays.
const alike = (a: string, b: string) =>
  a === b || (a.length > 40 && b.length > 40 && a.slice(0, 40) === b.slice(0, 40)); // (an answer cut short ends earlier)

// A line's row is written as it ends, on the clock that stamped its beginning: one of before it is another line, however alike.
const SLACK = 5000; // ms
const before = (row: Said, line: Said) => (row.timestamp ?? 0) < (line.timestamp ?? 0) - SLACK;

/** The received lines that the history holds too, by their ids, each with the line of it that stands for it: one for one, but
 * what they say with a pause in it is one line of her record and one here for each part (LiveKit ends one at every pause). */
export function heldInHistory<T extends Said & { id: string }>(
  history: T[],
  received: T[]
): Map<string, T> {
  const left = history.map((row) => ({ row, his: !!row.from?.isLocal, said: row.message.trim() }));
  const held = new Map<string, T>();
  for (const line of [...received].reverse()) {
    // (files that went along with what they said: one line of her record with those words, whose turn it names)
    const beside = line.attributes?.['viv.beside'];
    const words = beside && history.find((row) => row.attributes?.['viv.said'] === beside);
    if (words) held.set(line.id, words);
    if (line.attributes?.['viv.turn']) continue; // (known by its own number: lib/chat-receipt.ts)
    const said = line.message.trim();
    const at = left.findLastIndex(
      (one) => one.his === !!line.from?.isLocal && alike(one.said, said) && !before(one.row, line)
    );
    if (at >= 0) held.set(line.id, left.splice(at, 1)[0].row);
    else if (line.from?.isLocal && said) {
      // (the first written since it began)
      const turn = left.find((one) => one.his && (one.row.timestamp ?? 0) >= (line.timestamp ?? 0));
      if (turn?.said.includes(said)) held.set(line.id, turn.row);
    }
  }
  return held;
}

export const shownInHistory = <T extends Said & { id: string }>(history: T[], received: T[]) =>
  new Set(heldInHistory(history, received).keys());

/** The lines of this window with what was said elsewhere since among them (`beside`: components/app/earlier.ts useEarlier), each
 * by its time: it stands before the first of them that came later, and before each that still waits for her answer. */
export function amongst<T extends { timestamp?: number; attributes?: Record<string, string> }>(
  lines: T[],
  beside: T[]
): T[] {
  // Both words and takes can wait offline. Live copies carry an elapsed time,
  // so a phone ahead of this clock cannot push a message into the future.
  const at = (line: T) => {
    const a = line.attributes;
    const time = line.timestamp || 0;
    const sent = Number(a?.['viv.sentAt']);
    if (Number.isSafeInteger(sent) && sent > 0) return sent;
    const age = Number(a?.['viv.ageMs']);
    if (Number.isSafeInteger(age) && age >= 0 && age < time) return time - age;
    return Number(a?.['viv.noteAt']) || time;
  };
  const timed = (line: T) => {
    const a = line.attributes;
    return !!a && !a['viv.later'] && !!(a['viv.noteAt'] || a['viv.sentAt'] || a['viv.ageMs']);
  };
  if (!beside.length && !lines.some(timed)) return lines;
  const insert = [...beside, ...lines.filter(timed)].sort((a, b) => at(a) - at(b));
  const all: T[] = [];
  let next = 0;
  for (const line of lines) {
    if (timed(line)) continue;
    while (next < insert.length && (line.attributes?.['viv.later'] || at(insert[next]) < at(line)))
      all.push(insert[next++]);
    all.push(line);
  }
  return all.concat(insert.slice(next));
}
