// A cross-section of translucent filaments. Projecting them into a column
// concentrates light where a fold turns. Every note shares the same geometry.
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
export function playbackWave(draw: NonNullable<ReturnType<typeof voiceWave>>) {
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

// The media element owns time. This surface has no clock or audio graph.
export function voiceWave(
  canvas: HTMLCanvasElement,
  levels: Float32Array,
  live = false,
  theme?: string,
  spectrum?: Float32Array
) {
  const pen = canvas.getContext('2d');
  if (!pen) return;
  const { width, height } = canvas;
  const image = pen.createImageData(width, height);
  const line = new Float32Array((height + 10) * 3);
  const envelope = new Float32Array(width);
  const flow = new Float32Array(live ? 0 : levels.length);
  const color = new Float32Array(width);
  const trail = new Float32Array(width);
  const radius = live ? 2 : max(4, Math.round(levels.length / 20));
  const span = levels.length - 1 + (live ? radius : 0);
  const halfColumn = span / (2 * (width - 1));
  const heights = new Float32Array(levels.length + 3 * radius);
  const level = (at: number) => {
    const i = Math.floor(at);
    return (levels[i] || 0) * (1 - (at - i)) + (levels[i + 1] || 0) * (at - i);
  };
  // The outline spans more syllables on a long note. Keep a separate, short
  // window for rests. Its center always reaches at least one canvas column.
  const presence = live
    ? null
    : levels.map((v, i) => 512 * max(v, levels[i - 1] || 0, levels[i + 1] || 0));
  const fade = Math.exp(-30 / width);
  function sample() {
    // Smooth the silhouette, but keep the short gaps in the original sound.
    // Ease out codec noise instead of drawing a hairline across every breath.
    for (let i = 0; i < levels.length; i++) {
      const v = levels[i];
      heights[i + radius] = v ** 0.38 * (v / (v + 0.006));
    }
    for (let x = 0; x < width; x++) {
      const u = x / (width - 1);
      const at = u * span;
      const center = Math.round(at);
      let energy = 0,
        hue = 0,
        cap = min(1, min(u, 1 - u) * 12);
      for (let i = center - radius; i <= center + radius; i++) {
        const weight = 1 + cos(((i - at) * Math.PI) / (radius + 0.5));
        const strength = heights[i + radius] * weight;
        energy += strength;
        hue += strength * (spectrum?.[i] || 0);
        if (presence && i >= 0 && i < presence.length)
          cap = min(cap, presence[i] + max(0, abs(at - i) - halfColumn) / max(1, radius * 0.19));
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
  // Integrating energy and brightness once makes a seek repeatable. A
  // silent interval advances the player, but never winds up the reflection.
  if (!live) {
    sample();
    for (let i = 1; i < levels.length; i++)
      flow[i] =
        flow[i - 1] +
        min(1, 3 * Math.sqrt(levels[i - 1])) * (1.06 + 0.82 * (spectrum?.[i - 1] || 0));
  }
  const signature = live
    ? 0
    : (envelope.reduce((s, v, x) => s + v * sin((12 * x) / width), 0) * 1.55) / width;
  return (t = 0, head = -1, light = t) => {
    if (live) sample();
    const dark = theme ? theme === 'dark' : !!canvas.closest('.dark');
    // A brief prism at a new syllable, not a repeating flash.
    const at = live ? levels.length - 1 : head * span;
    const lookback = live || !t ? 2 : min(2, (0.1 * at) / t);
    const pulse = min(1, 3.2 * max(0, level(at) - level(at - lookback)));
    const i = max(0, min(span - 1, Math.floor(at)));
    const rate = live ? 1 : flow[i + 1] - flow[i];
    const elapsed = live || at <= 0 ? t : ((flow[i] + rate * (at - i)) * t) / at;
    shade(
      image,
      line,
      envelope,
      color,
      trail,
      dark,
      signature,
      elapsed + (light - t) * rate,
      head,
      pulse * max(0, 1 - (light - t) / coast)
    );
    pen.putImageData(image, 0, 0);
  };
}

// Keep this loop shared across recording and every player. WebKit can then reuse
// the same optimized drawing code as new messages enter the conversation.
function shade(
  image: ImageData,
  line: Float32Array,
  envelope: Float32Array,
  color: Float32Array,
  trail: Float32Array,
  dark: boolean,
  signature: number,
  t: number,
  head: number,
  pulse: number
) {
  const { data: rgba, width, height } = image;
  const shift = 3 * min(4, Math.round(height / 27));
  const cut = Math.round(height * (0.5 + 0.115 * sin(12 * t)));
  rgba.fill(0);
  for (let x = 0; x < width; x++) {
    const u = x / (width - 1);
    const focus = max(0, 1 - 7 * abs(u - head));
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
    const prism = 0.5 + 0.5 * cos(signature + u * (17 + 6 * tone) - 1.4 * t);
    line.fill(0);
    const phase =
      1.05 * tone +
      8.86 * u -
      2.4 * t +
      0.68 * sin(5 * u + t * 1.6) +
      signature -
      0.21 * flare +
      0.2 * focus * focus;
    const rim = 0.75 * focus * focus;
    const curl = 0.24 * (0.18 + tone + 0.35 * flare + 0.25 * rim) * cos(1.48 * phase + t);
    const swing = 0.19 * sin(6.43 * u + 2.21 * t) + 0.09 * sin(17.8 * u - 2 * t + signature);
    const a = 0.59 * cos(phase),
      b = 0.56 * sin(1.29 * phase + 0.08);
    const c = 0.41 * sin(11 * u + t * 1.9 - 0.5 * signature),
      bend = 0.23 * sin(phase + t * 0.87);
    const glint = 0.5 + 0.5 * cos(15 * u - 2.8 * t + signature) + 0.23 * focus * focus;
    const tint =
      0.515 + 0.475 * sin(2.3 * tone + 8.5 * u + t * 1.06 + 0.4 * signature + 0.45 * focus);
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
      const r = 0.882 + (0.222 + 0.56 * tint) * f.x;
      const g = 0.522 + 0.08 * f.z + 0.171 * glint - 0.126 * f.x;
      const blue = 0.473 + 0.026 * f.z + 0.062 * tint - 0.135 * f.x;
      line[k] += r * high;
      line[k + 1] += g * high;
      line[k + 2] += blue * high;
      line[k + 3] += r * low;
      line[k + 4] += g * low;
      line[k + 5] += blue * low;
    }
    // Briefly split the reflection under the moving playback point.
    const end = min(height, bottom + 6);
    for (let y = max(0, top - 4); y < end; y++) {
      const split = flare * (abs(cut - y) < 2 ? 5 : 1.8);
      const i = 3 * (y + 5);
      const r = diffuse(line, i) + split * line[i + shift];
      const g = diffuse(line, i + 1) + split * line[i + 1 - shift];
      const blue = diffuse(line, i + 2) + split * line[i + 2 - shift];
      const peak = max(r, g, blue);
      if (peak < 0.01) continue;
      const alpha = min(1, peak * 1.24) * opacity * min(1, 12 * (0.5 - abs(0.5 - y / height)));
      const gain = 255 / max(0.21, alpha);
      const flash = max(0, peak - 1) / (peak + 0.6);
      const p = (y * width + x) * 4;
      rgba[p] = dark ? gain * r * 0.99 : 255 * (0.026 + (r * 0.738) / peak + flash * 0.65);
      rgba[p + 1] = dark ? gain * g * 0.925 : 255 * (0.021 + (g * 0.585) / peak + flash * 0.681);
      rgba[p + 2] = dark ? gain * blue * 1.01 : 255 * (0.026 + (blue * 0.56) / peak + flash * 0.71);
      rgba[p + 3] = alpha * 255;
    }
  }
}
