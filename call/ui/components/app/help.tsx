'use client';

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useTheme } from 'next-themes';
import { usePathname } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { helloOver } from '@/lib/first-hello';
import { useConversationDraft } from './conversation-draft';
import { faceSize, followFaceSize, readFaceSize, saveFaceSize } from './conversation-state';
import { WorkerApproval } from './worker-approval';

type Change = { setting: 'theme' | 'face'; value: string };
type Card = {
  id: string;
  revision: string;
  phase:
    | 'preview'
    | 'sending'
    | 'waiting'
    | 'sent'
    | 'fixed'
    | 'ready'
    | 'trying'
    | 'filed'
    | 'updated';
  report?: Record<string, string>;
  number?: number;
  idea?: boolean;
  old?: boolean;
  before?: string;
  away?: number;
  trial?: string;
  pendingTrial?: boolean;
  stopped?: string;
  example?: string;
  change?: Change;
  undo?: Change & { before: string };
};
type Result = { cards: Card[]; archive?: Card[]; available: boolean; error?: string };
type Input = Record<string, string | boolean | Record<string, string>>;
const unavailable = 'I couldn’t check your report. Please try again.';

function readSetting(change?: Change) {
  if (!change) return '';
  return change.setting === 'face' ? readFaceSize() : localStorage.getItem('theme') || 'system';
}

async function call(data?: Input): Promise<Result> {
  const r = await fetch(
    '/api/help',
    data
      ? {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(data),
        }
      : { cache: 'no-store' }
  );
  const result = await r.json();
  if (!r.ok || result.error) throw new Error(result.error || unavailable);
  return result;
}

/** A preview with the same words is the same card, and its Details stay open. */
const sameCard = ({ id, revision, phase, report, away }: Card) =>
  phase === 'preview' ? `${id} ${away} ${report?.Problem ?? report?.Idea}` : revision;

function Report({
  card,
  available,
  act,
  hold,
}: {
  card: Card;
  available: boolean;
  act: (data: Input) => Promise<void>;
  hold: (held: boolean) => void;
}) {
  const { outbox, unsent } = useConversationDraft();
  const { id, revision, phase, report, number, idea, trial, change, undo } = card;
  const doIt = (action: string, field = '') => act({ action, id, revision, field });
  const leaveOut = async (own: HTMLButtonElement, field: string) => {
    const all = [...own.closest('dl')!.querySelectorAll('button')];
    const at = all.indexOf(own);
    const next = all[at + 1] ?? all[at - 1] ?? own.closest('details')?.querySelector('summary');
    await doIt('omit', field);
    // (the pressed button goes with its line)
    if ([own, document.body].includes(document.activeElement as HTMLElement)) next?.focus();
  };
  const back = undo ? (
    <Button
      type="button"
      variant="secondary"
      className="min-h-11"
      onClick={(e) => {
        if (e.isTrusted) void doIt('back').catch(() => {});
      }}
    >
      Go back
    </Button>
  ) : null;
  if (phase === 'filed')
    return (
      <div className="flex flex-wrap items-center gap-2">
        <p>
          {undo
            ? `Kept. ${undo.setting === 'face' ? 'Soulface' : 'Appearance'}: ${undo.value}. `
            : card.stopped
              ? 'I couldn’t verify this copy. '
              : card.old
                ? 'Saved from an earlier version. '
                : 'Copy. '}
          {card.stopped || trial}
        </p>
        {back}
        {!undo && trial && !card.old && (
          <Button
            type="button"
            variant="secondary"
            className="min-h-11"
            onClick={() => void doIt('again').catch(() => {})}
          >
            Try again
          </Button>
        )}
        {(trial || card.stopped) && (
          <Button
            type="button"
            variant="ghost"
            className="min-h-11"
            onClick={(e) => {
              if (e.isTrusted) void doIt('delete').catch(() => {});
            }}
          >
            Delete copy
          </Button>
        )}
      </div>
    );
  if (phase === 'ready' || phase === 'trying' || phase === 'updated') {
    const trying = phase === 'trying';
    const updated = phase === 'updated';
    if (trying && !change && !card.example)
      return (
        <div role="status">
          <p>Tell me what to try in the copy. Your own Viventium AI stays as it is.</p>
          <Button
            type="button"
            variant="secondary"
            className="mt-2 min-h-11"
            onClick={() => void doIt('leave').catch(() => {})}
          >
            Leave the copy
          </Button>
        </div>
      );
    return (
      <WorkerApproval
        message={
          updated
            ? (trial || '') + ' You’ve updated Viventium AI. Keep the earlier copy?'
            : !trying
              ? 'The copy is ready to try. ' + trial
              : change
                ? 'You’re trying the copy. Keep it for good?'
                : 'In the copy. ' + card.example
        }
        structured={false}
        onHold={hold}
        decision={{
          note: updated
            ? 'No deletes only the copy. Your settings stay as they are.'
            : !trying
              ? 'Nothing changes in your own copy.'
              : change
                ? 'You can go back any time.'
                : 'Tell me what to change, or review the fix. Code changes arrive in a signed update.',
          label: updated
            ? 'Keep the copy'
            : !trying
              ? 'Try it'
              : change
                ? 'Keep it'
                : 'Review the fix',
          decide: (yes) => {
            if (updated) return doIt(yes ? 'dismiss' : 'delete');
            if (!yes) return doIt(trying ? 'leave' : 'dismiss');
            if (!trying) return doIt('try');
            return doIt(change ? 'kept' : 'share');
          },
        }}
      />
    );
  }
  if (report && phase === 'preview') {
    const summary = report.Problem || report.Idea;
    const repair = 'Please try to fix this here in Viventium AI. ' + summary;
    return (
      <>
        {trial && !card.pendingTrial && (
          <p className="mb-2">
            {undo ? 'Kept. Share the change with the creator?' : 'Share the fix with the creator?'}
          </p>
        )}
        <WorkerApproval
          message={summary}
          structured={false}
          onHold={hold}
          decision={{
            label: 'Send',
            disabled: !available,
            note: available
              ? 'Only the creator sees it. Your conversation, files and name stay out.'
              : 'Sending isn’t available yet. This stays on your Mac.',
            decide: (yes) =>
              yes ? act({ action: 'send', id, revision, shown: report }) : doIt('no'),
            details: (
              <dl className="mt-2 grid grid-cols-[auto_1fr] items-baseline gap-x-4 gap-y-1 text-sm">
                {Object.entries(report).map(([field, value]) =>
                  field === 'Problem' || field === 'Idea' ? null : (
                    <div className="contents" key={field}>
                      <dt className="max-w-36">{field}</dt>
                      <dd className="text-foreground min-w-0 [overflow-wrap:anywhere] whitespace-pre-wrap">
                        {value}
                        {!['Receipt', 'Report', 'Earlier receipt'].includes(field) && (
                          <button
                            type="button"
                            aria-label={'Leave out ' + field}
                            className="text-muted-foreground ml-2 cursor-pointer underline-offset-4 hover:underline"
                            onClick={(e) => void leaveOut(e.currentTarget, field).catch(() => {})}
                          >
                            Leave out
                          </button>
                        )}
                      </dd>
                    </div>
                  )
                )}
              </dl>
            ),
          }}
        />
        {!trial && (
          <Button
            type="button"
            variant="secondary"
            className="mt-3 min-h-11"
            disabled={unsent.some((line) => line.text === repair)}
            onClick={(e) => {
              if (!e.isTrusted) return;
              helloOver();
              void outbox.add(repair, []);
            }}
          >
            Try to fix it here
          </Button>
        )}
        {back}
      </>
    );
  }
  const pending = phase === 'waiting' || phase === 'sending';
  return (
    <div role="status">
      {pending && <p className="[overflow-wrap:anywhere]">{report?.Problem || report?.Idea}</p>}
      <p>
        {pending
          ? 'I’m waiting for a number. I’ll try again when I can reach the creator.'
          : phase === 'fixed'
            ? 'Number ' +
              number +
              (idea ? ' is in the update you installed.' : ' is fixed in the update you installed.')
            : 'It’s number ' +
              number +
              (idea
                ? '. I’ll tell you here if it’s built.'
                : '. I’ll tell you here when it’s fixed.')}
      </p>
      {phase !== 'sending' && back}
      <Button
        type="button"
        variant="secondary"
        className="mt-2 min-h-11"
        onClick={() => void doIt(pending ? 'no' : 'dismiss').catch(() => {})}
      >
        {pending ? 'Cancel' : 'Done'}
      </Button>
    </div>
  );
}

export function useHelp(
  paired: boolean,
  last: string | undefined,
  status: {
    joined: boolean;
    mode: string;
    talking: boolean;
  }
) {
  const { setTheme, systemTheme } = useTheme();
  const [result, setResult] = useState<Result>({ cards: [], available: false });
  // Enable Send after an hour without trying to deliver anything.
  const retryAt = Math.max(...result.cards.map((c) => (c.away ?? 0) * 1000 + 3600000));
  const sendAvailable = result.available && Date.now() >= retryAt;
  useEffect(() => {
    if (!result.available || sendAvailable) return;
    const timer = window.setTimeout(() => setResult((now) => ({ ...now })), retryAt - Date.now());
    return () => clearTimeout(timer);
  }, [result, sendAvailable, retryAt]);
  const here = usePathname() === '/';
  const field = useRef<HTMLTextAreaElement>(null);
  const [writing, setWriting] = useState(false);
  const [draft, setDraft] = useState('');
  const { setHelpDraft } = useConversationDraft();
  const hasDraft = !!draft;
  useLayoutEffect(() => {
    setHelpDraft(hasDraft);
    return () => setHelpDraft(false);
  }, [hasDraft, setHelpDraft]);
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const serial = useRef(0);
  const busy = useRef<Promise<unknown>>(undefined); // (the press on its way: its card, where it failed)
  const presses = useRef(new Set<string>()); // (it, and those that wait behind it)
  const leftOut = useRef<Record<string, string[]>>({}); // (the lines they pressed Leave out on, by card)
  const trying = useRef(false);
  const unsure = useRef(''); // (the card whose setting was saved here while the Mac did not confirm Keep it)
  const active = result.cards.find((c) => c.phase === 'trying');
  const trial = active?.change;
  const theme = trial?.setting === 'theme' ? trial.value : undefined;
  const appearance = theme === 'system' ? systemTheme || 'light' : theme;
  useEffect(() => {
    if (!trial || !appearance) return;
    // Show a temporary appearance. Do not save the setting as part of a trial.
    const html = document.documentElement;
    const was = html.classList.contains('dark') ? 'dark' : 'light';
    html.classList.replace(was, appearance);
    return () => {
      // (what is chosen now, which may be newer than the trial)
      const now = readSetting(trial);
      const dark =
        now === 'system' ? matchMedia('(prefers-color-scheme: dark)').matches : now === 'dark';
      html.classList.replace(appearance, dark ? 'dark' : 'light');
    };
  }, [trial, appearance]);
  const refresh = useCallback(async () => {
    if (paired || busy.current || trying.current) return;
    const turn = ++serial.current;
    try {
      const data = await call();
      if (turn === serial.current) setResult(data);
    } catch {
      // A missed look at a background job must not interrupt the conversation.
    }
  }, [paired]);
  const save = useCallback(
    (change: Change, value: string) => {
      if (change.setting === 'face') saveFaceSize(faceSize(value));
      else setTheme(value);
    },
    [setTheme]
  );
  const act = useCallback(
    async (data: Input) => {
      // A line left out never goes, even where leaving it out failed: Send names what they agreed to, and the Mac
      // sends nothing else (core/help.py page).
      const out = (leftOut.current[String(data.id)] ??= []);
      if (data.action === 'omit') out.push(String(data.field));
      if (data.action === 'send')
        data.shown = Object.fromEntries(
          Object.entries(data.shown).filter(([field]) => !out.includes(field))
        );
      const press = JSON.stringify(data);
      if (paired || presses.current.has(press)) throw new Error(); // (the same button twice counts once)
      presses.current.add(press);
      setNotice('');
      // Another press is on its way. This one waits its turn, and goes no further where that one failed on the same card.
      while (busy.current)
        if ((await busy.current) === (data.id ?? '')) {
          presses.current.delete(press);
          throw new Error();
        }
      let done: (failed?: unknown) => void = () => {};
      let failed: unknown;
      busy.current = new Promise((over) => (done = over));
      serial.current++;
      const left = result.cards.find((c) => c.id === data.id);
      try {
        if (data.action === 'try') data.before = readSetting(left?.change);
        if (data.action === 'kept' || data.action === 'back') {
          const latest = await call();
          const row = latest.cards.find((c) => c.id === data.id && c.revision === data.revision);
          const keep = data.action === 'kept';
          const change = keep ? row?.change : row?.undo;
          const before = keep ? row?.before : change?.value;
          const after = keep ? change?.value : row?.undo?.before;
          const current = readSetting(change);
          if (!change || !before || !after || (current !== before && current !== after)) {
            setResult(latest);
            throw new Error('This setting changed. I left it alone.');
          }
          if (current === before) save(change, after);
          if (keep) unsure.current = String(data.id);
          if (readSetting(change) !== after) throw new Error('I couldn’t save that setting.');
          data[keep ? 'kept' : 'restored'] = after;
        }
        const saved = await call(data).catch(async (error) => {
          if (!data.kept && !data.restored) throw error;
          const latest = await call().catch(() => undefined);
          if (latest) {
            const undo = latest.cards.find((c) => c.id === data.id)?.undo;
            if (data.kept ? undo?.value === data.kept : !undo) return latest;
            setResult(latest);
          }
          throw new Error('I couldn’t confirm your choice. Please try again.');
        });
        if (data.action === 'leave' && unsure.current === data.id && left?.change && left.before)
          if (readSetting(left.change) === left.change.value) save(left.change, left.before);
        unsure.current = '';
        setResult(saved);
        if (data.action === 'back') setNotice('You’re back to the old setting.');
        if (data.action === 'no') {
          setNotice(
            left?.phase !== 'preview'
              ? 'I’ve stopped trying.'
              : left.trial
                ? 'I kept the copy.'
                : 'I removed the report from this Mac.'
          );
        }
      } catch (error) {
        failed = data.id;
        setNotice(
          error instanceof Error && error.message.length < 150 ? error.message : unavailable
        );
        throw error;
      } finally {
        busy.current = undefined;
        presses.current.delete(press);
        done(failed);
      }
    },
    [paired, save, result.cards]
  );
  useEffect(() => {
    if (!active || trial?.setting !== 'face') return;
    return followFaceSize(() => {
      if (busy.current) return; // Keep it also saves the size.
      setResult({ ...result, cards: result.cards.filter((c) => c !== active) });
      void act({ action: 'leave', id: active.id, revision: active.revision }).catch(refresh);
    });
  }, [active, trial, result, act, refresh]);
  useEffect(() => {
    if (paired) return;
    const open = () => {
      if (!here || !sessionStorage.getItem('viv.help')) return;
      sessionStorage.removeItem('viv.help');
      setWriting(true);
      field.current?.focus();
      setNotice('');
      void refresh();
    };
    open();
    window.addEventListener('viv:help', open);
    window.addEventListener('focus', refresh);
    return () => {
      window.removeEventListener('viv:help', open);
      window.removeEventListener('focus', refresh);
    };
  }, [paired, refresh, here]);
  useEffect(() => {
    const timer = window.setTimeout(refresh, 350);
    return () => clearTimeout(timer);
  }, [last, refresh]);
  const pending = result.cards.filter((c) => c.phase === 'waiting' || c.phase === 'sending').length;
  useEffect(() => {
    if (!pending) return;
    let timer = 0;
    let wait = 31000;
    const resume = async () => {
      if (document.hidden) return;
      clearTimeout(timer);
      timer = window.setTimeout(resume, wait);
      if (busy.current || trying.current) return;
      wait = Math.min(wait * 2, 3600000);
      trying.current = true; // A press during a try still counts, and its answer stands.
      const turn = ++serial.current;
      try {
        const data = await call({ action: 'resume' });
        if (turn === serial.current) setResult(data);
      } catch {
        // The next try is already set.
      } finally {
        trying.current = false;
      }
    };
    void resume();
    window.addEventListener('online', resume);
    document.addEventListener('visibilitychange', resume);
    return () => {
      clearTimeout(timer);
      window.removeEventListener('online', resume);
      document.removeEventListener('visibilitychange', resume);
    };
  }, [pending]);
  function localCard(hold: (held: boolean) => void) {
    return (
      <div className="space-y-4" data-help="">
        {result.cards
          .filter((c) => writing || c.phase !== 'filed')
          .map((card) => (
            <Report
              key={sameCard(card)}
              card={card}
              available={sendAvailable}
              act={act}
              hold={hold}
            />
          ))}
        {writing && (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setSaving(true);
              try {
                await act({ action: 'preview', summary: draft, ...status });
                setWriting(false);
                setDraft('');
              } catch {
                /* keep their words */
              } finally {
                setSaving(false);
              }
            }}
          >
            <label className="block">
              What went wrong, or what would you like to change?
              <textarea
                ref={field}
                autoFocus
                rows={2}
                required
                readOnly={saving}
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                placeholder="One sentence, without personal details"
                className="bg-foreground/5 focus:bg-foreground/10 mt-3 block w-full resize-none rounded-2xl px-4 py-3 outline-hidden placeholder:text-(--chat-soft)"
              />
            </label>
            <div className="mt-3 flex gap-2">
              <Button type="submit" className="min-h-11" disabled={saving || !draft.trim()}>
                Review
              </Button>
              <Button
                type="button"
                className="min-h-11"
                variant="secondary"
                disabled={saving}
                onClick={() => {
                  setWriting(false);
                  setDraft('');
                  setNotice('');
                }}
              >
                Cancel
              </Button>
            </div>
          </form>
        )}
        {writing &&
          result.archive?.map((card) => (
            <Report
              key={sameCard(card)}
              card={card}
              available={sendAvailable}
              act={act}
              hold={hold}
            />
          ))}
        {notice && (
          <p role="status">
            {notice}{' '}
            <button
              type="button"
              className="ml-2 cursor-pointer underline"
              onClick={() => setNotice('')}
            >
              OK
            </button>
          </p>
        )}
      </div>
    );
  }
  return {
    card:
      paired || (!writing && !result.cards.some((c) => c.phase !== 'filed') && !notice)
        ? undefined
        : localCard,
    face: trial?.setting === 'face' ? faceSize(trial.value) : undefined,
    theme: appearance,
  };
}
