import { execFile } from 'node:child_process';
import path from 'node:path';
import { ROOT, settings, surroundings } from './carry';

// The pages of their own (Subconscious, Scheduling, Prompts, Memory): each is read and changed by its own module of the
// settings package. Asked by the Mac's own page (./[page], ./memory) and by a paired phone (app/api/token/settings).
export const PAGES = new Set(['subconscious', 'scheduling', 'prompts']);

// (Memory's module is asked directly: a look or a change takes well under a second, and what it holds can be long)
export function memory(args: string[], input = ''): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const child = execFile(
      path.join(ROOT, '.venv', 'bin', 'python'),
      ['-m', 'settings.memory', ...args],
      { cwd: ROOT, env: surroundings(input), timeout: 20_000, maxBuffer: 4_000_000 },
      (error, stdout) => {
        try {
          resolve(JSON.parse(stdout));
        } catch {
          reject(error ?? new Error('memory did not answer'));
        }
      }
    );
    child.stdin?.end(input);
  });
}

const ask = (page: string, args: string[], input?: string) =>
  page === 'memory' ? memory(args, input) : settings([page, ...args], input);
export const readPage = (page: string) => ask(page, ['show']);
export const changePage = (page: string, want: unknown) =>
  ask(page, ['apply'], JSON.stringify(want));
