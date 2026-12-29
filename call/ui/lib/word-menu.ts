import type { Row, WordList } from './word-list';

export type Choice = { start: number; end: number; text: string; gif: boolean };
type Sign = '/' | '@';
export type Menu = {
  sign: Sign;
  rows: Row[];
  index: number;
  take: (index: number) => void;
  late?: number;
};

function atCaret(field: HTMLTextAreaElement) {
  const { value, selectionStart: end, selectionEnd } = field;
  if (end !== selectionEnd || (end < value.length && !/\s/.test(value[end]))) return;
  const word = /(?:^|\s)([/@])([\p{L}\p{M}\p{N}_.:-]*)$/u.exec(value.slice(0, end));
  if (word)
    return {
      sign: word[1] as Sign,
      start: end - word[2].length - 1,
      end,
      query: word[2],
    };
}

type Word = ReturnType<typeof atCaret>;

function sameWord(a: Word, b: Word) {
  return a && b && a.start === b.start && a.sign === b.sign && a.query === b.query;
}

// The rows are immutable. Fold and split each name once while the list is in use.
const terms = new WeakMap<Row, { name: string; words: string[]; about: string }>();
function searchable(row: Row) {
  let value = terms.get(row);
  if (!value) {
    const name = row.name.toLowerCase();
    value = { name, words: name.split(/[^\p{L}\p{N}]+/u), about: row.about.toLowerCase() };
    terms.set(row, value);
  }
  return value;
}

function matches(rows: Row[], query: string) {
  if (!query) {
    // Six rows are in sight: the sites used most stand behind Computer and two apps. Letters find the rest.
    const sites = rows.filter((row) => row.kind === 'website').slice(0, 3);
    const rest = rows.filter((row) => !row.quiet && !sites.includes(row));
    return [...rest.slice(0, 3), ...sites, ...rest.slice(3)];
  }
  const exact: Row[] = [],
    starts: Row[] = [],
    words: Row[] = [],
    details: Row[] = [],
    quiet: Row[] = [];
  const showQuiet = /\p{L}.*\p{L}/u.test(query);
  for (const row of rows) {
    if (row.quiet && !showQuiet) continue;
    const term = searchable(row);
    let group;
    if (term.name === query) group = exact;
    else if (term.name.startsWith(query)) group = starts;
    else if (term.words.some((part) => part.startsWith(query))) group = words;
    else if (term.about.includes(query)) group = details;
    if (group) (row.quiet ? quiet : group).push(row);
  }
  return exact.concat(starts, words, details, quiet);
}

// Keep keyboard focus and native editing in the textarea. Handle a menu key before React sends it.
export function watchWords(
  field: HTMLTextAreaElement,
  list: WordList,
  show: (menu?: Menu) => void,
  insert: (choice: Choice) => void
) {
  const doc = field.ownerDocument;
  const guard = new AbortController();
  const options = { signal: guard.signal };
  let word: Word;
  let dismissed: Word;
  let menu: Menu | undefined;
  let inserting = false;
  let steered = false;
  let scrolled = false;
  let shifted = false;
  let observed = field.value;

  function close() {
    word = undefined;
    if (menu) show(undefined);
    menu = undefined;
  }
  function moved() {
    if (word && !sameWord(word, atCaret(field))) close();
  }
  function take(index: number) {
    moved();
    const row = menu?.rows[index];
    if (!word || !row) return;
    const { start, end, sign } = word;
    close();
    const gif = row.kind === 'gif';
    const text = sign + (gif ? 'gif' : row.name) + (gif || end === field.value.length ? ' ' : '');
    inserting = true;
    try {
      insert({ start, end, text, gif });
    } finally {
      observed = field.value;
      inserting = false;
    }
    window.dispatchEvent(new Event('viv:selection'));
    list.used(row);
  }
  function input() {
    observed = field.value;
    const next = atCaret(field);
    if (sameWord(dismissed, next) || sameWord(word, next)) return;
    dismissed = undefined;
    if (!next) return close();
    const rows = matches(list.rows(next.sign), next.query.toLowerCase());
    if (
      (rows.length || next.sign === '@') &&
      (!menu || next.sign !== menu.sign || next.start !== word?.start)
    )
      list.opened(next.sign === '@');
    word = next;
    steered = scrolled = false;
    menu = rows.length ? { sign: word.sign, rows, index: 0, take } : undefined;
    show(menu);
  }
  function keydown(e: KeyboardEvent) {
    if (e.key === 'Shift') shifted = true;
    if (
      !menu ||
      e.isComposing ||
      e.keyCode === 229 ||
      // (a touch keyboard says Shift for a capital nobody pressed: as in the message box, only a real key counts)
      (e.shiftKey && (shifted || !window.matchMedia?.('(pointer: coarse)').matches)) ||
      e.metaKey ||
      e.ctrlKey ||
      e.altKey
    )
      return;
    moved();
    if (!menu || !['ArrowDown', 'ArrowUp', 'Escape', 'Tab', 'Enter'].includes(e.key)) return;
    // Let the composer's normal Return handler send the completed word, and words that only a description
    // knows ("open /Users"). GIF opens the picker instead.
    const row = menu.rows[menu.index];
    const query = word?.query.toLowerCase() ?? '';
    const term = searchable(row);
    const found = term.name.startsWith(query) || term.words.some((part) => part.startsWith(query));
    // A place alone says nothing yet: Return completes it, and the next one sends what they want there.
    const alone = menu.sign === '@' && field.value.trim() === '@' + word?.query;
    const whole = row.kind !== 'gif' && term.name === query && !alone;
    if (e.key === 'Enter' && (whole || (!found && !steered))) return close();
    e.preventDefault();
    e.stopPropagation();
    if (e.key === 'Escape') {
      dismissed = word;
      return close();
    }
    if (e.key === 'Tab' || e.key === 'Enter') {
      if (!e.repeat) take(menu.index);
      return;
    }
    const n = menu.rows.length;
    const index = (menu.index + (e.key === 'ArrowDown' ? 1 : -1) + n) % n;
    steered = true;
    menu = { ...menu, index, late: undefined };
    show(menu);
  }

  // Run after the editor's own input handler. A render from the field itself
  // can restore the previous controlled value in WebKit, losing the first @ or /.
  doc.addEventListener(
    'input',
    (event) => {
      if (event.target !== field || inserting) return;
      observed = field.value;
      const e = event as InputEvent;
      if (e.isComposing || /Paste|Drop|history/.test(e.inputType)) close();
      else input();
    },
    options
  );
  field.addEventListener('keydown', keydown, options);
  field.addEventListener(
    'keyup',
    (e) => {
      if (e.key === 'Shift') shifted = false;
    },
    options
  );
  field.addEventListener('compositionstart', close, options);
  field.addEventListener('compositionend', input, options);
  field.addEventListener('blur', close, options);
  // The Mac can bring the first letter into an unfocused field without an input event.
  doc.addEventListener(
    'selectionchange',
    () => {
      if (doc.activeElement === field && !inserting && field.value !== observed) input();
      else moved();
    },
    options
  );
  for (const name of ['wheel', 'pointerdown'])
    doc.addEventListener(name, () => (scrolled = true), { ...options, passive: true });
  // A pointer over a row is a hand in the list too: late rows do not slide another one under it.
  doc.addEventListener(
    'pointermove',
    (e) => {
      if ((e.target as Element | null)?.closest?.('[role="listbox"]')) scrolled = true;
    },
    { ...options, passive: true }
  );
  // The first letter may already be there when the lazy chunk arrives.
  if (doc.activeElement === field && field.value !== '/gif') input();
  // The box stands on the composer and grows upwards: late rows go above, so nothing moves under a finger.
  const unsubscribe = list.subscribe((result) => {
    if (result === 'clear') return close();
    if (result !== 'fresh' || !word || !sameWord(word, atCaret(field))) return;
    const seen = new Set(menu?.rows.map((row) => row.id));
    const found = matches(list.rows(word.sign), word.query.toLowerCase());
    const added = found.filter((row) => !seen.has(row.id));
    const still = new Set(found.map((row) => row.id));
    const stood = menu?.rows.filter((row) => still.has(row.id)) ?? [];
    if (!added.length && stood.length === (menu?.rows.length ?? 0)) return;
    if (!found.length) return close();
    // Nobody has moved in it yet: the usual order. Else what is in sight stays, and late rows go above.
    if (!steered && !scrolled) {
      menu = { sign: word.sign, rows: found, index: 0, take };
      return show(menu);
    }
    const late = menu ? added.length : 0;
    const chosen = menu?.rows[menu.index]?.id;
    const rows = [...added, ...stood];
    const index = Math.max(
      0,
      rows.findIndex((row) => row.id === chosen)
    );
    menu = { sign: word.sign, rows, index, take, late };
    show(menu);
  });
  return () => {
    unsubscribe();
    guard.abort();
  };
}

// A GIF selected inside a draft has a caption on either side. Only new search
// words between those two pieces may go to the existing GIF picker.
export function gifRange(before: string, after: string) {
  if (!before && !after) return;
  function query(value: string) {
    if (!value.startsWith(before) || !value.endsWith(after)) return;
    const command = value.slice(before.length, value.length - after.length);
    if (/^\/gif(?: [^\n]*)?$/.test(command)) return command;
  }
  return {
    caption: before + after,
    wrap: (command: string) => before + command + after,
    query,
    match: (value: string) => query(value) && value,
  };
}

export type GifRange = ReturnType<typeof gifRange>;

// A new list gets one index, shared by the draft and the visible messages.
const indexes = new WeakMap<Row[], { names: Map<string, Row>; longest: number }>();
function placeIndex(places: Row[]) {
  const kept = indexes.get(places);
  if (kept) return kept;
  const names = new Map<string, Row>();
  let longest = 0;
  for (const place of places) {
    if (!names.has(place.name)) names.set(place.name, place);
    longest = Math.max(longest, place.name.length);
  }
  const index = { names, longest };
  indexes.set(places, index);
  return index;
}

// Render only whole place names. The text in the message, clipboard and outbox stays identical.
export function placeWords(text: string, places: Row[]) {
  const { names, longest } = placeIndex(places);
  const parts: (string | Row)[] = [];
  let end = 0;
  for (const match of text.matchAll(/(?:^|\s)@/g)) {
    const at = match.index + match[0].length - 1;
    if (at < end) continue;
    let found: Row | undefined;
    // Check possible word ends, longest first, instead of trying every app at every @.
    for (let i = Math.min(text.length, at + 1 + longest); i > at + 1; i--) {
      if (
        i === text.length ||
        /[\s!?,:;)}\]]/.test(text[i]) ||
        (text[i] === '.' && (i + 1 === text.length || /\s/.test(text[i + 1])))
      ) {
        found = names.get(text.slice(at + 1, i));
        if (found) break;
      }
    }
    if (!found) continue;
    parts.push(text.slice(end, at), found);
    end = at + 1 + found.name.length;
  }
  parts.push(text.slice(end));
  return parts;
}

// Backspace next to a choice includes its completion space. A selection, a partial
// name and an address like name@place remain ordinary text.
export function placeAtDelete(text: string, places: Row[], at: number, backward: boolean) {
  let start = 0;
  for (const part of placeWords(text, places)) {
    if (typeof part === 'string') {
      start += part.length;
      continue;
    }
    const end = start + 1 + part.name.length;
    const after = end + Number(text[end] === ' ');
    if (backward ? at > start && at <= after : at >= start && at < end)
      return { start, end: after };
    start = end;
  }
}
