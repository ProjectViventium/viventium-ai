import path from 'node:path';

// Native adapter for core.paths. Keep the policy here, never in a route.
export function dataPath(relative: string, root?: string, inventory = false): string {
  const cwd = process.cwd();
  root ??=
    process.env.VX_ROOT ??
    (cwd.endsWith(path.join('call', 'ui')) ? path.resolve(cwd, '../..') : cwd);
  const [top, ...parts] = relative.split('/');
  if (inventory) return path.join(root, relative);
  // (never VX_LOGS: that is where a run writes its own log lines, core/paths.py)
  const override = ({ state: 'VX_STATE' } as Record<string, string>)[top];
  const base =
    (override && process.env[override]) ||
    path.join(path.resolve(process.env.VX_HOME || root), top);
  return path.join(base, ...parts);
}
