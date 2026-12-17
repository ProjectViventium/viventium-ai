/** Pure geometry, shared with renderer checks. Coordinates are in body space. */
export const TAU = Math.PI * 2;
export const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
export const mix = (a, b, t) => a + (b - a) * t;
const smooth = (x) => {
  const t = clamp(x, 0, 1);
  return t * t * (3 - 2 * t);
};

/** Finite authored phrase. A new phrase takes the exact current pose as its
 * origin; elapsed time never restarts the body's material or breathing clocks. */
export function sampleActivityPhrase(from, to, motion, elapsed, startEnergy = 0) {
  const { prepare, act, settle, anticipation, overshoot } = motion;
  let part, t, energy;
  if (elapsed < prepare) {
    part = 'prepare';
    t = smooth(elapsed / prepare);
    energy = mix(startEnergy, 0.22, t);
  } else if (elapsed < prepare + act) {
    part = 'act';
    t = smooth((elapsed - prepare) / act);
    energy = mix(0.22, 1, t);
  } else if (elapsed < prepare + act + settle) {
    part = 'settle';
    t = smooth((elapsed - prepare - act) / settle);
    energy = 1 - t;
  } else return { pose: { ...to }, energy: 0, part: 'hold', done: true };
  const pose = {};
  for (const key of Object.keys(to)) {
    const preparation = from[key] - (to[key] - from[key]) * anticipation;
    const directed = to[key] + (to[key] - from[key]) * overshoot;
    pose[key] =
      part === 'prepare'
        ? mix(from[key], preparation, t)
        : part === 'act'
          ? mix(preparation, directed, t)
          : mix(directed, to[key], t);
  }
  return { pose, energy, part, done: false };
}

function attitude(point, pose, a = 0) {
  const lobe = 1 + pose.lobes * 0.18 * Math.cos(a * 2);
  return [
    point[0] * pose.width * lobe + pose.offsetX,
    point[1] * pose.height + pose.offsetY,
    point[2] * pose.depth,
  ];
}
export function sampleMonolithPlate(u, v, layer, pose) {
  const corners = [
    [-0.48, -0.83],
    [0.25, -0.89],
    [0.55, -0.4],
    [0.43, 0.79],
    [-0.29, 0.88],
    [-0.56, 0.34],
  ];
  const wrapped = ((u % 1) + 1) % 1,
    n = wrapped * 6,
    i = Math.floor(n),
    t = n - i,
    p = corners[i],
    q = corners[(i + 1) % 6];
  const offset = layer - 2,
    angle = offset * (0.055 + pose.twist * 0.055);
  const px = mix(p[0], q[0], t) * 0.83,
    py = mix(p[1], q[1], t) * 0.82;
  const x = px * Math.cos(angle) - py * Math.sin(angle) + offset * (0.08 + pose.aperture * 0.065);
  const y = px * Math.sin(angle) + py * Math.cos(angle) + offset * 0.035;
  const z = (v - 0.5) * 0.095 + offset * 0.15;
  return attitude([x, y, z], pose, u * TAU);
}

function ligature(u, v, phase, pose) {
  const segments = [
    [
      [-0.78, 0.5],
      [-0.62, 0.34],
      [-0.74, -0.36],
      [-0.39, -0.57],
    ],
    [
      [-0.39, -0.57],
      [-0.12, -0.72],
      [0.32, -0.55],
      [0.13, -0.12],
    ],
    [
      [0.13, -0.12],
      [-0.1, 0.2],
      [0.05, 0.55],
      [0.49, 0.5],
    ],
    [
      [0.49, 0.5],
      [0.74, 0.47],
      [0.78, 0.0],
      [0.63, -0.27],
    ],
  ];
  const n = clamp(u, 0, 1) * 4,
    index = Math.min(3, Math.floor(n)),
    t = n - index,
    s = 1 - t,
    [a, b, c, d] = segments[index];
  const center = [0, 1].map(
    (k) => s * s * s * a[k] + 3 * s * s * t * b[k] + 3 * s * t * t * c[k] + t * t * t * d[k]
  );
  const tangent = [0, 1].map(
    (k) => 3 * s * s * (b[k] - a[k]) + 6 * s * t * (c[k] - b[k]) + 3 * t * t * (d[k] - c[k])
  );
  const length = Math.hypot(...tangent) || 1;
  const width =
    (0.025 + 0.16 * Math.sin(Math.PI * clamp(u, 0, 1)) ** 0.75) *
    (0.8 + pose.aperture * 0.15) *
    (1 + 0.22 * Math.sin(u * TAU));
  const bend = Math.sin(u * TAU) * Math.sin(u * Math.PI);
  return [
    center[0] - (tangent[1] / length) * (v - 0.5) * width + pose.twist * 0.035 * bend,
    center[1] + (tangent[0] / length) * (v - 0.5) * width + 0.018 * Math.sin(phase * 0.25) * bend,
    0.025 * Math.sin(u * Math.PI),
  ];
}

export function sampleFormPoint(form, u, v, phase, pose) {
  const a = u * TAU,
    b = v * TAU;
  const agitation = Math.sin(phase * 0.35 + a * 2) * 0.025;
  let x, y, z;
  if (form === 'filament') {
    const center = 0.62 + 0.048 * Math.cos(a * 3 + 0.5) + pose.lobes * 0.32 * Math.cos(a * 2);
    const tube = 0.16 + (0.16 * (1.5 - pose.aperture)) / 1.5 + 0.045 * Math.cos(a * 2 - 0.65);
    const twist =
      b + a * 2 + pose.twist * Math.sin(a * 2) + 0.28 * Math.sin(a * 3 - 0.7) + phase * 0.12;
    const radius = center + tube * Math.cos(twist);
    x = Math.cos(a) * radius * 1.09;
    y = Math.sin(a) * radius;
    z = tube * Math.sin(twist) + 0.1 * Math.sin(a * 2 + 0.3);
  } else if (form === 'mantle') {
    const s = u * 2 - 1,
      t = v * 2 - 1;
    x = s * (0.77 + 0.15 * Math.cos(t * 2));
    y = t * 0.81 + 0.19 * Math.cos(s * Math.PI) + pose.lobes * 0.24 * Math.sin(s * Math.PI * 2);
    z =
      0.34 * Math.sin(s * Math.PI) +
      0.26 * Math.cos(t * Math.PI) +
      pose.twist * 0.11 * Math.sin((s + t) * Math.PI) +
      0.055 * Math.sin(s * 5 + t * 3 - phase * 0.6);
    x += 0.14 * Math.sin(t * 2) * pose.twist;
  } else if (form === 'murmuration') {
    const latitude = Math.acos(1 - 2 * u),
      longitude = b + u * 17.5 + phase * 0.23;
    const depth = 0.57 + 0.2 * Math.sin(b * 5 + u * 7) ** 2;
    const waft = 0.05 * Math.sin(phase * 0.6 + b * 3 + u * 9);
    x = Math.sin(latitude) * Math.cos(longitude) * (depth + waft);
    y = Math.cos(latitude) * 0.92;
    z = Math.sin(latitude) * Math.sin(longitude) * (depth + waft);
    x += pose.lobes * 0.5 * Math.sin(latitude * 2) + 0.1 * pose.twist * Math.sin(latitude * 3);
  } else if (form === 'ink') {
    const arm = b + 0.14 * Math.sin(b * 3),
      r = 0.12 + u * 0.83;
    const curl = (1.65 - pose.aperture) * u * u * 1.75;
    const heading =
      arm +
      curl +
      pose.twist * 0.17 * Math.sin(u * Math.PI) +
      0.07 * Math.sin(phase * 0.3 + u * 4 + b);
    x = Math.cos(heading) * r;
    y = Math.sin(heading) * r;
    z = 0.19 * Math.sin(u * 4 + b * 2) + 0.18 * Math.sin(b);
    x += pose.lobes * 0.18 * Math.sin(arm * 2) * u;
  } else if (form === 'liquid') {
    const lat = (v - 0.5) * Math.PI;
    const surface =
      0.86 +
      0.07 * Math.sin(a * 3 + lat * 2 + phase * 0.22) +
      pose.lobes * 0.17 * Math.cos(a * 2) * Math.cos(lat);
    x = surface * Math.cos(lat) * Math.cos(a);
    y = surface * Math.sin(lat);
    z = surface * Math.cos(lat) * Math.sin(a) * 0.78;
    x += pose.twist * 0.055 * Math.sin(lat * 3);
  } else if (form === 'aperture') {
    const r = 0.24 + v * 0.69;
    const ripple = 0.015 * Math.sin(a * 5 + v * 8 - phase * 0.35);
    const inner = 0.32 + 0.15 * pose.aperture;
    const radius = inner + (r - 0.24) * (1.12 - inner) + ripple;
    x = Math.cos(a) * radius;
    y = Math.sin(a) * radius;
    z =
      (1 - v) * 0.34 +
      0.14 * Math.cos(a * 2 + v * 2 + pose.twist) +
      pose.lobes * 0.25 * Math.cos(a * 3);
  } else if (form === 'monolith') {
    const n = clamp(u, 0, 1) * 5;
    return sampleMonolithPlate(n % 1, v, Math.min(4, Math.floor(n)), pose);
  } else if (form === 'ligature') {
    [x, y, z] = ligature(u, v, phase, pose);
  } else throw new TypeError('Unknown presence form');
  // The same activity attitude deforms every family. All values remain
  // continuous while the host changes activity, audio or disposition.
  if (form !== 'ligature') y += agitation * 0.2;
  return attitude([x, y, z], pose, a);
}

export function projectPoint(point, pose, pointer, scale, center, pulse = 1) {
  let [x, y, z] = point;
  // The cursor pulls the body, not its center out from under the user.
  const attention = 0.12;
  x += pointer.x * attention * (0.65 + Math.max(0, x * pointer.x));
  y += pointer.y * attention * (0.65 + Math.max(0, y * pointer.y));
  const pitch = pose.pitch + pointer.y * 0.24,
    yaw = -0.2 + pointer.x * 0.3,
    roll = pose.roll + pointer.x * 0.055;
  const py = y * Math.cos(pitch) - z * Math.sin(pitch),
    pz = y * Math.sin(pitch) + z * Math.cos(pitch);
  const px = x * Math.cos(yaw) + pz * Math.sin(yaw);
  z = pz * Math.cos(yaw) - x * Math.sin(yaw);
  x = px * Math.cos(roll) - py * Math.sin(roll);
  y = px * Math.sin(roll) + py * Math.cos(roll);
  const perspective = 4.8 / (4.8 - z);
  return [
    center[0] + x * scale * perspective * pulse,
    center[1] + y * scale * perspective * pulse,
    z,
  ];
}
