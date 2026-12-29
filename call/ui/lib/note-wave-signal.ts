const { PI, sin, cos, sqrt, pow, abs, exp, max, min, round, floor } = Math,
  TAU = 2 * PI;
const clamp = (x: number) => max(0, min(1, x));
const mix = (a: number, b: number, k: number) => a + (b - a) * k;
const bell = (x: number) => exp(-x * x);
export const steps = 448;
// A 16 kHz mono analysis track. Each measurement uses 32 ms of actual audio.
// Two one-pole filters split low body, mid-range and the bright consonant band.
export function analyse(y: Float32Array) {
  const sec = y.length / 16000,
    n = max(3, Math.ceil(sec * 80)),
    rate = n / sec;
  const channel = () => new Float32Array(n),
    rms = channel(),
    pk = channel(),
    low = channel(),
    mid = channel(),
    air = channel(),
    pitch = channel(),
    attack = channel(),
    movement = channel();
  const filt1 = 1 - exp((-TAU * 320) / 16000),
    filt2 = 1 - exp((-TAU * 2200) / 16000);
  const mono = new Float32Array(256);
  for (let i = 0; i < n; i++) {
    const start = round((i * y.length) / n) - 256;
    let l = 0,
      h = 0,
      peak = 0,
      e = 0,
      bass = 0,
      body = 0,
      top = 0;
    for (let j = 0; j < 512; j++) {
      const v = y[start + j] || 0;
      l += filt1 * (v - l);
      h += filt2 * (v - h);
      if (!(j % 2)) mono[j / 2] = h;
      peak = max(peak, abs(v));
      e += v * v;
      bass += l * l;
      body += (h - l) ** 2;
      top += (v - h) ** 2;
    }
    rms[i] = sqrt(e / 512);
    pk[i] = peak;
    low[i] = sqrt(bass / 512);
    mid[i] = sqrt(body / 512);
    air[i] = sqrt(top / 512);
    // Normalized waveform correlation for voiced sounds between 80 and 400 Hz.
    let best = 0.51,
      period = 0;
    if (rms[i] > 0.004)
      for (let k = 20; k <= 100; k += 1) {
        let xy = 0,
          total = 0.00001;
        for (let j = 0; j < 150; j += 2) {
          const a = mono[j],
            b = mono[j + k];
          xy += a * b;
          total += a * a + b * b;
        }
        const corr = ((2 * xy) / total) * (1 - k * 0.0018);
        if (corr > best) {
          best = corr;
          period = k;
        }
      }
    pitch[i] = period && bass > top * 0.45 ? clamp((8000 / period - 75) / 270) : 0;
  }
  const ref = max(0.08, rms.slice().sort()[floor(0.95 * n)]);
  const energy = channel(),
    high = channel();
  for (let i = 0; i < n; i++) {
    const loud = clamp((rms[i] - 0.0018) / ref);
    energy[i] = pow(loud, 0.68) * (0.5 + 0.5 * clamp(rms[i] * 5.6));
    pk[i] = sqrt(clamp((pk[i] - 0.002) * 1.75));
    const sum = low[i] + mid[i] + air[i] + 0.0001;
    high[i] = clamp((2.8 * air[i]) / sum) * pow(energy[i], 0.5);
    air[i] = sqrt(clamp(air[i] * 24));
    const older = max(0, i - 4);
    attack[i] = clamp(1.7 * (energy[i] - energy[older]) + 0.65 * (air[i] - air[older]));
    movement[i] = clamp(1.4 * abs(energy[i] - energy[older]) + 0.58 * abs(pitch[i] - pitch[older]));
  }
  // Envelope follower, with independent onset and decay.
  function follow(a: Float32Array, rise: number, release: number) {
    const out = channel();
    let z = 0;
    for (let i = 0; i < n; i++) {
      const x = a[i];
      z += (x - z) * (1 - exp(-1 / (rate * (x > z ? rise : release))));
      out[i] = z;
    }
    return out;
  }
  function soft(a: Float32Array, ms: number) {
    const out = channel(),
      s = max(0.8, rate * ms * 0.001),
      width = min(n, Math.ceil(s * 2.8));
    const weights = Array.from({ length: 2 * width + 1 }, (_, i) => bell((i - width) / s));
    const sum = weights.reduce((a, b) => a + b);
    for (let i = 0; i < n; i++) {
      let z = 0;
      for (let j = -width; j <= width; j++) z += weights[j + width] * (a[i + j] || 0);
      out[i] = z / sum;
    }
    return out;
  }
  // Smooth in note time. A fast surface and slower, viscous interior retain separate histories.
  const vol = soft(follow(energy, 0.062, 0.164), 79),
    strength = soft(follow(pk, 0.058, 0.164), 77);
  const f = soft(follow(pitch, 0.075, 0.145), 95),
    mod = soft(movement, 111),
    hit = soft(attack, 68);
  const pressure = channel(),
    detail = channel(),
    ink = channel();
  for (let i = 0; i < n; i++) {
    pressure[i] = vol[i] * 0.86 + strength[i] * 0.14;
    detail[i] = 0.56 * high[i] + 0.25 * hit[i] + 0.19 * mod[i];
    ink[i] = min(1, (rms[i] * 0.67 + pk[i] * 0.065) / ref);
  }
  // Speech is full of small gaps. Its loud tenth fills the card, and a quiet note still stands lower.
  const fill = max(1, min(1.6, 1 / pressure.slice().sort()[floor(0.9 * n)]));
  pressure.forEach((v, i) => (pressure[i] = v * fill));
  const veil = soft(follow(pressure, 0.12, 0.27), 107),
    hiss = soft(detail, 100);
  // Integrate frequency, not displacement, to keep adjacent notes in phase.
  const phase = new Float64Array(n + 1);
  for (let i = 0; i < n; i++)
    phase[i + 1] =
      phase[i] + (TAU * max(0.29, 0.22 + 0.39 * f[i] + 0.08 * mod[i] + 0.09 * hiss[i])) / rate;
  // This profile never scrolls. Distance on the material always represents time.
  const track = new Float32Array(steps);
  for (let j = 0; j < steps; j++) {
    const lo = floor((j * n) / steps),
      hi = min(n, Math.ceil(((j + 1) * n) / steps));
    let e = 0;
    for (let i = lo; i < hi; i++) e += ink[i] * ink[i];
    track[j] = sqrt(e / (hi - lo));
  }
  for (let k = 0; k < 38; k++) {
    const tmp = track.slice();
    for (let j = 1; j < steps - 1; j++)
      track[j] = 0.25 * tmp[j - 1] + 0.5 * tmp[j] + 0.25 * tmp[j + 1];
  }
  // Separate a brief redistribution of light from the original wave. Use the
  // strongest onset near each syllable, never the timer or the file name.
  const peaks: { at: number; energy: number; pitch: number }[] = [];
  for (let i = 1; i < n - 1; i++) {
    if (hit[i] < 0.29 || hit[i] < hit[i - 1] || hit[i] <= hit[i + 1]) continue;
    const next = min(n - 1, i + round(rate * 0.085)),
      amp = pressure[next];
    const energy = clamp((hit[i] - 0.24) * 1.55 + 0.59 * amp - 0.16 * veil[i]);
    if (energy < 0.32) continue;
    const last = peaks[peaks.length - 1];
    if (last && i / rate - last.at < 0.78) {
      if (energy <= last.energy) continue;
      peaks.pop();
    }
    peaks.push({ at: i / rate, energy, pitch: f[next] });
  }
  // Give the cover the note's own contours. Retain a window of sustained
  // energy rather than the tallest single sample (often a breath or a click).
  const window = min(n, round(1.12 * rate));
  let sum = 0,
    best = 0,
    cover = 0;
  for (let i = 0; i < n; i++) {
    sum += pressure[i] - (pressure[i - window] || 0);
    if (sum > best) {
      best = sum;
      cover = i / n;
    }
  }
  return {
    seconds: sec,
    cover,
    peaks,
    pressure,
    veil,
    track,
    phase,
    n,
    silent: !energy.some((x) => x > 0),
  };
}
export type WaveSignal = ReturnType<typeof analyse>;
// Solve one-dimensional transport along the card by looking upstream in recorded
// time. A seek reconstructs the same history, independently of the screen rate.
export function waveField(s: WaveSignal, shape: Float32Array, t: number, still = false) {
  const sec = s.seconds;
  // Freeze the same material at rest and for Reduce Motion. As playback
  // starts, let the new sound replace the cover from the leading edge.
  if (s.silent) {
    shape.fill(0);
    return { phase: 0, mass: 0 };
  }
  const elapsed = still ? 0 : t * sec;
  const reveal = (d: number) => {
    const v = clamp((elapsed - 0.64 * d) / 0.56);
    return v * v * (3 - 2 * v);
  };
  // Before the note begins, the signal is quiet.
  const sample = (a: Float32Array, u: number) => {
    const x = min(u * s.n, s.n - 1),
      i = floor(x);
    return x <= -1 ? 0 : mix(a[i] || 0, a[min(i + 1, s.n - 1)], x - i);
  };
  const scale = min(1, sec / 1.7);
  const rest = (s.phase[s.n] % 1.8) - 0.9; // (each note rests in a fold of its own)
  function read(a: Float32Array, d: number) {
    const value = sample(a, t - d / sec);
    if (elapsed >= 1.6) return value;
    return mix(sample(a, s.cover - (d * scale) / sec), value, reveal(d));
  }
  function angle(d: number) {
    const q = (t - d / sec) * s.n,
      i = min(s.n - 1, floor(q));
    const live = q < 0 ? q * s.phase[1] : mix(s.phase[i], s.phase[i + 1], q - i);
    // Preserve phase at the start, even on very long recordings.
    return mix(rest, live, still ? 0 : reveal(d));
  }
  const phase = angle(0);
  let avg = 0;
  for (let i = 0; i < steps; i++) {
    const u = i / (steps - 1),
      x = u * 2 - 1,
      j = 4 * i;
    const envelope = pow(max(0, 1 - x * x), 1.12);
    const k = j + 4 * steps;
    shape[k + 2] = s.track[i] * envelope;
    const travel = 1.12 * u + 0.09 * u * u;
    const near = read(s.pressure, travel),
      deep = read(s.veil, 0.12 + 1.42 * u);
    const wash = read(s.pressure, travel * 0.68 + 0.19);
    const level = 0.58 * near + 0.27 * deep + 0.15 * wash;
    const p = angle(travel) - 7.12 * u + 0.31 * sin(3.1 * u + angle(travel * 0.73));
    const q =
      angle(0.17 + 1.49 * u) - 7.61 * u - 0.59 + 0.47 * sin(angle(0.51 + 0.86 * u) - 3.6 * u);
    const r = angle(0.28 + 0.78 * u) - 4.42 * u + 0.51;
    const lift = sin(p),
      roll = sin(q),
      turn = sin(r + 0.65 * lift);
    const width = level * envelope;
    // Overlapping sheets. Different delays let the old wake wrap around the new crest.
    const tip =
      envelope *
      ((0.76 * lift + 0.17 * lift * lift - 0.062) * near +
        0.29 * deep * turn +
        0.085 * wash * roll);
    const curl =
      envelope * (0.73 * deep * roll + 0.36 * wash * sin(r + 0.31) + 0.083 * near * lift);
    const foot =
      envelope * (0.55 * wash * sin(p - 1.17 - 0.64 * turn) + 0.21 * deep * roll - 0.28 * level);
    const base = 0.17 * envelope * s.track[i] * (1 - 0.98 * clamp(3 * width));
    shape[j] = 0.856 * Math.tanh(1.37 * tip) + base * 0.49;
    shape[j + 1] = 0.84 * Math.tanh(1.28 * foot) - base * 0.61;
    shape[j + 2] = 0.85 * Math.tanh(1.33 * curl) + base * 0.32;
    shape[j + 3] = width;
    shape[k] = turn;
    shape[k + 3] = deep * envelope;
    avg += shape[j + 3];
  }
  // A lifted loop has two feet on the same undisturbed fold. It climbs
  // quickly, drifts with the flow and sheds a second, finer returning strand.
  shape.fill(0, 8 * steps);
  if (!still)
    for (const event of s.peaks) {
      const age = t * sec - event.at;
      if (age <= 0 || age >= 1.12) continue;
      const ease = (v: number) => clamp(v) ** 2 * (3 - 2 * clamp(v));
      const life =
        ease(age / 0.22) * (1 - ease((age - 0.25) / 0.87)) * ease(((1 - t) * sec) / 0.32);
      const energy = event.energy,
        center = 0.165 + 0.26 * event.pitch + age * (0.265 + 0.07 * energy);
      const radius = 0.057 + 0.065 * energy + 0.082 * age;
      const ref = center * (steps - 1),
        mid = 4 * floor(ref);
      const az = mix(shape[mid], shape[mid + 4], ref - floor(ref));
      const lift = (0.34 + 0.46 * energy) * life * (0.82 - 0.71 * az);
      for (
        let i = max(0, floor((center - radius) * steps));
        i < min(steps, (center + radius) * steps);
        i++
      ) {
        const v = (i / (steps - 1) - center) / radius;
        const j = 8 * steps + 4 * i,
          arc = pow(max(0, 1 - v * v), 1.45);
        const tail = arc * (1 + 0.6 * v - 0.21 * cos(3 * v + age * 4));
        const room = max(0, 0.86 - shape[4 * i] - shape[j]);
        const h = lift * tail;
        const rise =
          h < room * 0.82
            ? h
            : room * (0.82 + 0.18 * Math.tanh((h - 0.82 * room) / (0.18 * room + 0.00001)));
        const intensity = life * energy * ease(arc * 3.75);
        shape[j] += rise;
        shape[j + 1] += rise * (0.58 + 0.18 * sin(4 * v + age * 6) - 0.21 * v);
        shape[j + 2] += intensity;
        shape[j + 3] += intensity * bell((v + 0.53 - 1.59 * age) / 0.32);
      }
    }
  return { phase, mass: avg / steps };
}
