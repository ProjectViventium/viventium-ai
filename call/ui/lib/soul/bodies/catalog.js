// This is also the picker order. Keep imports lazy so opening Settings never loads a renderer.
// New bodies need just a name, one literal import and optionally an SVG path (see SOULFACE.md).
export const catalog = {
  field: { name: 'Field', load: () => import('./field.js') },
  filament: { name: 'Filament', load: () => import('./filament.js') },
  dot: { name: 'Dot', load: () => import('./dot.js') },
  face: { name: 'Face', load: () => import('./face.js') },
  tree: { name: 'Tree', load: () => import('./tree.js') },
  brain: { name: 'Brain', load: () => import('./brain.js') },
  brie: {
    name: 'Brie',
    path: 'M-13-7Q-11-15-5-14Q-2-18 2-15Q9-16 13-7M-12-9C-19-8-22 6-17 9Q-10 11-11-3M12-9C19-8 22 6 17 9Q10 11 11-3M-12 6Q-9 15 0 15Q9 15 12 6M-6 0a1.3 1.3 0 1 1 .01 0M6 0a1.3 1.3 0 1 1 .01 0M-3 5Q0 3 3 5Q2 8 0 8Q-2 8-3 5M-5 9Q-2 11 0 8Q2 11 5 9',
    load: () => import('./brie.js'),
  },
  art: { name: 'My art', load: () => import('./art.js') },
};
