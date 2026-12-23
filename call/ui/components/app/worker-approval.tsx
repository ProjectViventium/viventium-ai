'use client';

import { useEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';

export type ApprovalReply = (text: string, code: string) => Promise<unknown>;

/** How long a request's buttons must have stood in their place before a press counts, in ms. */
const STILL = 500;
/** A pointer that has rested this long on a request lets the page follow again, in ms. */
const RESTED = 5000;

/** The command a request would run, as a person reads it: "" for any other request. A sign that shows nothing, only
 * looks like a space or turns the text around is written out, so what stands here is what runs. */
function commandOf(request: string): string {
  try {
    const call = JSON.parse(request)?.request?.toolCall;
    const tool = call?._meta?.['x.ai/tool'];
    const command = { ...call?.rawInput, ...tool?.input }.command;
    return typeof command === 'string'
      ? command.replace(
          /[^\P{C}\n]|[^\P{Z} ]|[\p{DI}\u2800]/gu,
          (sign) => `\\u{${sign.codePointAt(0)!.toString(16)}}`
        )
      : '';
  } catch {
    return '';
  }
}

/** Presentation only. The agent checks the exact reply, page, request, preview and expiry. */
export function WorkerApproval({
  message,
  structured,
  result,
  onReply,
  onHold,
}: {
  message: string;
  structured: boolean;
  result?: string;
  onReply?: ApprovalReply;
  /** The pointer moves on this open request (true), or has left it or rests: the page stands still meanwhile. */
  onHold?: (held: boolean) => void;
}) {
  let text = message;
  let fullRequest = '';
  let approval:
    | { code: string; expires_at: number; choices: string[]; job_scope?: string }
    | undefined;
  if (structured) {
    text = 'The full request could not be shown.';
    try {
      const payload = JSON.parse(message);
      if (typeof payload?.text === 'string' && typeof payload?.request === 'string') {
        text = payload.text;
        fullRequest = payload.request;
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
  const command = fullRequest && commandOf(fullRequest);
  const [now, setNow] = useState(Date.now());
  const [sending, setSending] = useState(false);
  const locked = useRef(false);
  // A new request, answer or line moves the page, and a press meant for another line would land on 'Allow' of a
  // request nobody read. So the page stands still while the pointer moves on an open request (onHold), and a press counts
  // only once the buttons have stood still: they are dim until then. Keys always count: their focus moves along.
  const row = useRef<HTMLDivElement>(null);
  const place = useRef({ top: NaN, since: 0 });
  const over = useRef(false);
  const moved = useRef(0);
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
    if (over.current === on) return;
    over.current = on;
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
  const open = !!approval && !expired && !result && !!onReply;
  useEffect(() => {
    if (!open) return;
    look();
    const timer = setInterval(look, 50);
    return () => {
      clearInterval(timer);
      if (over.current) onHold?.(false);
      over.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- (they read refs and set state alone)
  }, [open]);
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
  const choose = async (reply: 'once' | 'job' | 'deny', press?: { detail: number }) => {
    if (
      !approval ||
      !onReply ||
      locked.current ||
      result ||
      (press?.detail && !look()) || // (0: a key, or a screen reader)
      Date.now() >= approval.expires_at * 1000
    )
      return;
    locked.current = true;
    setSending(true);
    setError('');
    try {
      const words =
        reply === 'once' ? 'Allow once' : reply === 'job' ? 'Allow for this job' : 'Deny';
      await onReply(`${words} ${approval.code}`, approval.code);
    } catch {
      locked.current = false;
      setSending(false);
      setError('The reply was not sent. Try again.');
    }
  };
  return (
    <div
      data-worker-approval
      onPointerMove={() => open && hold(true)}
      onPointerDown={() => open && hold(true)} // (a finger, or a hand that had rested, moves nothing first)
      onPointerLeave={() => hold(false)}
    >
      <p className="[overflow-wrap:anywhere] whitespace-pre-wrap">{text}</p>
      {(settled || expired || result || error || sending) && (
        <p role="status" className="mt-2">
          {settled ||
            (expired ? 'This request expired. The Worker stopped.' : result || error || 'Sending…')}
        </p>
      )}
      {approval && open && (
        <div
          ref={row}
          className={`mt-3 flex flex-wrap gap-2 transition-opacity ${ready ? '' : 'opacity-50'}`}
        >
          {approval.choices.includes('allow_once') && (
            <Button
              type="button"
              className="min-h-11"
              disabled={sending}
              onClick={(e) => void choose('once', e)}
            >
              Allow
            </Button>
          )}
          {approval.choices.includes('allow_once') && approval.job_scope && (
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
          {approval.choices.includes('reject_once') && (
            <Button
              type="button"
              variant="secondary"
              className="min-h-11"
              disabled={sending}
              onClick={(e) => void choose('deny', e)}
            >
              Deny
            </Button>
          )}
        </div>
      )}
      {fullRequest && (
        <details
          className="text-muted-foreground mt-3"
          onToggle={(e) => {
            // (the page may be standing still: what was opened to be read comes into view)
            if (e.currentTarget.open) e.currentTarget.scrollIntoView({ block: 'nearest' });
          }}
        >
          <summary className="cursor-pointer text-sm">Details</summary>
          {command && (
            <pre
              data-command
              className="text-foreground mt-2 text-sm [overflow-wrap:anywhere] whitespace-pre-wrap"
            >
              {command}
            </pre>
          )}
          <pre className="mt-2 text-xs [overflow-wrap:anywhere] whitespace-pre-wrap">
            {fullRequest}
          </pre>
        </details>
      )}
    </div>
  );
}
