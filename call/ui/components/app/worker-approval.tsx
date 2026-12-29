'use client';

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { useLate } from '@/hooks/use-late';

export type ApprovalReply = (text: string, code: string) => Promise<unknown>;

/** What she answers where a press may not have come through (brain/queen.py approval_reply). */
const UNSURE = 'I could not tell whether your answer arrived.';
/** How long a request's buttons must have stood in their place before a press counts, in ms. */
const STILL = 500;
/** A pointer that has rested this long on a request lets the page follow again, in ms. */
const RESTED = 5000;
/** Further below the line before it than this it is held at the edge of the talk (the lines stand 18 px apart). */
const APART = 24;
/** That far below the talk's upper end, clear of its fade (conversation.css), in px. */
export const EDGE = 32;
/** So much of the talk is left free below it, in px: a small talk would be nothing but the request, and there it goes by. */
const FREE = 100;
/** Over so many px a line comes out from below it (conversation.css). */
const FADES = 24;
/** So long the answer to a request is seen there, in ms. */
const SEEN = 2000;

/** A sign that shows nothing, only looks like a space or turns the text around. */
const HIDDEN = /[^\P{C}\n]|[^\P{Z} ]|[\p{DI}\u2800]/gu;
/** Those of them that everyday writing is made of, where they do their work: a tab, a wide or narrow space, a line's end,
 * what shapes or joins an emoji, and the joiner after a letter of a script without capitals (Persian, Hindi). */
const EVERYDAY =
  /\t|[^\P{Zs} ]|\r(?=\n)|[\d#*]\ufe0f\u20e3|\p{Extended_Pictographic}[\ufe0e\ufe0f\p{Emoji_Modifier}]?(?:\u200d(?=\p{Extended_Pictographic}))?|[^\P{Lo}\p{DI}][^\P{M}\p{DI}]*\p{Join_Control}/u;
const IN_TEXT = new RegExp(`(${EVERYDAY.source})|${HIDDEN.source}`, 'gu');
const code = (sign: string) => `\\u{${sign.codePointAt(0)!.toString(16)}}`;
/** The letters of other alphabets that are taken for Latin ones, and two of Latin's own that are. */
const LOOKS_LATIN =
  /[\p{Script=Cyrillic}\p{Script=Armenian}\p{Script=Cherokee}\p{Script=Coptic}\p{Script=Lisu}\u0391\u0392\u0395-\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7\u03b1\u03b3\u03b9\u03ba\u03bd\u03bf\u03c1\u03c4\u03c5\u03c9\u03f2\u03f3\u03f9\u0251\u0261]/gu;
/** Inside a Latin word such a letter is written out, in a site every letter that is not plain ("github" with one of
 * them is another site). Whole words of another alphabet stay as they are: a command and a name stand there once more
 * in codes (approval_reading). */
const toldApart = (text: string) =>
  text
    .replace(/:\/\/[^\s/]+/gu, (site) => site.replace(/[^\x00-\x7f]/gu, code))
    .replace(/[\p{L}\p{M}\p{N}]+/gu, (word) =>
      /\p{Script=Latin}/u.test(word.replace(LOOKS_LATIN, ''))
        ? word.replace(LOOKS_LATIN, code)
        : word
    );

/** A request's text as it is, so what stands here is what the Worker asked for: every hidden sign is written out, in
 * what has a name (a file's text) all but the everyday ones. A command has none: there each of them is written out. */
const written = (name: string, text: string) =>
  name
    ? toldApart(text).replace(IN_TEXT, (sign, everyday) => everyday ?? code(sign))
    : toldApart(text).replace(HIDDEN, code);

/** A request as it came, once: the card draws itself four times a second, and a file can be long. */
function read(message: string, structured: boolean) {
  let text = message;
  let details: [name: string, text: string][] = [];
  let approval:
    | { code: string; expires_at: number; choices: string[]; job_scope?: string }
    | undefined;
  if (structured) {
    text = 'The full request could not be shown.';
    try {
      const payload = JSON.parse(message);
      if (typeof payload?.text === 'string' && typeof payload?.request === 'string') {
        text = payload.text;
        // (what the agent made of it for a person to read; without that, the request itself)
        details = Array.isArray(payload.details)
          ? payload.details
          : payload.request
            ? [['', payload.request]]
            : [];
        const a = payload.approval;
        if (
          /^[a-f0-9]{10}$/.test(a?.code) &&
          typeof a?.expires_at === 'number' &&
          Number.isFinite(a.expires_at) &&
          Array.isArray(a?.choices) &&
          a.choices.every((c: unknown) => typeof c === 'string') &&
          (a.job_scope === undefined ||
            (typeof a.job_scope === 'string' && a.job_scope.length < 40))
        )
          approval = a;
      }
    } catch {
      // Malformed requests offer no action.
    }
  }
  return {
    text,
    details: details.map(([name, value]) => [
      name && written(name, name),
      value && written(name, value),
    ]),
    approval,
  };
}

/** Presentation only. The agent checks the exact reply, page, request, preview and expiry. */
export function WorkerApproval({
  message,
  structured,
  result,
  said,
  onReply,
  onHold,
  decision,
}: {
  message: string;
  structured: boolean;
  result?: string;
  said?: string; // (the number of that word: the same one can come twice)
  onReply?: ApprovalReply;
  /** A local card has its own decision. It never sends an approval code to a Worker. */
  decision?: {
    label: string;
    note: string;
    details?: React.ReactNode;
    disabled?: boolean;
    decide: (yes: boolean) => Promise<void>;
  };
  /** The pointer moves on this open request or its Details stand open (true), or neither: the page stands still meanwhile. */
  onHold?: (held: boolean) => void;
}) {
  const { text, details, approval } = useMemo(
    () => read(message, structured),
    [message, structured]
  );
  const [now, setNow] = useState(Date.now());
  const [sending, setSending] = useState(false);
  const slow = useLate(sending, 1000); // (its answer is there at once as a rule: no line for that moment)
  const locked = useRef(false);
  // A new request, answer or line moves the page, and a press meant for another line would land on 'Allow' of a
  // request nobody read. So the page stands still while the pointer moves on an open request (onHold), and a press counts
  // only once the buttons have stood still: they are dim until then. Keys always count: their focus moves along.
  const row = useRef<HTMLDivElement>(null);
  const place = useRef({ top: NaN, since: 0 });
  const over = useRef(false);
  const told = useRef(false); // (what onHold was last told)
  const moved = useRef(0);
  const more = useRef<HTMLDetailsElement>(null);
  const [ready, setReady] = useState(true);
  const look = () => {
    const top = row.current?.getBoundingClientRect().top ?? NaN;
    if (!(Math.abs(top - place.current.top) < 2)) place.current = { top, since: Date.now() };
    const still = Date.now() - place.current.since >= STILL;
    if (over.current && Date.now() - moved.current > RESTED) hold(false);
    setReady(still || !over.current);
    return still;
  };
  const hold = (on: boolean) => {
    if (on) moved.current = Date.now();
    const was = over.current;
    over.current = on;
    // (open Details are read: they hold the page until they are closed or answered; a pointer that comes back asks anew)
    if (on ? was : !told.current || more.current?.open) return;
    told.current = on;
    onHold?.(on);
  };
  const [error, setError] = useState('');
  const expires = approval?.expires_at;
  useEffect(() => {
    if (!expires) return;
    const tick = () => setNow(Date.now());
    tick();
    const timer = setInterval(tick, 250);
    return () => clearInterval(timer);
  }, [expires]);
  const expired = !!approval && now >= approval.expires_at * 1000;
  // Nobody knows whether it arrived: the request may still wait, so it can be answered again.
  const unsure = result === UNSURE;
  const closed = !!result && !unsure;
  useEffect(() => {
    if (!unsure) return;
    locked.current = false;
    setSending(false);
  }, [unsure, said]);
  const open = (!!decision || (!!approval && !!onReply)) && !expired && !closed;
  useEffect(() => {
    if (!open) return;
    look();
    const timer = setInterval(look, 50);
    return () => {
      clearInterval(timer);
      if (told.current) onHold?.(false);
      over.current = told.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- (they read refs and set state alone)
  }, [open]);
  // Newer lines push an open request up to the talk's upper edge and no further (conversation.css); they fade out below it, as
  // they do at the edge itself, so nothing is seen under it. Answered there it stays for a moment: what the press did is seen,
  // and nothing takes its place under the hand.
  const card = useRef<HTMLDivElement>(null);
  const [answered, setAnswered] = useState(false);
  const stays = open || answered;
  useLayoutEffect(() => {
    const item = card.current?.closest<HTMLElement>('[data-slot="message-scroller-item"]');
    const view = item?.closest('[data-slot="message-scroller-viewport"]');
    if (!stays || !item || !view) return;
    let faded: HTMLElement[] = [];
    const pin = () => {
      const over =
        item.previousElementSibling?.getBoundingClientRect().bottom ??
        item.parentElement!.getBoundingClientRect().top;
      // (held once it stays held for a line more: that a reply was not sent takes one)
      const free = item.hasAttribute('data-pinned') ? FREE - 60 : FREE;
      item.toggleAttribute('data-goes-by', view.clientHeight < EDGE + item.offsetHeight + free);
      const here = item.getBoundingClientRect();
      const held = here.top - over > APART;
      const under = new Map<HTMLElement, number>();
      const from = view.getBoundingClientRect().top;
      for (let line = held && item.nextElementSibling; line; line = line.nextElementSibling) {
        const at = line.getBoundingClientRect();
        if (at.top > here.bottom + FADES) break;
        if (at.bottom > from) under.set(line as HTMLElement, Math.round(here.bottom - at.top));
      }
      item.toggleAttribute('data-pinned', held);
      for (const line of faded) if (!under.has(line)) line.style.removeProperty('--under');
      for (const [line, px] of under) line.style.setProperty('--under', `${px}px`);
      faded = [...under.keys()];
    };
    pin();
    view.addEventListener('scroll', pin, { passive: true });
    const timer = open ? setInterval(pin, 250) : setTimeout(() => setAnswered(false), SEEN);
    return () => {
      view.removeEventListener('scroll', pin);
      clearInterval(timer);
      if (open) setAnswered(item.hasAttribute('data-pinned'));
      item.removeAttribute('data-pinned');
      item.removeAttribute('data-goes-by');
      for (const line of faded) line.style.removeProperty('--under');
      if (!open) view.dispatchEvent(new Event('scroll')); // (the next one that waits takes the place at once)
    };
  }, [stays, open]);
  // (answered, there is nothing left to look into: open Details stood on under the answer)
  useLayoutEffect(() => {
    if (closed && more.current) more.current.open = false;
  }, [closed]);
  const settled =
    result === 'Allowed once.'
      ? 'Allowed'
      : result === 'Denied.'
        ? 'Denied'
        : result?.startsWith('Allowed for the rest of this job') ||
            result?.startsWith('No answer came in time') // (refused for them before it expired: never 'expired')
          ? result
          : '';
  // 'once', 'job' (this request now, and the rest of its kind for this job: the agent checks the kind), or 'deny'
  const choose = async (
    reply: 'once' | 'job' | 'deny',
    press?: { detail: number; isTrusted?: boolean }
  ) => {
    if (
      !open ||
      (decision && (!press?.isTrusted || (decision.disabled && reply === 'once'))) ||
      locked.current ||
      (press?.detail && !look()) || // (0: a key, or a screen reader)
      (approval && Date.now() >= approval.expires_at * 1000)
    )
      return;
    locked.current = true;
    setSending(true);
    setError('');
    try {
      if (decision) return await decision.decide(reply === 'once');
      if (!onReply || !approval) return;
      const words =
        reply === 'once' ? 'Allow once' : reply === 'job' ? 'Allow for this job' : 'Deny';
      await onReply(`${words} ${approval.code}`, approval.code);
    } catch {
      locked.current = false;
      setSending(false);
      if (!decision) setError('The reply was not sent. Try again.');
    }
  };
  return (
    <div
      ref={card}
      // (the Mac app makes no new page over an 'open' request of a Worker; a local card is kept on this Mac and comes back)
      data-worker-approval={open ? (decision ? 'open local' : 'open') : answered ? 'answered' : ''}
      onPointerMove={() => open && hold(true)}
      onPointerDown={() => open && hold(true)} // (a finger, or a hand that had rested, moves nothing first)
      onPointerLeave={() => hold(false)}
    >
      <p className="[overflow-wrap:anywhere] whitespace-pre-wrap">{text}</p>
      {decision && <p className="text-muted-foreground mt-2">{decision.note}</p>}
      {(settled || expired || result || error) && (
        // (its answer stands where its buttons stood, as tall as they were: nothing above it moves)
        <p role="status" className={approval && !open ? 'mt-3 flex min-h-11 items-center' : 'mt-2'}>
          {settled ||
            (expired ? 'This request has run out.' : (unsure && error) || result || error)}
        </p>
      )}
      {open && (
        <div
          ref={row}
          className={`mt-3 flex flex-wrap gap-2 transition-opacity ${ready ? '' : 'opacity-50'}`}
        >
          {(decision || approval?.choices.includes('allow_once')) && (
            <Button
              type="button"
              className="min-h-11"
              disabled={sending || decision?.disabled}
              onClick={(e) => void choose('once', e)}
            >
              {decision?.label ?? 'Allow'}
            </Button>
          )}
          {approval?.choices.includes('allow_once') && approval.job_scope && (
            <Button
              type="button"
              variant="secondary"
              className="min-h-11"
              disabled={sending}
              onClick={(e) => void choose('job', e)}
            >
              Allow {approval.job_scope} for this job
            </Button>
          )}
          {(decision || approval?.choices.includes('reject_once')) && (
            <Button
              type="button"
              variant="secondary"
              className="min-h-11"
              disabled={sending}
              onClick={(e) => void choose('deny', e)}
            >
              No
            </Button>
          )}
          {/* (beside the buttons: a line of its own above them moved them) */}
          {slow && (
            <span role="status" className="self-center">
              Sending…
            </span>
          )}
        </div>
      )}
      {(decision?.details || details.length > 0) && (
        <details
          ref={more}
          className="text-muted-foreground mt-3"
          onToggle={(e) => {
            if (open) hold(e.currentTarget.open);
            if (!e.currentTarget.open) return;
            // (held at the edge it is let go to be read, back to its own place among the lines: the talk goes there with it)
            const view = card.current?.closest('[data-slot="message-scroller-viewport"]');
            const above = view
              ? card.current!.getBoundingClientRect().top - view.getBoundingClientRect().top - EDGE
              : 0;
            if (above < 0) view!.scrollTop += above;
            // (the page may be standing still: what was opened to be read comes into view)
            else e.currentTarget.scrollIntoView({ block: 'nearest' });
          }}
        >
          <summary className="cursor-pointer text-sm">Details</summary>
          {decision?.details}
          {details.map(([name, value], i) => (
            <div key={i} className="mt-2">
              {name && (
                <p
                  className={value ? 'text-xs' : 'text-foreground text-sm [overflow-wrap:anywhere]'}
                >
                  {name}
                </p>
              )}
              {value && (
                <pre className="text-foreground text-sm [overflow-wrap:anywhere] whitespace-pre-wrap">
                  {value}
                </pre>
              )}
            </div>
          ))}
        </details>
      )}
    </div>
  );
}
