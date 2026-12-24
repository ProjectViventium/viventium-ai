// What is typed while nothing on the conversation's page has the cursor goes into the message box: the letters from before
// the box is drawn (this runs with the page's first line, its program comes later), and those behind a press on Talk or on
// an empty place, which took the cursor out of it.
declare global {
  interface Window {
    /** The message box: it takes what is typed, all that was kept at once. Without one it is kept; null: nobody wants it. */
    vxBox?: (take?: ((typed: string) => boolean) | null) => void;
  }
}

export const LETTERS = `(() => {
  let take, kept = '';
  window.vxBox = (to) => {
    take = to;
    if (to && kept) to(kept);
    if (to !== undefined) kept = '';
  };
  const waits = (key, free) => {
    if (key === 'Backspace') return !!kept && ((kept = kept.slice(0, -1)), true);
    if (key === 'Enter' ? !free || !kept.trim() : key.length > 1 || (key === ' ' && !kept)) return false;
    kept += key === 'Enter' ? '\\n' : key;
    return true;
  };
  addEventListener('keydown', (e) => {
    const at = document.activeElement, free = !at || at === document.body;
    if (take === null || location.pathname !== '/' || e.defaultPrevented || e.isComposing || e.metaKey || e.ctrlKey) return;
    if (!free && (e.key === ' ' || at.matches('input,textarea,select,iframe,[contenteditable]'))) return;
    if (document.querySelector('[role=dialog],[role=alertdialog],[role=menu],[role=listbox]')) return;
    if (take ? e.key.length === 1 && take(e.key) : waits(e.key, free)) e.preventDefault();
  }, true);
})()`;
