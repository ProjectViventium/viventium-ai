// A cross-section of translucent filaments. Projecting them into a column
// concentrates light where a fold turns.
const { sin, cos, min, max, abs } = Math;
const silk = Array.from({ length: 80 }, (_, i) => {
  const u = i / 79;
  const a = 0.3 * u * Math.PI + 0.7 * Math.acos(1 - 2 * u);
  const shine =
    0.053 + 0.042 * cos(i * 2.2) + 0.63 * cos(1.89 * a + 0.2) ** 28 + 0.74 * sin(2.63 * a) ** 96;
  const x = cos(a);
  return {
    x,
    y: sin(a * 2) + 0.2 * abs(x),
    z: cos(a * 2),
    w: sin(a),
    rim: sin(4 * a + 0.15),
    shine,
  };
});

// WebKit can hold currentTime for several frames. Let only the reflection
// coast for up to 100 ms. The peaks, position and accents stay on media time.
const coast = 0.1;
export function playbackWave(draw: (at: number, position: number, light: number) => void) {
  let last = -1,
    light = 0,
    stamp: number | undefined;
  return (at: number, duration: number, now?: number) => {
    const dt = now === undefined || stamp === undefined ? coast : now - stamp;
    stamp = now;
    const held = at === last;
    if (held && (!at || dt >= coast || light >= at + coast)) return;
    const ahead = last > 0 && at >= last && dt < coast ? max(0, light + dt - at) : 0;
    light = at + min(coast, ahead * (held ? 1 : 1 - dt / coast));
    last = at;
    draw(at, at > 0 ? at / duration : -1, light);
  };
}

// One channel, with a soft falloff either side of the strand.
function diffuse(line: Float32Array, i: number) {
  return (
    line[i] +
    0.33 * (line[i - 3] + line[i + 3]) +
    0.17 * (line[i - 6] + line[i + 6]) +
    0.13 * (line[i - 12] + line[i + 12])
  );
}

// The line a note draws while it is recorded, in the two colours of the chosen theme.
export function voiceWave(
  canvas: HTMLCanvasElement,
  levels: Float32Array,
  spectrum?: Float32Array
) {
  const pen = canvas.getContext('2d');
  if (!pen) return;
  const { width, height } = canvas;
  const image = pen.createImageData(width, height);
  const look = getComputedStyle(canvas);
  const page = document.documentElement;
  let theme: string | undefined;
  let dark = false;
  let colors: number[][] = [];
  const line = new Float32Array((height + 10) * 3);
  const envelope = new Float32Array(width);
  const color = new Float32Array(width);
  const trail = new Float32Array(width);
  const radius = 2;
  const span = levels.length - 1 + radius;
  const heights = new Float32Array(levels.length + 3 * radius);
  const fade = Math.exp(-30 / width);
  function sample() {
    // Ease out noise instead of drawing a hairline across every breath.
    for (let i = 0; i < levels.length; i++) {
      const v = levels[i];
      heights[i + radius] = v ** 0.38 * (v / (v + 0.006));
    }
    for (let x = 0; x < width; x++) {
      const u = x / (width - 1);
      const at = u * span;
      const center = Math.round(at);
      let energy = 0,
        hue = 0;
      const cap = min(1, min(u, 1 - u) * 12);
      for (let i = center - radius; i <= center + radius; i++) {
        const weight = 1 + cos(((i - at) * Math.PI) / (radius + 0.5));
        const strength = heights[i + radius] * weight;
        energy += strength;
        hue += strength * (spectrum?.[i] || 0);
      }
      color[x] = hue / (energy || 1);
      envelope[x] = ((19 * energy) / (radius * 2 + 1)) * cap * (1.58 - 0.58 * cap);
    }
    // Only neighbouring speech can leave light in a pause.
    let left = 0,
      right = 0;
    for (let x = 0; x < width; x++) {
      left = max(envelope[x], left * fade);
      trail[x] = left;
    }
    for (let x = width - 1; x >= 0; x--) {
      right = max(envelope[x], right * fade);
      trail[x] = max(trail[x], right);
    }
  }
  return (t: number) => {
    sample();
    // A brief prism at a new syllable, not a repeating flash.
    const now = levels.length - 1;
    const pulse = min(1, 3.2 * max(0, levels[now] - levels[now - 2]));
    const chosen = page.className + page.dataset.palette;
    if (theme !== chosen) {
      theme = chosen; // (its colours are read once, and again as it changes)
      dark = !!canvas.closest('.dark');
      colors = ['--chat-tone', '--chat-cool'].map((name) =>
        look.getPropertyValue(name).trim().split(' ').map(Number)
      );
    }
    shade(image, line, envelope, color, trail, colors, dark, t, pulse);
    pen.putImageData(image, 0, 0);
  };
}

function shade(
  image: ImageData,
  line: Float32Array,
  envelope: Float32Array,
  color: Float32Array,
  trail: Float32Array,
  [warm, cool]: number[][],
  dark: boolean,
  t: number,
  pulse: number
) {
  const { data: rgba, width, height } = image;
  const shift = 3 * min(4, Math.round(height / 27));
  const cut = Math.round(height * (0.5 + 0.115 * sin(12 * t)));
  const ink = max(...warm);
  rgba.fill(0);
  for (let x = 0; x < width; x++) {
    const u = x / (width - 1);
    const focus = max(0, 1 - 7 * abs(u - 0.94)); // (what is said now)
    const flare = min(1, envelope[x] / 10) * focus * focus * (3 - 2 * focus) * pulse;
    const h = envelope[x] * (1 + 0.13 * focus * focus + 0.13 * flare);
    const tail = max(0, trail[x] - h) * min(1, u * 30, (1 - u) * 30);
    const echo = Math.sqrt(tail * 2.8);
    if (h + echo < 0.18) continue;
    const tone = color[x];
    const wake = min(1, h / 5);
    const fall = min(1, tail * 0.58);
    // A codec's noise floor can otherwise concentrate into a sharp horizontal line.
    const opacity = min(1, h * 0.31 + fall * 0.14) ** 2;
    const prism = 0.5 + 0.5 * cos(u * (17 + 6 * tone) - 1.4 * t);
    line.fill(0);
    const phase =
      1.05 * tone +
      8.86 * u -
      2.4 * t +
      0.68 * sin(5 * u + t * 1.6) -
      0.21 * flare +
      0.2 * focus * focus;
    const rim = 0.75 * focus * focus;
    const curl = 0.24 * (0.18 + tone + 0.35 * flare + 0.25 * rim) * cos(1.48 * phase + t);
    const swing = 0.19 * sin(6.43 * u + 2.21 * t) + 0.09 * sin(17.8 * u - 2 * t);
    const a = 0.59 * cos(phase),
      b = 0.56 * sin(1.29 * phase + 0.08);
    const c = 0.41 * sin(11 * u + t * 1.9),
      bend = 0.23 * sin(phase + t * 0.87);
    const glint = 0.5 + 0.5 * cos(15 * u - 2.8 * t) + 0.23 * focus * focus;
    const tint = 0.515 + 0.475 * sin(2.3 * tone + 8.5 * u + t * 1.06 + 0.45 * focus);
    const power = (0.018 + (h + echo) * 0.091) * (height / 150) * (1 + glint * 0.4);
    let top = height,
      bottom = 0;
    for (let j = 0; j < silk.length; j++) {
      const f = silk[j];
      const depth = swing + a * f.x + b * f.y + c * f.z + bend * f.w + curl * f.rim;
      const heightAt = ((h + echo) * depth + echo * (prism - 0.5) * f.z * 1.3) / 14.8;
      // Softly compress loud peaks inside the hit area.
      const y = height * (0.5 + (0.492 * heightAt) / Math.sqrt(1 + heightAt * heightAt));
      const i = Math.floor(y);
      top = min(top, i);
      bottom = max(bottom, i);
      const k = 3 * (i + 5);
      const w =
        power *
        f.shine *
        (1 + rim * (0.65 + f.rim * 0.54)) *
        (wake + (1 - wake) * (0.37 + 0.87 * f.shine));
      const low = w * (y - i),
        high = w - low;
      const lit = (0.8 + 0.08 * f.z + 0.17 * glint + (0.1 + 0.26 * tint) * f.x) / ink;
      const mix = 0.68 + (0.1 + 0.22 * tint) * f.x;
      const r = lit * (cool[0] + (warm[0] - cool[0]) * mix);
      const g = lit * (cool[1] + (warm[1] - cool[1]) * mix);
      const blue = lit * (cool[2] + (warm[2] - cool[2]) * mix);
      line[k] += r * high;
      line[k + 1] += g * high;
      line[k + 2] += blue * high;
      line[k + 3] += r * low;
      line[k + 4] += g * low;
      line[k + 5] += blue * low;
    }
    // Briefly split the reflection at a new syllable.
    const end = min(height, bottom + 6);
    for (let y = max(0, top - 4); y < end; y++) {
      const split = flare * (abs(cut - y) < 2 ? 5 : 1.8);
      const i = 3 * (y + 5);
      const r = diffuse(line, i) + split * line[i + shift];
      const g = diffuse(line, i + 1) + split * line[i + 1 + shift];
      const blue = diffuse(line, i + 2) + split * line[i + 2 + shift];
      const peak = max(r, g, blue);
      if (peak < 0.01) continue;
      const alpha = min(1, peak * 1.24) * opacity * min(1, 12 * (0.5 - abs(0.5 - y / height)));
      const gain = 255 / max(0.21, alpha);
      const scale = dark ? gain : ink / peak;
      const flash = dark ? 0 : (173 * max(0, peak - 1)) / (peak + 0.6);
      const p = (y * width + x) * 4;
      rgba[p] = scale * r + flash;
      rgba[p + 1] = scale * g + flash;
      rgba[p + 2] = scale * blue + flash;
      rgba[p + 3] = alpha * 255;
    }
  }
}
