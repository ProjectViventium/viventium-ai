export const PALETTES = ['sand', 'mono', 'ginger'] as const;
export type Palette = (typeof PALETTES)[number];
const KEY = 'viventium.palette';

// The Mac keeps the choice. Paint its last known value before the first frame. A phone's
// Settings and conversation can have separate views sharing the same local storage.
export const PALETTE_BOOT = `(() => {
  const read = () => {
    let value;
    try { value = localStorage.getItem('${KEY}'); } catch {}
    document.documentElement.dataset.palette = ${JSON.stringify(PALETTES)}.includes(value) ? value : 'sand';
  };
  read();
  addEventListener('storage', e => { if (e.key === '${KEY}') read(); });
})()`;

function paint(palette: string) {
  // Each voice note in sight is drawn again at a write.
  const { dataset } = document.documentElement;
  if (dataset.palette !== palette) dataset.palette = palette;
}

// The press colours this window at once, even if Settings closes before the save returns.
// Saves finish in order. Only the last answer can end the preview.
let pending = 0;
let confirmed: string;
export function previewPalette(value: Palette) {
  if (!pending) confirmed = document.documentElement.dataset.palette ?? 'sand';
  pending++;
  paint(value);
  return (saved?: Palette) => {
    if (saved) confirmed = saved;
    if (!--pending) applyPalette(confirmed);
  };
}

export function applyPalette(value: unknown) {
  const palette = PALETTES.find((id) => id === value);
  if (!palette || pending) return;
  paint(palette);
  try {
    localStorage.setItem(KEY, palette);
  } catch {
    // The current view still follows the Mac when storage is unavailable.
  }
}
