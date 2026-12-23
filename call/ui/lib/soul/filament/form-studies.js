/** Alternative embodiments. Shared behavior inputs, materially different bodies.
 * Each rationale is a design hypothesis requiring user evaluation. */
const motion = 'https://hrc2.io/papers/designing-movement';
const animation = 'https://www.frankanollie.com/AnimationNotesFromOllie.html';
const studies = [
  {
    id: 'filament',
    name: 'Filament',
    description: 'A folded chamber woven from light. The established Viventium AI presence.',
    signature: 'Open toroidal body, continuous fibres and event-driven travelling light.',
    rationale:
      'A persistent inner opening preserves identity while the whole body can take readable attitudes.',
    states:
      'Listening opens the chamber; thinking curls it inward; work develops a wide double lobe.',
    sources: [animation, motion],
  },
  {
    id: 'mantle',
    name: 'Mantle',
    description: 'A weightless membrane gathered around an inner space.',
    signature: 'One broad silk-like sheet, folded edges and fine ribs.',
    rationale:
      'Coordinated leading and following surfaces may suggest attention and weight without facial features.',
    states:
      'Listening lifts an edge; reflection forms a low cup; remembering becomes a rising veil.',
    sources: [
      'https://www.animationmentor.com/blog/inside-dailies-at-pixar-expressing-your-opinion-about-changes-in-animation/',
      motion,
    ],
  },
  {
    id: 'murmuration',
    name: 'Murmuration',
    description: 'Many small bodies moving as one mind.',
    signature:
      'A three-dimensional volume of discrete motes; one coherent turn, then a held collective.',
    rationale:
      'A responsive collective may express distributed work while retaining one center of attention.',
    states:
      'Listening turns the whole school; work divides its flow; thought concentrates the volume.',
    sources: [
      'https://blog.playstation.com/2015/06/12/explore-a-lush-and-mysterious-ocean-world-in-giant-squids-abzu/',
      motion,
    ],
  },
  {
    id: 'ink',
    name: 'Living ink',
    description: 'A suspended core and long, organic tendrils.',
    signature: 'Dark liquid center; tapering, branching filaments extending into space.',
    rationale: 'Slow reaching and withdrawal may communicate inquiry with little surface detail.',
    states:
      'Observation extends the tendrils; thought curls them inward; waiting holds one reaching side.',
    sources: ['https://time.com/4677598/arrival-oscar-cinematography/', motion],
  },
  {
    id: 'liquid',
    name: 'Liquid body',
    description: 'One continuous, translucent volume with surface tension.',
    signature: 'Solid soft silhouette, internal depth and broad moving highlights.',
    rationale:
      'Whole-body deformation and settling may convey intent without eyes, limbs or a mechanical shell.',
    states: 'Listening rises; speech pressure expands the skin; rest settles into a low droplet.',
    sources: ['https://www.frankanollie.com/PhysicalAnimation.html', motion],
  },
  {
    id: 'monolith',
    name: 'Tectonic manuscript',
    description: 'Five rigid leaves articulate around one internal spine.',
    signature: 'Overlapping mineral plates, graduated depth and narrow illuminated joints.',
    rationale:
      'Restraint and immediate directional response may suggest competence; too little response may instead feel cold.',
    states:
      'Thinking gathers the leaves; listening opens the joints; observation presents the planes, then holds.',
    sources: [
      'https://time.com/4677598/arrival-oscar-cinematography/',
      'https://www.rogerebert.com/reviews/great-movie-spirited-away-2002',
    ],
  },
  {
    id: 'aperture',
    name: 'Aperture',
    description: 'A layered lens opening onto a luminous inner field.',
    signature: 'Concentric, overlapping membranes with a clear pupil-like cavity.',
    rationale:
      'An opening and directional axis may make attention legible; a camera association must be evaluated.',
    states: 'Listening opens; thought narrows; observing presents a broad shallow lens.',
    sources: [
      'https://machinelearning.apple.com/research/elegnt-expressive-functional-movement',
      motion,
    ],
  },
  {
    id: 'ligature',
    name: 'Living ligature',
    description: 'A single open mark, drawn through space with a fixed inner elbow.',
    signature: 'Planar variable-width stroke; two open ends, an anchored bend and unequal weight.',
    rationale:
      'An economical open gesture may convey attitude through line of action. This is a source-informed proposal, not a tested emotional code.',
    states:
      'Listening lengthens the upper reach; thought gathers the stroke; speech releases it outward. Each gesture settles into a clear held mark.',
    sources: [
      animation,
      motion,
      'https://machinelearning.apple.com/research/elegnt-expressive-functional-movement',
    ],
  },
];
for (const study of studies) {
  Object.freeze(study.sources);
  Object.freeze(study);
}
export const FORM_STUDIES = Object.freeze(studies);
export const FORM_STUDY_BY_ID = Object.freeze(Object.fromEntries(studies.map((s) => [s.id, s])));
export const DEFAULT_FORM = 'filament';
