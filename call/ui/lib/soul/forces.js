/**
 * The hand: where the pointer meets the soul's plane, how fast and which way it moves, and the wake it leaves.
 * Pure numbers, fed by the host every frame in the soul's own units (world units divided by its scale). Shader
 * bodies read them as uniforms (bodies/common.js HAND); particle simulations read them as impulses.
 *
 * The aim: a clash and interaction of repelling forces between the hovering, moving cursor and the particles,
 * depending on how fast it moves, its momentum and its angle. A wake sample is dropped every 40 ms
 * while the hand moves; each one carries the material along, piles it ahead, curls it into eddies behind and lets
 * it spring back past where it was, so a quick flick tears through and a slow pass only parts it. A hand held still
 * never opens a hole (a hole reads as the rejected donut): after a moment the material gathers to it, curious.
 */
export const WAKE_SAMPLES = 8;

export function createHand({ samples = WAKE_SAMPLES } = {}) {
  const wake = Array.from({ length: samples }, () => ({ x: 0, y: 0, vx: 0, vy: 0, age: 99 }));
  const hand = { x: 0, y: 0, vx: 0, vy: 0, speed: 0, presence: 0, still: 0, circled: 0, wake };
  let last = null;
  let next = 0;
  let since = 0;
  // a circle drawn round the soul: the angle swept round its centre in one direction, within three seconds
  let swept = 0;
  let sweptFor = 0;
  let rest = 0;

  /** hit: {x, y} on the soul's plane, or null when the hand is away. dt in seconds. */
  hand.update = (hit, step) => {
    // a step is never negative or huge, whatever the host passes: presence and stillness stay between 0 and 1
    const dt = Math.max(0, Math.min(0.1, Number.isFinite(step) ? step : 0));
    for (const w of wake) w.age += dt;
    if (!hit) {
      hand.presence = Math.max(0, hand.presence - dt * 3);
      hand.still = Math.max(0, hand.still - dt * 4);
      const k = Math.exp(-dt / 0.12);
      hand.vx *= k;
      hand.vy *= k;
      hand.speed = Math.hypot(hand.vx, hand.vy);
      last = null;
      return hand;
    }
    hand.presence = Math.min(1, Math.max(0, hand.presence + dt * 12));
    rest = Math.max(0, rest - dt);
    const r = Math.hypot(hit.x, hit.y);
    if (last && r > 0.45 && r < 3.2 && Math.hypot(last.x, last.y) > 0.45) {
      let da = Math.atan2(hit.y, hit.x) - Math.atan2(last.y, last.x);
      da = ((da + 3 * Math.PI) % (2 * Math.PI)) - Math.PI;
      // turning back, or taking too long, starts the count again: a wobble or a slow drift is not a circle
      if (
        (Math.abs(da) > 0.02 && Math.abs(swept) > 0.3 && Math.sign(da) !== Math.sign(swept)) ||
        sweptFor > 3
      ) {
        swept = 0;
        sweptFor = 0;
      }
      swept += da;
      sweptFor += dt;
      // once round, either way: a whirl (and a short rest, so one circle is one whirl)
      if (Math.abs(swept) > Math.PI * 1.85 && rest === 0) {
        hand.circled = Math.sign(swept);
        swept = 0;
        sweptFor = 0;
        rest = 1.2;
      }
    } else {
      swept = 0;
      sweptFor = 0;
    }
    if (last && dt > 0) {
      // smoothed velocity: a jittery hand does not read as a fast one
      const k = 1 - Math.exp(-dt / 0.05);
      hand.vx += ((hit.x - last.x) / dt - hand.vx) * k;
      hand.vy += ((hit.y - last.y) / dt - hand.vy) * k;
    }
    last = { x: hit.x, y: hit.y };
    hand.x = hit.x;
    hand.y = hit.y;
    hand.speed = Math.hypot(hand.vx, hand.vy);
    // stillness grows slowly while the hand rests (about a second) and drops at once when it moves
    if (hand.speed < 0.25)
      hand.still = Math.min(1, hand.still + (1 - hand.still) * (1 - Math.exp(-dt / 0.6)));
    else hand.still *= Math.exp(-dt / 0.04);
    since += dt;
    if (hand.speed > 0.35 && since > 0.04) {
      Object.assign(wake[next], { x: hand.x, y: hand.y, vx: hand.vx, vy: hand.vy, age: 0 });
      next = (next + 1) % wake.length;
      since = 0;
    }
    return hand;
  };

  /** Forget everything (a new place, a frozen frame). */
  hand.reset = () => {
    for (const w of wake) Object.assign(w, { x: 0, y: 0, vx: 0, vy: 0, age: 99 });
    hand.x = hand.y = hand.presence = hand.still = hand.circled = 0;
    swept = sweptFor = rest = since = next = 0;
    hand.vx = hand.vy = hand.speed = 0;
    last = null;
  };
  return hand;
}
