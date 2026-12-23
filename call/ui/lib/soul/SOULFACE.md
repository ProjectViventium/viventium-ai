# Make a Soulface

## Use a picture

1. Open **Settings → Personality → Soulface**. Turn Soulface on if needed.
2. Choose **Add art** and pick a PNG, JPEG or WebP. Try a cutout on transparent pixels.
3. Try **Listening** and **Talking**. Both run silently without the microphone. Watch the light
   gather as the face listens and ripple out in time with the reply.
4. Move the pointer over the preview. Try **Love** or **Laugh**, then press again for another take.
   **Stop** returns to the current state. Go back to Conversation to use the same face.

Use art you have permission to use. The limit is 30 MB and 8192 pixels per side.
The app fits a single still image inside a 384-pixel square. Light and motion respond to
attention, voice and feelings. One picture has one expression. The two voice previews work with
both formats. They do not require extra drawings. For a custom renderer, use `frame.hear` for
attention to incoming sound and `frame.speak` for the reply. Let the mouth settle between words.

Select **My art** to replace or remove it. There is one picture for your Mac and its paired iPhones, and
you can add, replace or remove it on any of them. Your Mac keeps a small PNG copy of it. The app does not
send the picture to the model or keep the original file, its name or its metadata. Removing it brings
back the face you had before and leaves your original alone.

## Draw your own expressions

Make a square, transparent PNG, ideally 768 × 768 pixels. Divide it into nine equal squares.
Draw each pose in its own square. Keep the eyes or another landmark in the same place across
poses. Leave a little room around the edges. Omit guide lines and labels from the export.

| Left | Middle | Right |
| --- | --- | --- |
| Rest | Love | Laugh |
| Surprise | Energy | Sad |
| Anger | Stress | Tired |

Save as `friend.soul.png` and choose **Add art** or **Replace art**. The **Art guide** in Settings shows the layout. The ending `.soul.png`
tells the app to use the grid. Each cell needs visible art. A 768-pixel sheet gives each pose
256 pixels per side. The first pose appears in the picker. The shared performance moves into
the corresponding expression, holds it, then returns to rest. Reduce Motion holds the pose.
A sheet supplies poses. For articulated motion or custom timing, use a renderer.

## Study an articulated face

[Brie](bodies/brie.js) is a built-in example. The head, jaw, eyelids, ears, paws and tail
move independently. The wrists and tail tip bend with weighted joints. The back paws stay on
the ground while the hips rise. The shoulders follow the same wag as the tail with a
short delay. These movements share the host clock and pause with the rest of the face. Set
`meta.grounded` when a body animates its own weight shifts and must keep the floor fixed.
For listening, Brie uses the existing call activity and input level. She picks one look
after sustained sound, carries it across short pauses and settles during longer phrases.
The iris turns inside the lids. A shaded crescent appears as the muzzle turns away.
A normal tilt between pairs keeps these glances occasional. Speaking releases the gaze.
Reduce Motion omits the glance. The renderer has no microphone or transcript access.

Brie blends interrupted poses from the last visible frame. The jaw can still follow a
new syllable during that return. Her lip, cheek and chin share a curved edge. A single
mesh draws the solid surfaces before the loose curls. The [coat map](bodies/brie-coat.webp)
is a generated portrait used as a material. The head, ear, chest and leg sections have
their own texture coordinates. Preserve the eye, nose and paw positions in that map
or realign the mesh when you change it. The renderer needs no network or second clock.

Review the face at rest and in motion at both picker and conversation size. Look up
and to each side during the upright greeting. Check for stretched fur, a visible seam
at the jaw or shoulders and floating paws. Check the blink and the first and last
moments of a lick against both backgrounds. A smooth frame rate alone cannot show these defects.

## Add a renderer to the source

The file picker accepts pixels only. A renderer is reviewed source code. This example reuses
Dot and gives it a small, responsive scale change. Start here to test the wiring.

1. Beside `bodies/dot.js`, create `bodies/pulse.js`.

```js
import * as dot from './dot.js';

export const meta = { ...dot.meta, id: 'pulse', name: 'Pulse' };

export function create(THREE) {
  const body = dot.create(THREE);
  return {
    ...body,
    meta,
    update(frame, env) {
      body.update(frame, env);
      const lift = env.reduced ? 0 : 0.05 * frame.breath + 0.08 * frame.speak;
      body.object.scale.setScalar(0.9 + lift);
    },
  };
}
```

2. In [the catalog](bodies/catalog.js), add the following entry before `art`. Use a stable unique
   ID and a short name. Draw the picker icon in an SVG view box of `-24 -24 48 48`.

```js
pulse: {
  name: 'Pulse',
  path: 'M-19 0h9l5-12 8 23 5-11h11',
  load: () => import('./pulse.js'),
},
```

3. Rebuild the local UI. Select **Pulse**. Settings and Conversation use this same entry.
4. For a distribution build, review the new module. Add `"bodies/pulse"` to `SOUL_MODULES`
   in `tools/package/export.py`. The exporter checks each JavaScript file by name.
   Include the reviewed module in the source index or build manifest used for export.
   Run `python3 tests/readiness_test.py` and verify the exported module matches your source.

### How a feeling reaches the face

[call/soul.py](../../../soul.py) names the reaction and its size, 1 to 3. It has two feeds: the marks she writes for her
voice, at the moment that word is played, and what her Feelings committed about your words. The room sends one short
word, `feel:<kind>:<size>`, to every page of yours. Her levels stand on her in the room (`viv.felt`), so a page that opens
later reads them. No text, no cause and no model is involved, and her answer never waits for it.

The page plays it with `feel(kind, size)` in [the expression layer](expression.js). While it plays, her levels move
towards that feeling's own, so a body without a pose for it still shows it in colour and posture. A body has nothing to
wire: draw `expression`, `accent` and `phase` well and it works live. A hard feeling that lasts comes back to the same
`expression` at half strength, its `phase` going round slowly: check that the end of a performance meets its beginning.

### Keep the character alive and the app quiet

- Use the host's Three instance, clock and signals. One scene, one render loop, one preview.
  Let `create(THREE, options)` return `{ meta, object, uniforms, update, dispose }` or a promise
  of that object. The host owns `uniforms.uFade.value`. Release resources in `dispose()`.
- Read [the shared frame](expression.js) in `update(frame, env)`. Use `expression`, `phase`,
  `accent`, `variant` and `inflection`. Pick the acting once per performance. Let one part lead
  and another catch up. Hold an easy-to-read silhouette. A pause can carry the joke.
- Use the real signals. `speak` measures output and `hear` measures input. Use `env.hand` for
  local pointer interaction. Keep text, files, microphones and new network calls out of the
  renderer. The preview must leave actual feeling levels alone.
- Declare only the abilities you draw in `meta.can`. See [the contract](bodies/common.js).
  Use `heart: 'morph'` when your art expresses Love itself or `heart: 'layer'` to borrow the shared
  heart. The host already draws Workers.
- Keep both themes legible. Honor `env.reduced`, quiet states and hidden windows. Reuse geometry,
  materials and textures. Aim for smooth voice and gestures at 60 fps and quiet motion at 30.
- Bundle only assets cleared for distribution. Keep local art, source files from users, private
  references and captures out of version control.

### Check it

From the development root run `node --test tests/soul_choice.mjs tests/soul_signals.mjs`,
`python3 tests/soul_page_test.py` (a conversation with stand-ins, both pages) and
`python3 tests/settings_page_test.py` with the UI and test dependencies installed.
Check all eight reactions twice, Stop, speech, silence, pointer, keyboard selection, both themes,
Reduce Motion, reload, rapid switching and a second tab. Check a broken input, recovery, and
switching Soulface off. Review the actual app at the smallest size you support.
