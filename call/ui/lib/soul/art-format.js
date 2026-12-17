// Accept a single picture or a 3 × 3 sheet of authored expressions. Keep only re-encoded pixels.
const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUg';
export const isSheet = (art) => art.startsWith(PNG + 'AAAwAAAAMA'); // 768 × 768 IHDR

export function savedArt(value) {
  if (!value || value.length > 3300000) return;
  if (!isSheet(value) && !value.startsWith(PNG + 'AAAYAAAAGA')) return; // 384 × 384
  if (!/[^a-zA-Z0-9+/=]/.test(value.slice(PNG.length))) return value;
}

// Left to right, then top to bottom. These IDs come from expression.js.
export const poses = [
  null,
  'love',
  'laugh',
  'surprise',
  'energized',
  'sad',
  'angry',
  'stressed',
  'tired',
];
