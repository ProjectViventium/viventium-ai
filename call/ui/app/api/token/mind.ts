import { promises as fs } from 'node:fs';
import path from 'node:path';
import { dataPath } from '../../../lib/paths';

// Her mind as the last start found it, read as her channels read it (core/accounts.py mind_down, by the same rule: one
// table of cases runs through both, tests/call_page_test.py). vx mind_answers keeps its verdict in logs/mind-answer:
// what happened on its first line, the profile it is of on its second. It says her mind cannot answer until something
// is changed only when this Mac could not run its model ("load"), or her provider refused it or needs a key or a
// sign-in (its own status, as core/accounts.failure_of classes it: 401, 403). A server error, a limit, no connection,
// no word or no answer in time may pass by itself, and never counts (a startup 503 left the
// page saying to choose another mind after the provider came back). It counts only while it is of the profile running
// now (logs/profile), no older than her agent's start (logs/agent.pid) and newer than her last answer on any channel
// (state/core/mind-answered). Paths are read at each ask, as the rest of the page reads them.
// A refusal keeps its own sentence on a third line (settings/probe.py: which plan, that it ran out or was refused, and
// what helps). The page says it while the verdict stands, for a limit too: a start asked, and nothing else can answer.
const NEEDS_CHANGE = new Set([401, 403]);

function folders(): { logs: string; state: string } {
  const cwd = process.cwd();
  const root =
    process.env.VX_ROOT ??
    (cwd.endsWith(path.join('call', 'ui')) ? path.resolve(cwd, '..', '..') : cwd);
  return {
    logs: dataPath('logs', process.env.VX_SETTINGS_ROOT ?? root),
    state: dataPath('state', root),
  };
}

async function changed(file: string): Promise<number | null> {
  try {
    return (await fs.stat(file)).mtimeMs;
  } catch {
    return null;
  }
}

async function standing(): Promise<string[] | null> {
  const { logs, state } = folders();
  let said: string[];
  let profile: string;
  let written: number;
  try {
    said = (await fs.readFile(path.join(logs, 'mind-answer'), 'utf8')).split('\n');
    written = (await fs.stat(path.join(logs, 'mind-answer'))).mtimeMs;
    profile = (await fs.readFile(path.join(logs, 'profile'), 'utf8')).trim();
  } catch {
    return null;
  }
  if (!profile || (said[1] ?? '').trim() !== profile) return null;
  const started = await changed(path.join(logs, 'agent.pid'));
  const answered = await changed(path.join(state, 'core', 'mind-answered'));
  if ((started !== null && started > written) || (answered !== null && answered >= written))
    return null;
  return said;
}

export async function mindDown(): Promise<boolean> {
  const what = ((await standing())?.[0] ?? '').trim().split(' ').filter(Boolean);
  return what[0] === 'load' || (what[0] === 'refused' && NEEDS_CHANGE.has(Number(what[1])));
}

/** Why her mind cannot answer, in the start's own sentence, or '' when it has none that stands. */
export async function mindSays(): Promise<string> {
  const said = await standing();
  return said?.[0].startsWith('refused ') ? (said[2] ?? '').trim() : '';
}
