import { savedArt } from './soul/art-format.js';

// A phone's own photos are up to 8064 points wide. Only the small copy made here leaves the page.
const SIDE = 8192;

export async function prepareArt(file: File) {
  if (file.size > 30 * 1024 * 1024) throw new Error('Choose an image under 30 MB.');
  const bytes = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const header = String.fromCharCode(...bytes);
  const png = header.startsWith('\x89PNG\r\n\x1a\n');
  const jpeg = header.startsWith('\xff\xd8\xff');
  const webp = header.startsWith('RIFF') && header.slice(8) === 'WEBP';
  if (!png && !jpeg && !webp) throw new Error('Choose a PNG, JPEG or WebP image.');
  const sheet = file.name.toLowerCase().endsWith('.soul.png');
  const source = URL.createObjectURL(
    file.slice(0, file.size, png ? 'image/png' : jpeg ? 'image/jpeg' : 'image/webp')
  );
  try {
    const image = new Image();
    await new Promise<void>((resolve, reject) => {
      image.onload = () => resolve();
      image.onerror = () => reject(new Error('Cannot read this image. Try another one.'));
      image.src = source;
    });
    const { naturalWidth: w, naturalHeight: h } = image;
    if (!w || !h || Math.max(w, h) > SIDE)
      throw new Error('Choose a smaller image, up to 8192 × 8192.');
    if (sheet && (!png || w !== h || w % 3 !== 0))
      throw new Error('Use a square PNG with three equal rows and columns.');
    const canvas = document.createElement('canvas');
    const side = sheet ? 768 : 384;
    canvas.width = canvas.height = side;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Cannot open an image on this device.');
    ctx.imageSmoothingQuality = 'high';
    if (sheet) {
      // Crop at native resolution first. Otherwise the scaler can bleed a neighbouring
      // pose into a fully transparent square and pass an empty expression as valid.
      const tile = document.createElement('canvas');
      tile.width = tile.height = w / 3;
      const crop = tile.getContext('2d');
      if (!crop) throw new Error('Cannot open an image on this device.');
      for (let cell = 0; cell < 9; cell++) {
        const x = cell % 3,
          y = Math.floor(cell / 3);
        crop.clearRect(0, 0, tile.width, tile.height);
        crop.drawImage(image, -x * tile.width, -y * tile.height);
        ctx.drawImage(tile, x * 256, y * 256, 256, 256);
      }
    } else {
      const k = side / Math.max(w, h);
      ctx.drawImage(image, (side - w * k) / 2, (side - h * k) / 2, w * k, h * k);
    }
    const pixels = ctx.getImageData(0, 0, side, side).data;
    const tile = sheet ? 256 : side;
    for (let y = 0; y < side; y += tile)
      for (let x = 0; x < side; x += tile) {
        let visible = false;
        for (let j = y; j < y + tile && !visible; j++)
          for (let i = x; i < x + tile; i++) {
            if (pixels[4 * (j * side + i) + 3] > 20) {
              visible = true;
              break;
            }
          }
        if (!visible)
          throw new Error(
            sheet ? 'Fill all nine poses in the sheet.' : 'Choose an image with visible artwork.'
          );
      }
    const art = savedArt(canvas.toDataURL('image/png'));
    if (!art) throw new Error('Cannot save this image. Try a smaller one.');
    return art;
  } finally {
    URL.revokeObjectURL(source);
  }
}
