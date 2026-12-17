import { FORM_STUDIES as ORIGINAL_FORMS } from './form-studies.js';

/** Authored visual hypotheses, selected explicitly in the atlas. Not Core
 * feeling definitions, intent detection, or an automatic routing policy. */
export const LIVING_STUDIES = Object.freeze([
  {
    id: 'soul',
    name: 'Filament / soul',
    form: 'filament',
    activity: 'present',
    meaning: 'A gathered presence. Open threads rise, fold and breathe around a luminous interior.',
    gesture: 'Gathered, spacious, available.',
    colors: [
      [104, 146, 244],
      [90, 218, 192],
      [211, 189, 252],
    ],
    pace: 0.32,
  },
  {
    id: 'water',
    name: 'Resting water',
    form: 'mantle',
    activity: 'resting',
    meaning:
      'Steady and relaxed. A suspended tide holds the last warmth of a sunset; ripples pass through without disturbing its balance.',
    gesture: 'Wide, yielding, unhurried.',
    colors: [
      [99, 164, 224],
      [235, 175, 119],
      [153, 221, 230],
    ],
    pace: 0.18,
  },
  {
    id: 'swarm',
    name: 'Worker murmuration',
    form: 'murmuration',
    activity: 'working',
    meaning:
      'One intelligence, many places. Streams separate to work, exchange light and gather into one collective again. A study for GlassHive workers.',
    gesture: 'Distributed effort, shared direction.',
    colors: [
      [110, 144, 249],
      [73, 220, 197],
      [223, 203, 151],
    ],
    pace: 0.55,
  },
  {
    id: 'anger',
    name: 'Anger / outward storm',
    form: 'ink',
    activity: 'present',
    meaning:
      'Pressure directed outward. Dense ink coils open into broad, hot currents; the center holds while its energy reaches beyond it.',
    gesture: 'Expansive pressure, decisive release.',
    colors: [
      [237, 98, 96],
      [190, 89, 185],
      [249, 183, 127],
    ],
    pace: 0.79,
  },
  {
    id: 'nervous',
    name: 'Nervous / crosscurrents',
    form: 'ink',
    activity: 'present',
    meaning:
      'Energy looking for a direction. Several fine currents negotiate, veer and rejoin, with a continuous pulse underneath.',
    gesture: 'Restless breadth, competing directions.',
    colors: [
      [166, 136, 236],
      [93, 198, 225],
      [234, 191, 129],
    ],
    pace: 0.82,
  },
  {
    id: 'anxious',
    name: 'Anxious / inward storm',
    form: 'ink',
    activity: 'present',
    meaning:
      'Pressure turned inward. A tighter vortex draws threads close around a protected space, keeping its breath even as the current intensifies.',
    gesture: 'Gathering, guarded, inward pressure.',
    colors: [
      [139, 130, 227],
      [83, 143, 183],
      [207, 153, 219],
    ],
    pace: 0.58,
  },
]);
export const STUDY_BY_ID = Object.freeze(
  Object.fromEntries(LIVING_STUDIES.map((s) => [s.id, Object.freeze(s)]))
);
export const DEFAULT_STUDY = 'soul';
export const ATLAS_FORMS = Object.freeze(
  ORIGINAL_FORMS.filter((f) => f.id !== 'ligature').map((f) =>
    Object.freeze({
      ...f,
      ...(f.id === 'filament'
        ? {
            description: 'Open filaments around a luminous interior.',
            signature: 'A rising weave of light with tapered, open ends. No toroidal hole.',
            states:
              'The same particles gather, open and redistribute while retaining their breath.',
            rationale:
              'The user likes Filament as the normal presence but rejected its donut-like structure.',
          }
        : {}),
      ...(f.id === 'mantle'
        ? {
            signature: 'A suspended surface made of fine particle threads and shallow wave layers.',
            rationale:
              'Resting water and ocean sunset are the user’s metaphors for steady and relaxed.',
          }
        : {}),
      ...(f.id === 'murmuration'
        ? {
            rationale:
              'The user identifies Murmuration with the collective work of GlassHive workers.',
          }
        : {}),
      ...(f.id === 'ink'
        ? {
            signature: 'Particle currents can turn outward, cross one another or gather inward.',
            rationale:
              'Anger, nervousness and anxiety are distinct authored ink studies, not one universal agitation effect.',
          }
        : {}),
    })
  )
);
export const ATLAS_FORM_BY_ID = Object.freeze(
  Object.fromEntries(ATLAS_FORMS.map((f) => [f.id, f]))
);
export const REJECTED_FORMS = Object.freeze([
  {
    ...ORIGINAL_FORMS.find((f) => f.id === 'ligature'),
    reason: 'looks cringy... snake / worm = unpleasant experience for interaction',
  },
]);
