// What each Settings page last showed, kept in this page's memory only (never on disk: it names your accounts), so
// a page opened again from the toolbar shows its values at once and refreshes them behind. A new window starts
// empty and shows the server's last look, which the page server keeps the same way.
const last = new Map<string, unknown>();

export function recall<T>(page: string): T | null {
  return (last.get(page) as T | undefined) ?? null;
}

export function remember<T>(page: string, value: T | null): T | null {
  if (value) last.set(page, value);
  return value;
}
