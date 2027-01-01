'use client';

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { BookOpen, Brain, ChevronRight, Clock, MessagesSquare, Search } from 'lucide-react';
import { Expand, Pane } from '../components/glass';
import { Sheet } from '../components/mind';
import { useOnPhone } from '../components/on-phone';
import { askPage } from '../lib/api';
import { useKept } from '../lib/kept';
import { owe, settle } from '../lib/last';
import './memory.css';

// Memory: what Viventium remembers about you, where it comes from, and putting it right. Every line can be corrected in
// place (click it, type, Enter) or forgotten (one click, and an undo); the same changes her voice tools make
// (brain/memory_tools.py), listed once. A change is kept in Viventium's own list and never edits your notes. Read and
// changed by settings/memory.py, through /api/settings/memory.

type Item = {
  id: string; // file:line, or row:number:digest for a message: the place a change names
  kind: string; // core, saved, summary, sensitive, original, history, conversation, correction (still kept: its Undo)
  change?: string; // (a correction still in force: its change, which its Undo takes back)
  path: string;
  source: string;
  date: string;
  text: string; // as Viventium reads it (what you forgot is not in it)
  whole?: string; // (a line learned from another app or put right, as it stands with its marks: what a change names)
  fixed?: string; // (how they corrected it, in words)
  mark?: string; // stands for the line as your file has it (never its words): what a change from this page names
};
type Standing = {
  id: string;
  section: string;
  text: string;
  mark: string;
  now?: string;
  corrected?: number;
  change?: string;
};
type Conversation = {
  id: string;
  title: string;
  source: string;
  date: string;
  facts: string[];
  unreadable?: string;
};
type Change = {
  id: string;
  at: number;
  kind: 'correct' | 'forget';
  said: string;
  words: string;
  title: string;
  places: number;
  undone: boolean;
  where: '' | 'moved' | 'edited' | 'gone' | 'stale'; // a saved reference no longer names the same message
};
type Status = {
  life: boolean;
  index: { passages?: number };
  meaning: boolean;
  model: boolean;
  meaning_off: boolean; // this Mac's setup has no search by meaning (MEMORY_EMBED=off: settings/memory.py)
  record: number;
  carried_days: number; // a new conversation's span (core/relationship.py RECENT_SPAN)
  core: string;
  core_due: boolean;
};
type Recent = {
  on: boolean;
  reason?: 'invalid' | 'cut' | 'cancelled';
  state?: string;
  checked?: number;
  after?: number;
  prepared?: number;
  sources?: Record<
    string,
    { messages: number; skipped: number; available: boolean; limited: boolean; latest?: number }
  >;
  notes?: { at: number; app: string; note: string; label?: string; when?: string }[];
};
type Memory = {
  recent?: Recent;
  life: boolean;
  status: Status;
  standing: Standing[];
  conversations: Conversation[];
  changes: Change[];
  unreadable?: string; // (its list of changes cannot be read: nothing of memory is shown)
};
type Receipt = {
  id: string;
  places: number;
  still?: Item[]; // Other places that still hold the old words.
  from?: Item[]; // (a line of a summary forgotten: the messages it may have come from, to forget too)
};
type Answer = {
  ok: boolean;
  why?: string;
  warning?: string;
  state?: Memory;
  receipt?: Receipt;
  found?: Item[];
  still?: Item[]; // (what holds a line just forgotten in other words: looked for after the forget)
  look?: Item[]; // (an older conversation's forget: its messages first, nothing changed yet)
  all?: string; // (and the one reference that names all of them)
};
type Save = (change: Record<string, unknown>, now?: (s: Memory) => Memory) => Promise<Answer>;

const PAGE = 'memory';

// The line a change names, as this page showed it: a line edited since is refused, never the one there now.
const named = (item: { id: string; mark?: string }) => (item.mark ? { [item.id]: item.mark } : {});
// A place forgotten where the page shows no list of where else it is kept (a look's line, a place offered under a
// forget): only the reminders that hold it are (finding the others asks her helper to read every place found).
const offered = (item: Item) => ({
  what: item.whole ?? item.text,
  passages: [item.id],
  shown: named(item),
  still: 'reminders',
});
// A look, never a change: beside the page's saves, so none of them waits for it.
const ask = async (body: Record<string, unknown>, phone: boolean) => {
  const reply = await askPage('memory', phone, body).catch(() => null);
  return (reply?.ok ? await reply.json() : { ok: false }) as Answer;
};
const NO_LOOK = 'The look could not be made just now.';
// (a line of a summary forgotten: its words are the summary's, so the message it came from is offered too)
const FROM = 'That line is in the summary’s own words. It may have come from what was said:';

const day = (iso: string) =>
  iso
    ? new Date(`${iso}T12:00`).toLocaleDateString([], {
        day: 'numeric',
        month: 'short',
        year: 'numeric',
      })
    : '';
const when = (at: number) =>
  new Date(at * 1000).toLocaleDateString([], { day: 'numeric', month: 'short' });
// What a change does, said plainly: Viventium's own list changes, your notes do not.
const KEPT = 'Viventium AI goes by this from now on. Your own notes are not changed.';
const GONE = 'Forgotten here.';

function Undo({ run }: { run: () => void }) {
  return (
    <button type="button" className="vs-missing" data-link="true" onClick={run}>
      Undo
    </button>
  );
}

type Correct = (next: string, current?: Item) => Promise<Answer>;

// (a Mac that is there but could not save it just now is asked again by itself, ever more slowly; one that was away, as it is back)
async function sendLater(
  change: Correct,
  words: string,
  warn?: (why: string) => void,
  wait = 5_000
) {
  const answer = await change(words);
  if (answer.ok) return;
  if (answer.why) return warn?.(answer.why);
  owe(() => void sendLater(change, words, warn, Math.min(wait * 2, 60_000)));
  window.setTimeout(settle, wait);
}

// One line of memory. Click its words to put them right. Forget applies to this line, and so does Return on a line
// emptied (leaving it empty any other way brings it back). It dims at the press, until the forget is answered.
function Line({
  text,
  source,
  hint,
  title,
  change,
  forget,
  forgetFrom,
  undo,
  save,
  state,
  onGone,
  fresh,
}: {
  text: string;
  source?: string;
  hint?: string;
  title?: string;
  change?: Correct;
  forget?: () => Promise<Answer>;
  forgetFrom?: (item: Item) => Promise<Answer>; // (a summary's line gone: forget a message it may have come from)
  undo: (id: string) => Promise<Answer>;
  save?: Save; // (once it is forgotten: cancels a reminder that still holds it)
  state?: Memory; // (what the page shows, for a line of it: a forgotten one stays dim until a newer one comes)
  onGone?: (answer: Answer) => void; // (a line of the page's own state leaves it: the page shows it gone, with its undo)
  fresh?: number; // (a new search, independent of edits to its results)
}) {
  const [editing, setEditing] = useState(false);
  const [shown, setShown] = useState(text);
  const [taken, setTaken] = useState(false);
  const [done, setDone] = useState<(Receipt & { words: string; warning?: string }) | null>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  const phone = useOnPhone();
  const offline = !!phone?.offline;
  const [unsent, setUnsent] = useState('');
  const [refusal, setRefusal] = useState<Answer>();
  const waiting = !!unsent && !refusal;
  const [sending, setSending] = useState('');
  // Keep the revision they opened, even if a newer read arrives before Retry.
  const draft = {
    change,
    text,
    draft: '',
    left: false,
    writing: false,
  };
  const edit = useRef(draft);
  useEffect(() => setShown(text), [text, fresh]);
  useEffect(() => setTaken(false), [state]);
  useEffect(() => setDone(null), [fresh]);
  useEffect(() => {
    if (!editing || !field.current || waiting) return;
    field.current.focus();
    field.current.setSelectionRange(field.current.value.length, field.current.value.length);
  }, [editing, waiting]);
  const discard = () => {
    edit.current.draft = '';
    setUnsent('');
    setRefusal(undefined);
    setEditing(false);
    setShown(text);
  };
  const keep = async (next: string) => {
    const words = next.trim();
    const opened = edit.current;
    if (opened.writing) return;
    if (!opened.change || !words || words === opened.text.trim()) return discard();
    opened.draft = words;
    setRefusal(undefined);
    if (offline) return setUnsent(words);
    setUnsent('');
    setEditing(false);
    opened.writing = true;
    setSending(words);
    setShown(words);
    const answer = await opened.change(words);
    opened.writing = false;
    setSending('');
    if (opened.left) {
      if (phone && !answer.ok) {
        if (answer.why) phone.warn(answer.why);
        else void sendLater(opened.change, words, phone.warn);
      }
      return;
    }
    if (!answer.ok) {
      const current = answer.look?.[0];
      setShown(current?.text ?? text);
      if (phone || current) {
        if (answer.why) {
          opened.draft = '';
          if (current && change) {
            opened.text = current.text;
            opened.change = (next) => change(next, current);
          }
          setRefusal(answer);
        }
        setUnsent(words);
        setEditing(true);
      }
      return;
    }
    opened.draft = '';
    if (answer.receipt) setDone({ ...answer.receipt, words: KEPT, warning: answer.warning });
  };
  const leaving = useRef({ offline, editing });
  useLayoutEffect(() => {
    const back = leaving.current.offline && !offline;
    leaving.current = { offline, editing };
    if (!back || !editing || !field.current || refusal) return;
    if (unsent || field.current !== document.activeElement) void keep(field.current.value);
  });
  useEffect(
    () => () => {
      const opened = edit.current;
      opened.left = true;
      const words = opened.draft.trim();
      const send = opened.change;
      if (
        !send ||
        !leaving.current.editing ||
        opened.writing ||
        !words ||
        words === opened.text.trim()
      )
        return;
      if (leaving.current.offline) owe(() => void sendLater(send, words, phone?.warn));
      else void sendLater(send, words, phone?.warn);
    },
    [phone?.warn]
  );
  const drop = async () => {
    if (!forget || taken) return;
    setTaken(true);
    const answer = await forget();
    if (!answer.ok || !onGone) setTaken(false);
    if (!answer.ok) return;
    if (onGone) onGone(answer);
    else if (answer.receipt) setDone({ ...answer.receipt, words: GONE, warning: answer.warning });
  };
  // (refused: it is still as it was changed, and the page says why)
  const undone = async (id: string) => {
    if ((await undo(id)).ok) setDone(null);
  };
  if (done?.words === GONE)
    return (
      <>
        <div className="vsm-line" data-gone="true">
          {!done.warning && <span className="vs-hint">{GONE}</span>}
          <Undo run={() => undone(done.id)} />
        </div>
        {done.warning && (
          <p className="vs-hint" role="status">
            {done.warning}
          </p>
        )}
        {forgetFrom && done.from && done.from.length > 0 && (
          <div className="vsm-still" data-from="true">
            <span className="vs-hint">{FROM}</span>
            {done.from.map((left) => (
              <Line
                key={left.id}
                text={left.text}
                source={left.source}
                forget={() => forgetFrom(left)}
                undo={undo}
                save={save}
              />
            ))}
          </div>
        )}
        {save && !!done.still?.length && (
          <div className="vsm-still">
            <span className="vs-hint">Still kept in other words:</span>
            {done.still.map((left) => (
              <StillAction key={left.id} item={left} save={save} />
            ))}
          </div>
        )}
      </>
    );
  return (
    <div className="vsm-line" title={title} aria-busy={taken || undefined}>
      <div className="vsm-words">
        {editing || (offline && sending) ? (
          <textarea
            ref={field}
            className="vs-input vsm-edit"
            defaultValue={unsent || sending || shown}
            readOnly={!editing || waiting}
            aria-label="What it should say"
            rows={Math.min(6, Math.ceil((unsent || shown).length / 70) + 1)}
            onChange={(e) => {
              edit.current.draft = e.target.value;
              if (refusal) {
                setRefusal(undefined);
                setUnsent('');
              }
            }}
            onBlur={(e) => editing && !unsent && keep(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                const emptied = !(e.target as HTMLTextAreaElement).value.trim();
                (e.target as HTMLTextAreaElement).blur();
                if (emptied) void drop();
                else if (refusal?.look?.length) void keep(unsent);
              }
              if (e.key === 'Escape') {
                (e.target as HTMLTextAreaElement).value = text;
                discard();
              }
            }}
          />
        ) : change ? (
          <button
            type="button"
            className="vsm-text"
            disabled={!!sending}
            onClick={() => {
              edit.current = draft;
              setEditing(true);
            }}
            aria-label={`Correct: ${shown}`}
          >
            {shown}
          </button>
        ) : (
          <span className="vsm-text" data-still="true">
            {shown}
          </span>
        )}
        {refusal && (
          <p className="vs-hint" role="alert">
            {refusal.why} {refusal.look?.[0]?.text}
          </p>
        )}
        {(source || hint || done) && (
          <span className="vsm-from">
            {source}
            {hint && <span className="vsm-hint">{hint}</span>}
            {done && (
              <span className="vsm-done">
                {done.words}
                {done.id && (
                  <button
                    type="button"
                    className="vs-missing"
                    data-link="true"
                    onClick={() => undone(done.id)}
                  >
                    Undo
                  </button>
                )}
              </span>
            )}
          </span>
        )}
        {done?.warning && (
          <p className="vs-hint" role="status">
            {done.warning}
          </p>
        )}
        {!!done?.still?.length && (
          <div className="vsm-still">
            <span className="vs-hint">Still kept in other words:</span>
            <ul>
              {done.still.map((item) => (
                <li key={item.id}>
                  {item.text} · {item.source}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      {unsent && !offline && (
        <div className="vsm-retry">
          {(waiting || !!refusal?.look?.length) && (
            <button type="button" className="vs-act" onClick={() => void keep(unsent)}>
              Try again
            </button>
          )}
          <button type="button" className="vs-quiet-btn" onClick={discard}>
            Discard
          </button>
        </div>
      )}
      {forget && !editing && !sending && (
        <button
          type="button"
          className="vs-missing vsm-forget"
          data-link="true"
          disabled={taken}
          onClick={drop}
        >
          Forget
        </button>
      )}
    </div>
  );
}

// How it finds things right now. A setup with no search by meaning (meaning_off) finds things by words: how it runs
// there, never shown as a fault.
function finds(status: Status, phone: boolean): { words: string; low?: boolean } {
  if (status.meaning) {
    return {
      words: `Finds things by meaning, not only by words (${(status.index.passages ?? 0).toLocaleString()} passages)`,
    };
  }
  if (status.meaning_off)
    return { words: `Finds things by words on ${phone ? 'your' : 'this'} Mac` };
  return {
    words: status.model
      ? 'Finds things by words; by meaning once its index is built'
      : 'Finds things by words only: its meaning model is not running',
    low: true,
  };
}

// How memory runs right now, each part on its own: one fact each, said once.
function HowItRuns({ status }: { status: Status }) {
  const phone = !!useOnPhone();
  const facts: { icon: typeof Brain; words: string; low?: boolean }[] = [
    status.life
      ? { icon: BookOpen, words: 'Reads your Life folder, where it is, and never edits your notes' }
      : { icon: BookOpen, words: 'No Life folder yet: only the conversation it is in', low: true },
    { icon: Search, ...finds(status, phone) },
    {
      icon: MessagesSquare,
      words: `Each new conversation picks up from about the last ${status.carried_days} days of conversation`,
    },
    status.core
      ? {
          icon: Brain,
          words: status.core_due
            ? 'What it keeps in mind is being brought up to date with your changes'
            : `What it keeps in mind was last brought up to date ${day(status.core.slice(0, 10))}`,
        }
      : { icon: Brain, words: 'What it keeps in mind is written after the first conversations' },
  ];
  return (
    <ul className="vsm-facts">
      {facts.map(({ icon: Icon, words, low }) => (
        <li key={words} data-low={low || undefined}>
          <Icon strokeWidth={1.7} aria-hidden="true" />
          {words}
        </li>
      ))}
    </ul>
  );
}

function Look({
  save,
  undo,
  changes,
}: {
  save: Save;
  undo: (id: string) => Promise<Answer>;
  changes: Change[];
}) {
  const phone = !!useOnPhone();
  const [about, setAbout] = useState('');
  const [found, setFound] = useState<Item[] | null>(null);
  const [why, setWhy] = useState(''); // (a look that could not be made says so; never "nothing holds those words")
  const looked = useRef(''); // (the words asked for last)
  const looks = useRef(0);
  const answered = useRef(0);
  const look = useCallback(
    async (words: string) => {
      const turn = ++looks.current;
      looked.current = words.trim();
      if (!words.trim()) {
        answered.current = turn;
        return setFound(null);
      }
      const answer = await ask({ look: words.trim() }, phone);
      if (turn !== looks.current) return; // (another look was asked for meanwhile)
      answered.current = turn;
      setWhy(answer.ok ? answer.warning || '' : answer.why || NO_LOOK);
      setFound(answer.ok ? (answer.found ?? []) : []);
    },
    [phone]
  );
  // Refresh results after an outside change. Keep local Undo in the row.
  const own = useRef(new Set<string>());
  const here: Save = (change) =>
    save(change).then((answer) => {
      if (answer.receipt) own.current.add(answer.receipt.id);
      // (a look still on its way may have read what was there before it)
      if (answer.receipt && answered.current !== looks.current) void look(looked.current);
      return answer;
    });
  const made = useMemo(() => changes.map((c) => (c.undone ? `${c.id} undone` : c.id)), [changes]);
  const had = useRef(made);
  useEffect(() => {
    // (behind the answer to a change made in here, which names it)
    const timer = setTimeout(() => {
      const others = made.some((c) => !had.current.includes(c) && !own.current.has(c));
      had.current = made;
      if (others && looked.current) void look(looked.current);
    });
    return () => clearTimeout(timer);
  }, [made, look]);
  return (
    <>
      <form
        className="vsm-look"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          void look(about);
        }}
      >
        <Search aria-hidden="true" strokeWidth={1.7} />
        <input
          className="vs-input"
          type="search"
          value={about}
          placeholder="Someone, a place, a plan…"
          aria-label="Look for something it remembers"
          onChange={(e) => setAbout(e.target.value)}
        />
      </form>
      {found && (
        <div className="vsm-found" aria-live="polite">
          {why && (
            <p className="vsx-empty" role="alert">
              {why}
            </p>
          )}
          {found.length ? (
            found.map((item) => (
              <Line
                key={item.id}
                text={item.text}
                source={[item.source, item.kind === 'summary' ? '' : day(item.date), item.fixed]
                  .filter(Boolean)
                  .join(', ')}
                title={item.path || undefined}
                change={(next, current = item) =>
                  here({
                    correct: {
                      later: 'look',
                      after: current.change,
                      old: current.whole ?? current.text,
                      new: next,
                      passages: [item.id],
                      shown: named(item),
                    },
                  }).then((answer) => {
                    const saved = answer.receipt
                      ? { text: next, change: answer.receipt.id }
                      : answer.look?.[0];
                    if (saved) {
                      const update = (row: Item) =>
                        row.id === item.id && row.mark === item.mark
                          ? { ...row, whole: undefined, fixed: undefined, ...saved }
                          : row;
                      setFound((rows) => rows?.map(update) ?? null);
                    }
                    return answer;
                  })
                }
                forget={() => here({ forget: { ...offered(item) } })}
                forgetFrom={(left) => here({ forget: { ...offered(left) } })}
                save={here}
                undo={(id) =>
                  undo(id).then((a) => {
                    if (a.ok) own.current.add(`${id} undone`);
                    if (a.ok) void look(looked.current);
                    return a;
                  })
                }
                fresh={answered.current}
              />
            ))
          ) : !why ? (
            <p className="vsx-empty">Nothing it keeps holds those words.</p>
          ) : null}
        </div>
      )}
    </>
  );
}

function Talk({
  talk,
  save,
  onGone,
}: {
  talk: Conversation;
  save: Save;
  onGone: (answer: Answer) => void;
}) {
  const phone = !!useOnPhone();
  const [open, setOpen] = useState(false);
  // An older summary cannot say which messages it was written from: its forget first shows them (the conversation's
  // own messages, as Viventium has them), then one click forgets all of them. Nothing is changed before that click.
  const [look, setLook] = useState<{ items: Item[]; all: string } | null>(null);
  const forget = async (passages?: string[]) => {
    const answer = await save({ forget: { what: talk.id, ...(passages ? { passages } : {}) } });
    if (answer.ok) {
      setLook(null);
      onGone(answer);
    } else if (answer.look) setLook({ items: answer.look, all: answer.all ?? '' });
  };
  // Her own summaries are forgotten in one click; an older one shows its messages first (a look: nothing changes).
  const start = async () => {
    const found = await ask({ older: talk.id }, phone);
    if (found.ok && found.look?.length) return setLook({ items: found.look, all: found.all ?? '' });
    return forget();
  };
  return (
    <div className="vsx-row vsm-talk">
      <button
        type="button"
        className="vsm-talk-top"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <span className="vsx-what">
          <b className="vs-name">{talk.title}</b>
          <span className="vs-sub">
            {talk.source.replace(/^summary of a /, '')}, {day(talk.date)}
          </span>
          {talk.unreadable && <span className="vs-sub">This summary cannot be read.</span>}
        </span>
        <ChevronRight className="vsm-chev" aria-hidden="true" />
      </button>
      <Expand open={open}>
        <div className="vsm-talk-more">
          {talk.unreadable ? (
            <p className="vs-hint" role="status">
              This summary cannot be read: {talk.unreadable}. Other memory is still available.
            </p>
          ) : talk.facts.length ? (
            <ul className="vsm-said">
              {talk.facts.map((fact) => (
                <li key={fact}>{fact}</li>
              ))}
            </ul>
          ) : (
            <p className="vs-hint">Nothing about you was said in it.</p>
          )}
          {look ? (
            <div className="vsm-look-of" aria-live="polite">
              <span className="vs-hint">
                Its summary does not say which messages it was written from. These are that
                conversation’s messages, as Viventium AI has them:
              </span>
              <ul className="vsm-said">
                {look.items.map((item) => (
                  <li key={item.id}>
                    {item.text}
                    <span className="vsm-from">{item.source}</span>
                  </li>
                ))}
              </ul>
              <button
                type="button"
                className="vs-missing"
                data-link="true"
                onClick={() => forget([look.all])}
              >
                Forget all {look.items.length}
              </button>
            </div>
          ) : (
            <button type="button" className="vs-missing" data-link="true" onClick={start}>
              Forget this conversation
            </button>
          )}
        </div>
      </Expand>
    </div>
  );
}

// What was just forgotten, where it was (its row has left the page's state): one line each, with its undo, and what
// still bears on it in other words, until it is undone or the page is opened again.
type Gone = {
  id: string;
  where: 'line' | 'talk';
  still: Item[];
  from: Item[];
  warning?: string;
};
function Forgotten({
  gone,
  save,
  undo,
}: {
  gone: Gone[];
  save: Save;
  undo: (id: string) => Promise<unknown>;
}) {
  return (
    <>
      {gone.map((item) => (
        <div key={item.id} className="vsm-gone" data-change={item.id}>
          <div className={item.where === 'talk' ? 'vsx-row vsm-talk' : 'vsm-line'} data-gone="true">
            {!item.warning && <span className="vs-hint">{GONE}</span>}
            <Undo run={() => undo(item.id)} />
          </div>
          {item.warning && (
            <p className="vs-hint" role="status">
              {item.warning}
            </p>
          )}
          {item.from.length > 0 && (
            <div className="vsm-still" data-from="true">
              <span className="vs-hint">{FROM}</span>
              {item.from.map((left) => (
                <Line
                  key={left.id}
                  text={left.text}
                  source={left.source}
                  forget={() => save({ forget: { ...offered(left) } })}
                  undo={(id) => save({ undo: id })}
                  save={save}
                />
              ))}
            </div>
          )}
          {item.still.length > 0 && (
            <div className="vsm-still">
              <span className="vs-hint">Still kept in other words:</span>
              {item.still.map((left) =>
                left.kind === 'correction' || left.kind === 'reminder' ? (
                  <StillAction key={left.id} item={left} save={save} />
                ) : (
                  <Line
                    key={left.id}
                    text={left.text}
                    source={left.source}
                    title={left.path || undefined}
                    forget={() => save({ forget: { ...offered(left) } })}
                    undo={(id) => save({ undo: id })}
                    save={save}
                  />
                )
              )}
            </div>
          )}
        </div>
      ))}
    </>
  );
}

// A correction Viventium still goes by, in its own words: she is told it in every conversation, so a fact you forgot
// that it holds is still kept there. Its Undo (the same as in the changes) stops that.
function StillAction({ item, save }: { item: Item; save: Save }) {
  const reminder = item.kind === 'reminder';
  const [undone, setUndone] = useState(false);
  if (undone && reminder)
    return (
      <p className="vs-hint" role="status">
        Reminder cancelled.
      </p>
    );
  return (
    <div className="vsm-line" data-gone={undone || undefined}>
      <div className="vsm-words">
        <span className="vsm-text" data-still="true">
          {item.text}
        </span>
        <span className="vsm-from">
          {undone ? 'Undone: Viventium AI no longer goes by it.' : item.source}
        </span>
      </div>
      {!undone && (
        <button
          type="button"
          className="vs-missing vsm-forget"
          data-link="true"
          onClick={async () => {
            const answer = await save(
              reminder
                ? { cancelReminder: { id: item.id, mark: item.mark } }
                : { undo: item.change }
            );
            if (answer.ok) setUndone(true);
          }}
        >
          {reminder ? 'Cancel reminder' : 'Undo'}
        </button>
      )}
    </div>
  );
}

function Changed({ change, undo }: { change: Change; undo: (id: string) => Promise<Answer> }) {
  const words =
    change.kind === 'correct' ? (
      <>
        Corrected
        {change.said && (
          <>
            : <q>{change.said}</q>
          </>
        )}
        {change.words && (
          <span className="vs-hint">
            {' '}
            instead of <q>{change.words}</q>
          </span>
        )}
      </>
    ) : change.undone && change.said ? (
      <q>{change.said}</q>
    ) : (
      'Forgotten'
    );
  return (
    <tr data-undone={change.undone || undefined}>
      <td>
        {when(change.at)}{' '}
        {new Date(change.at * 1000).toLocaleTimeString([], {
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
        })}
      </td>
      <td>
        {words}
        {change.undone && <span className="vs-hint"> · Undone</span>}
        {!change.undone && change.where === 'moved' && (
          <span className="vs-hint">
            {' '}
            · The line it named was edited since; it now goes by its words in that note.
          </span>
        )}
        {!change.undone && change.where === 'edited' && (
          <span className="vs-hint">
            {' '}
            · The line it named was edited since and shows again as it is now: forget or correct it
            once more.
          </span>
        )}
        {!change.undone && change.where === 'gone' && (
          <span className="vs-hint"> · The line it named is no longer in your notes.</span>
        )}
        {!change.undone && change.where === 'stale' && (
          <span className="vs-hint">
            {' '}
            · The conversation record changed. This stale reference does not apply to a different
            message.
          </span>
        )}
      </td>
      <td>{!change.undone && <Undo run={() => undo(change.id)} />}</td>
    </tr>
  );
}

const recentStatus: Record<string, string> = {
  waiting: 'Waiting for a quiet moment on this Mac.',
  restart: 'Restart Viventium AI on this Mac to use recent chats.',
  preparing: 'Preparing notes on this Mac…',
  no_model: 'This setup has no on-device memory model. No chats are being read.',
  changed: 'No notes from after your last memory change yet.',
  busy: 'This Mac is busy. Preparation will resume automatically.',
  invalid: 'This Mac couldn’t verify the notes. Viventium AI will try again automatically.',
  cut: 'The local model stopped early. Viventium AI will try again automatically.',
  cancelled: 'Preparation was cancelled. Viventium AI will try again automatically.',
  timeout: 'Preparing notes took too long. Viventium AI will try again automatically.',
  unavailable: 'This Mac couldn’t prepare notes. Viventium AI will try again automatically.',
  stale: 'The last check is out of date. Those notes are on hold.',
  partial: 'No usable notes yet. Some messages were outside the reading limit or unavailable.',
  empty: 'No new notes to use from the last 30 days.',
  no_life: 'Waiting for your Life folder.',
  held: 'Notes are on hold until your memory changes can be read.',
};
const checkedAt = (at: number) =>
  new Date(at * 1000).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });

function RecentChats({ recent, save }: { recent: Recent; save: Save }) {
  const [saving, setSaving] = useState(false);
  const notes = recent.notes ?? [];
  const partial = Object.values(recent.sources ?? {}).some((s) => s.limited || s.skipped > 0);
  if (!recent.on && recent.state) return null;
  const change = async () => {
    setSaving(true);
    try {
      await save({ chat_history: !recent.on });
    } finally {
      setSaving(false);
    }
  };
  return (
    <Pane
      title="Recent chats"
      aside={
        <button
          type="button"
          className="vs-act"
          data-quiet={recent.on}
          disabled={saving}
          onClick={change}
        >
          {recent.on ? 'Turn off and clear notes' : 'Allow recent chats'}
        </button>
      }
    >
      <div className="vsm-recent">
        <p>
          This Mac summarizes your own messages from the past 30 days in Claude Code and Codex. Your
          chosen AI and Workers can read the notes, including when they run online.
        </p>
        {recent.on && (
          <>
            <p role="status">
              {notes.length
                ? `${notes.length} ${notes.length === 1 ? 'note' : 'notes'} ready`
                : recentStatus[recent.reason ?? recent.state ?? 'waiting']}
              {!!notes.length && partial && <span className="vs-hint"> · Partial coverage</span>}
              {!!recent.checked && (
                <span className="vs-hint"> · Checked {checkedAt(recent.checked)}</span>
              )}
            </p>
            {!!recent.after && (
              <p className="vs-hint">
                To honor your memory changes, only messages after {checkedAt(recent.after)} can be
                used.
              </p>
            )}
            {recent.sources && Object.keys(recent.sources).length > 0 && (
              <details>
                <summary>{notes.length ? 'Review notes and sources' : 'Check sources'}</summary>
                {Object.entries(recent.sources).map(([app, s]) => (
                  <div className="vs-hint" key={app}>
                    {app} ·{' '}
                    {!s.available
                      ? 'No local folder'
                      : `${s.messages} ${s.messages === 1 ? 'message' : 'messages'} selected`}
                    {!!s.latest && ` · Latest ${checkedAt(s.latest)}`}
                    {!!s.skipped && ' · Some chats unavailable'}
                    {s.limited && ' · Recent selection only'}
                  </div>
                ))}
                {!!recent.prepared && (
                  <div className="vs-hint">Last prepared {checkedAt(recent.prepared)}</div>
                )}
                {notes.map((n, i) => (
                  <div key={i} className="vsm-recent-note">
                    {n.note}
                    <div className="vs-hint">
                      {n.label && n.label + ' · '}
                      {n.app} · {n.when ?? checkedAt(n.at)}
                    </div>
                  </div>
                ))}
              </details>
            )}
          </>
        )}
        <p className="vs-hint">
          {recent.on
            ? 'Turning this off stops updates and clears these notes. Original chats, past replies and work already sent stay as they are.'
            : 'Optional. You can turn this off and clear the notes at any time.'}
        </p>
      </div>
    </Pane>
  );
}

export default function MemoryPage() {
  const phone = !!useOnPhone();
  const {
    state: kept,
    old,
    save: keep,
    notice,
    saved,
  } = useKept<Memory>(PAGE, ({ recent }) =>
    recent?.on && (recent.state === 'waiting' || recent.state === 'preparing')
      ? recent.state
      : undefined
  );
  const state = kept as Memory | null;
  // (undone already, in the changes below or by a word to her: that is what an Undo asks for)
  const undoes = new Set<unknown>(state?.changes.filter((c) => c.undone).map((c) => c.id));
  const [forgotten, setForgotten] = useState<Answer['receipt']>();
  const save: Save = async (change, now) => {
    if (undoes.has(change.undo)) return { ok: true };
    const answer = await (keep as unknown as Save)(change, now);
    if (change.forget && answer.ok) setForgotten(answer.warning ? undefined : answer.receipt);
    return answer;
  };
  const undo = (id: string) => save({ undo: id });
  const [gone, setGone] = useState<Gone[]>([]);
  const forgot = (where: Gone['where']) => (answer: Answer) =>
    setGone((had) => [
      {
        id: answer.receipt?.id ?? '',
        where,
        still: answer.receipt?.still ?? [],
        from: answer.receipt?.from ?? [],
        warning: answer.warning,
      },
      ...had,
    ]);
  // What still holds it in other words comes after the forget, by itself, one look behind the other: finding it asks her
  // helper, one ask at a time, to read every place. Its rows push the lines down: a Forget pressed in that moment was meant
  // for the line that stood there.
  const looks = useRef(Promise.resolve());
  const pushed = useRef(-Infinity);
  const others = (id: string, what: string, passages: string[]) => {
    looks.current = looks.current.then(async () => {
      const { ok, still = [], warning } = await ask({ still: { what, passages } }, phone);
      if (still.length || warning || !ok) pushed.current = performance.now();
      setGone((had) =>
        had.map((g) =>
          g.id === id ? { ...g, still, warning: g.warning ?? (ok ? warning : NO_LOOK) } : g
        )
      );
    });
  };
  const unforget = (id: string) =>
    undo(id).then((answer) => answer.ok && setGone((had) => had.filter((g) => g.id !== id)));
  const sections = (state?.standing ?? []).reduce<Record<string, Standing[]>>((all, line) => {
    (all[line.section || 'Kept in mind'] ??= []).push(line);
    return all;
  }, {});
  return (
    <Sheet
      title="Memory"
      lede="What Viventium AI remembers about you, where it comes from, and how to put it right. Or just say it: “that’s wrong, my friend Sam lives in Elmsworth now”."
      notice={notice}
      saved={saved}
    >
      {state && (
        <div className="vsm-all" data-old={old || undefined}>
          {forgotten && !undoes.has(forgotten.id) && (
            <p className="vs-hint" role="status">
              Forgotten. Anything found that still holds it is listed below. Your own notes and
              backups stay as they are. A Worker you send can still read your notes.
            </p>
          )}
          {state.recent && <RecentChats recent={state.recent} save={save} />}
          <Pane
            title="Kept in mind"
            aside={
              <span className="vs-hint">In every conversation. Click a line to correct it.</span>
            }
          >
            <Forgotten gone={gone.filter((g) => g.where === 'line')} save={save} undo={unforget} />
            {state.standing.length ? (
              Object.entries(sections).map(([section, lines]) => (
                <div key={section} className="vsm-group">
                  <div className="vs-grp-head">
                    <span className="vs-grp-name">{section}</span>
                    <span className="vs-grp-line" />
                  </div>
                  {lines.map((line) => (
                    <Line
                      key={line.id}
                      text={line.now ?? line.text}
                      hint={
                        line.corrected ? `Corrected by you, ${when(line.corrected)}` : undefined
                      }
                      change={(next, current) =>
                        save({
                          correct: {
                            later: 'standing',
                            after: current?.change ?? line.change ?? '',
                            old: current?.text ?? line.now ?? line.text,
                            new: next,
                            passages: [line.id],
                            shown: named(line),
                          },
                        })
                      }
                      forget={async () =>
                        performance.now() - pushed.current < 700
                          ? { ok: false }
                          : save({
                              forget: {
                                what: line.text,
                                passages: [line.id],
                                shown: named(line),
                                still: false,
                              },
                            })
                      }
                      undo={undo}
                      state={state}
                      onGone={(answer) => {
                        forgot('line')(answer);
                        others(answer.receipt?.id ?? '', line.text, [line.id]);
                      }}
                    />
                  ))}
                </div>
              ))
            ) : gone.some((g) => g.where === 'line') ? null : state.unreadable ? (
              <p className="vsx-empty" role="alert">
                Nothing it remembers can be shown right now: {state.unreadable}. It shows nothing
                rather than something you asked it to forget.
              </p>
            ) : (
              <p className="vsx-empty">
                {state.life
                  ? 'Long-term notes from your Life folder and conversations will appear here.'
                  : 'There is no Life folder yet, so it remembers only the conversation it is in.'}
              </p>
            )}
            <HowItRuns status={state.status} />
          </Pane>
          {state.life && (
            <Pane
              title="Look for anything"
              aside={
                <span className="vs-hint">
                  Search your Life folder and Viventium AI conversations.
                </span>
              }
            >
              <Look save={save} undo={undo} changes={state.changes} />
            </Pane>
          )}
          {(state.conversations.length > 0 || gone.some((g) => g.where === 'talk')) && (
            <Pane
              title="Conversations"
              aside={<span className="vs-hint">The latest it remembers.</span>}
            >
              <div className="vsx-rows">
                <Forgotten
                  gone={gone.filter((g) => g.where === 'talk')}
                  save={save}
                  undo={unforget}
                />
                {state.conversations.map((talk) => (
                  <Talk key={talk.id} talk={talk} save={save} onGone={forgot('talk')} />
                ))}
              </div>
            </Pane>
          )}
          {state.changes.length > 0 && (
            <Pane title="Changes" aside={<Clock className="vsm-aside-icon" aria-hidden="true" />}>
              <table className="vsx-hist vsm-changes">
                <tbody>
                  {state.changes.map((change) => (
                    <Changed key={change.id} change={change} undo={undo} />
                  ))}
                </tbody>
              </table>
            </Pane>
          )}
        </div>
      )}
    </Sheet>
  );
}
