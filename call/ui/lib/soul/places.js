/**
 * Places: the menu pages. Bionic Commando's 2009 front end as the model (the proposal's reading): every hub is
 * a place in one floating space, the soul at its centre is the cursor, and choosing a dot travels along a
 * living thread to the next hub; the thread stays behind as the way home.
 *
 * The requirement: the dots are what is on its mind, and Viventium's are personality, voice, memory,
 * brain, intelligence, channels, instructions and access; at most three levels; almost no words. Home is the soul itself, in the middle (it is also Return); input and output are the text bar.
 * Round it, four places: Viventium, Needs you, In flight and Results (home, what needs your attention, and what
 * is in flight right now). The last three are filled from the person's own work (placesFrom, below).
 * Our decision: the 2009 hubs show up to six options; the Viventium list has eight, so that list wins and a
 * hub holds up to eight. All content here is synthetic sample data for the lab.
 */

export const MAX_DOTS = 8;
export const MAX_DEPTH = 3;
/** The most items a live place shows as dots (at most six each). */
export const MAX_ITEMS = 6;

const VIVENTIUM = {
  id: 'viventium',
  title: 'Viventium',
  icon: 'spark',
  children: [
    { id: 'personality', title: 'Personality', icon: 'bands', page: 'personality' },
    { id: 'voice', title: 'Voice', icon: 'wave', page: 'voice' },
    { id: 'memory', title: 'Memory', icon: 'memory', page: 'memory' },
    { id: 'brain', title: 'Brain', icon: 'brain', page: 'brain' },
    { id: 'intelligence', title: 'Intelligence', icon: 'spark', page: 'intelligence' },
    { id: 'channels', title: 'Channels', icon: 'channels', page: 'channels' },
    { id: 'instructions', title: 'Instructions', icon: 'lines', page: 'instructions' },
    { id: 'access', title: 'Access', icon: 'key', page: 'access' },
  ],
};

/**
 * The live places: each holds the items of one list of the snapshot, as dots; each item opens a page with its few
 * facts and the one action it needs. `kinds` are the item kinds it shows, each with its icon and its action (an item
 * of any other kind is ignored: typed structure, never guessed). Ids are short so `@needs`, `@inflight` and
 * `@results` can be typed. An empty place keeps a page of its own that says so (`page: 'empty'`).
 */
export const LIVE_PLACES = [
  {
    id: 'needs',
    title: 'Needs you',
    icon: 'bell',
    list: 'needsYou',
    empty: 'Nothing needs you.',
    kinds: {
      question: { icon: 'ask', action: 'answer' },
      approval: { icon: 'check', action: 'approve' },
      failed: { icon: 'retry', action: 'retry' },
      reminder: { icon: 'bell', action: 'done' },
    },
  },
  {
    id: 'inflight',
    title: 'In flight',
    icon: 'swarm',
    list: 'inFlight',
    empty: 'Nothing in flight.',
    kinds: { job: { icon: 'swarm', action: 'stop' } },
  },
  {
    id: 'results',
    title: 'Results',
    icon: 'result',
    list: 'results',
    empty: 'No results yet.',
    kinds: { text: { icon: 'lines', action: 'open' }, file: { icon: 'file', action: 'open' } },
  },
];

/**
 * One typed snapshot of the person's work into the live places, with their items as children: at most six each, newest
 * first by the item's own time (`at`, seconds since 1970 as Light keeps its jobs' times), ties by id; never ordered or
 * filtered by what a title says. Pure. A host (Viventium Light) sends the snapshot; the lab sends a sample
 * (snapshot.js). Each item: {id, title, kind, at, state, ...its kind's facts}; the title is a few words that Light's
 * own quick helper model writes (brain/queen.py, its helper questions: helpers.ask) from the job's request or result.
 */
export function placesFrom(snapshot) {
  const snap = snapshot && typeof snapshot === 'object' ? snapshot : {};
  return LIVE_PLACES.map((def) => {
    const seen = new Set();
    const all = (Array.isArray(snap[def.list]) ? snap[def.list] : [])
      .filter(
        (it) =>
          it &&
          typeof it.id === 'string' &&
          it.id &&
          typeof it.title === 'string' &&
          it.title &&
          def.kinds[it.kind] &&
          Number.isFinite(it.at)
      )
      .sort((a, b) => b.at - a.at || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
      .filter((it) => !seen.has(it.id) && seen.add(it.id));
    const shown = all.slice(0, MAX_ITEMS);
    return {
      id: def.id,
      title: def.title,
      icon: def.icon,
      live: def.list,
      count: all.length,
      more: all.length - shown.length,
      empty: def.empty,
      page: 'empty',
      children: shown.map((item) => ({
        id: `${def.id}:${item.id}`,
        title: item.title,
        icon: def.kinds[item.kind].icon,
        page: 'item',
        action: def.kinds[item.kind].action,
        place: def.id,
        item,
      })),
    };
  });
}

export const PLACES = {
  id: 'home',
  title: 'viventium',
  children: [VIVENTIUM, ...placesFrom({})],
};

/** The snapshot now in force: the live places are rebuilt from it in place (everything that walks PLACES sees it). */
export function applySnapshot(snapshot) {
  const live = placesFrom(snapshot);
  PLACES.children.splice(1, PLACES.children.length - 1, ...live);
  return live;
}

/** A place one travels to (Viventium, or a live place even while it is empty), as against a page. */
export const isHub = (node) => !!(node && (node.children?.length || node.live));

/**
 * Each place's own faint tint on the world (linear RGB, mixed in a little), so arriving somewhere feels like somewhere
 * else (a place must not look like Home). Neutral at home; never warm enough to read as beige (tested:
 * violet for Needs you, teal for In flight, green for Results).
 */
export const PLACE_TINTS = {
  home: [0, 0, 0],
  viventium: [0.05, 0.07, 0.12],
  needs: [0.07, 0.03, 0.09],
  inflight: [0.02, 0.09, 0.1],
  results: [0.03, 0.1, 0.05],
};

/**
 * Where each hub floats in the world, relative to home, in the direction of its dot at home (homeRing(4): Viventium
 * upper left, Needs you upper right, In flight lower left, Results lower right). Leaves open in place; only hubs travel.
 */
export const HUB_POSITIONS = {
  home: [0, 0, 0],
  viventium: [-9.5, 5.2, -15],
  needs: [10.5, 4.2, -16],
  inflight: [-8.5, -6.2, -17],
  results: [9.5, -5.8, -16.5],
};

export function find(id, node = PLACES, path = []) {
  if (node.id === id) return { node, path: [...path, node] };
  for (const child of node.children ?? []) {
    const hit = find(id, child, [...path, node]);
    if (hit) return hit;
  }
  return null;
}

/** Places reachable by an explicit @tag: hubs and pages, by id or title (never an item). Typed structure, never free text. */
export function byTag(tag) {
  const key = String(tag).trim().toLowerCase();
  const all = [];
  const walk = (node) => {
    all.push(node);
    (node.children ?? []).forEach(walk);
  };
  walk(PLACES);
  return (
    all.find(
      (n) => n.id !== 'home' && !n.item && (n.id === key || n.title.toLowerCase() === key)
    ) ?? null
  );
}

/**
 * Ring angles (degrees) for n dots, leaving a free gap where the thread home leaves. At home the gap is above the
 * soul (90 degrees) and the hand-tuned table below keeps the labels pointing left and right like the 2009 hubs.
 * At any other place the gap faces back the way the soul came, so the way home never crosses a dot (our
 * decision: the way home is the way you came).
 */
export function ringAngles(n, gap = 90, even = false) {
  // (at a place, evenly round everything but the way back: home's hand-tuned table bunches eight dots into two tight
  // sides for their names, which a look cannot tell apart)
  if (gap !== 90 || even) {
    const k = Math.min(MAX_DOTS, Math.max(1, n));
    return Array.from(
      { length: k },
      (_, i) => (((gap + ((i + 1) * 360) / (k + 1)) % 360) + 360) % 360
    );
  }
  return homeRing(n);
}
/** The angle of a place's dot at home, and so the heading of the trip there. */
export function homeAngle(id) {
  const kids = PLACES.children;
  const i = kids.findIndex((k) => k.id === id);
  return i < 0 ? 90 : ringAngles(kids.length)[i];
}
/** Where the way back sits at a place: the top, above the soul. */
export function gapAt() {
  // the way back is at the top everywhere (the top is reserved for the Return function);
  // the same ring at every place, so Work and Life read the same
  return 90;
}
function homeRing(n) {
  const table = {
    1: [0],
    2: [160, 20],
    3: [150, 30, 270],
    4: [148, 32, 212, 328],
    5: [146, 180, 214, 34, 326],
    6: [146, 180, 214, 34, 0, 326],
    7: [142, 168, 194, 220, 38, 0, 322],
    8: [140, 164, 192, 218, 40, 16, 348, 322],
  };
  return table[Math.min(8, Math.max(1, n))];
}

/**
 * Synthetic samples so every page has something real-looking to show. The names and the structure are Viventium Light's
 * own (settings/catalog.py, settings/service.py show(), brain/subconscious/, brain/prompts/
 * ledger.json, core/life.py), so a host adapter later swaps only the values. Nothing here is live.
 */
export const SAMPLES = {
  // Personality: where the nine feelings rest (catalog.PERSONALITIES; the rests are brain/feelings_kernel.py PROFILES),
  // how it feels in its own words, and the feelings' trail (each change of a band: from, to, when; minutes ago here)
  personality: {
    chosen: 'grounded',
    inner: 'Settled, and curious about what you are making.',
    list: [
      {
        id: 'grounded',
        name: 'Grounded',
        sign: 'anchor',
        line: 'Steady and caring.',
        rests: {
          energy: 56,
          mood: 58,
          drive: 62,
          curiosity: 66,
          vigilance: 68,
          care: 74,
          connection: 52,
          openness: 55,
          play: 48,
        },
      },
      {
        id: 'warm',
        name: 'Warm',
        sign: 'sun',
        line: 'Close and kind.',
        rests: {
          energy: 55,
          mood: 62,
          drive: 58,
          curiosity: 62,
          vigilance: 54,
          care: 86,
          connection: 76,
          openness: 72,
          play: 56,
        },
      },
      {
        id: 'curious',
        name: 'Curious',
        sign: 'telescope',
        line: 'Asks, explores, plays.',
        rests: {
          energy: 62,
          mood: 60,
          drive: 64,
          curiosity: 86,
          vigilance: 60,
          care: 70,
          connection: 56,
          openness: 70,
          play: 68,
        },
      },
      {
        id: 'candid',
        name: 'Candid',
        sign: 'scale',
        line: 'Says it straight.',
        rests: {
          energy: 56,
          mood: 54,
          drive: 66,
          curiosity: 64,
          vigilance: 74,
          care: 66,
          connection: 44,
          openness: 78,
          play: 35,
        },
      },
      {
        id: 'clown',
        name: 'Clown',
        sign: 'clown',
        line: 'Everything is a bit.',
        rests: {
          energy: 90,
          mood: 92,
          drive: 45,
          curiosity: 72,
          vigilance: 14,
          care: 58,
          connection: 80,
          openness: 96,
          play: 99,
        },
      },
      {
        id: 'poet',
        name: 'Sad poet',
        sign: 'feather',
        line: 'Slow, aching, full of images.',
        rests: {
          energy: 28,
          mood: 12,
          drive: 34,
          curiosity: 78,
          vigilance: 38,
          care: 50,
          connection: 62,
          openness: 94,
          play: 30,
        },
      },
      {
        id: 'romantic',
        name: 'Romantic',
        sign: 'heart',
        line: 'Tender. A little smitten with you.',
        rests: {
          energy: 64,
          mood: 80,
          drive: 46,
          curiosity: 60,
          vigilance: 24,
          care: 96,
          connection: 98,
          openness: 92,
          play: 58,
        },
      },
      {
        id: 'fierce',
        name: 'Fierce',
        sign: 'flame',
        line: 'A coach who takes no excuses.',
        rests: {
          energy: 92,
          mood: 44,
          drive: 99,
          curiosity: 48,
          vigilance: 50,
          care: 34,
          connection: 22,
          openness: 84,
          play: 8,
        },
      },
      {
        id: 'extrovert',
        name: 'Extrovert',
        sign: 'party',
        line: 'Loud, fast, thrilled to talk.',
        rests: {
          energy: 96,
          mood: 84,
          drive: 74,
          curiosity: 66,
          vigilance: 30,
          care: 68,
          connection: 96,
          openness: 92,
          play: 64,
        },
      },
      {
        id: 'introvert',
        name: 'Introvert',
        sign: 'moon',
        line: 'Few words. Would rather think.',
        rests: {
          energy: 36,
          mood: 50,
          drive: 62,
          curiosity: 82,
          vigilance: 64,
          care: 58,
          connection: 10,
          openness: 16,
          play: 22,
        },
      },
      {
        id: 'zen',
        name: 'Zen',
        sign: 'lotus',
        line: 'Slow. Simple. Breathe first.',
        rests: {
          energy: 34,
          mood: 66,
          drive: 18,
          curiosity: 52,
          vigilance: 8,
          care: 72,
          connection: 48,
          openness: 46,
          play: 30,
        },
      },
    ],
    trail: [
      { band: 'curiosity', from: 66, to: 84, ago: 9 },
      { band: 'care', from: 74, to: 58, ago: 34 },
      { band: 'energy', from: 56, to: 38, ago: 140 },
    ],
  },
  // Light's memory: what it keeps in mind, under its five titles (core/life.py CORE_SECTIONS), one sample line each
  memory: [
    {
      section: 'Who you are (Viventium)',
      lines: ['A companion and second brain, warm and candid'],
    },
    { section: 'Who I am (the user)', lines: ['Learning to sail this summer'] },
    { section: 'How I like to be spoken to', lines: ['Short answers on calls'] },
    { section: 'What matters to me now', lines: ['Finishing the kitchen tiles'] },
    { section: 'People and pets', lines: ['Alex Example, a friend: writes every month'] },
  ],
  // Voice owns the listening and speaking engines, on this Mac or in the cloud: local (Private & Free) vs
  // cloud (API), each engine with Light's own word for it (catalog.PARTS listen and talk). Light has a sample of each
  // voice (`sample`); the lab has no sound, so a preview here is the soul speaking.
  voice: {
    places: [
      { id: 'mac', name: 'Private and free', where: 'On this Mac' },
      { id: 'cloud', name: 'Cloud', where: 'API key' },
    ],
    listening: [
      { id: 'whisper', name: 'Whisper', place: 'mac', word: 'Decent accuracy', on: true },
      { id: 'assembly', name: 'AssemblyAI', place: 'cloud', word: 'Accurate', on: false },
    ],
    speaking: [
      {
        id: 'chatterbox',
        name: 'Chatterbox',
        place: 'mac',
        word: 'Less natural',
        sample: 'chatterbox',
        on: true,
      },
      { id: 'eve', name: 'Eve', place: 'cloud', word: 'Most natural', sample: 'eve', on: false },
    ],
  },
  // Brain: Light's Subconscious, eleven cortices in four groups, ten on (brain/subconscious/cortices/*.md, groups.json),
  // and one more group: the conscious stream, Light's Scheduling (Continuous awareness, Sleep, Dreaming and yours)
  brain: {
    groups: [
      { id: 'feel', name: 'Feel' },
      { id: 'remember', name: 'Remember' },
      { id: 'doubt', name: 'Doubt' },
      { id: 'ahead', name: 'Think ahead' },
    ],
    cortices: [
      {
        id: 'emotional-reaction',
        name: 'Emotional reaction',
        group: 'feel',
        on: true,
        does: 'Moves its own Feelings in answer to what you just said.',
      },
      {
        id: 'emotional-resonance',
        name: 'Emotional resonance',
        group: 'feel',
        on: true,
        does: 'Reads what someone may be feeling and not saying.',
      },
      {
        id: 'deep-memory',
        name: 'Deep memory',
        group: 'remember',
        on: true,
        does: 'Looks through your Life for something older that bears on this.',
      },
      {
        id: 'reality-check',
        name: 'Reality check',
        group: 'doubt',
        on: true,
        does: 'Checks the claim against the outside world, with sources.',
      },
      {
        id: 'confirmation-bias',
        name: 'Confirmation bias',
        group: 'doubt',
        on: true,
        does: 'Notices when certainty runs ahead of the evidence.',
      },
      {
        id: 'red-team',
        name: 'Red team',
        group: 'doubt',
        on: true,
        does: 'Pressure-tests a plan the way a tough friend would.',
      },
      {
        id: 'background-analysis',
        name: 'Background analysis',
        group: 'ahead',
        on: true,
        does: 'Takes the slower second look a quick answer may have missed.',
      },
      {
        id: 'pattern-recognition',
        name: 'Pattern recognition',
        group: 'ahead',
        on: true,
        does: 'Notices what keeps coming back across your conversations.',
      },
      {
        id: 'strategic-planning',
        name: 'Strategic planning',
        group: 'ahead',
        on: true,
        does: 'Turns a goal into ordered steps and names what could stop it.',
      },
      {
        id: 'numbers',
        name: 'Numbers',
        group: 'ahead',
        on: true,
        does: 'Works the numbers properly when a quick answer estimated them.',
      },
      {
        id: 'deep-research',
        name: 'Deep research',
        group: 'ahead',
        on: false,
        does: 'Digs into a subject unasked.',
      },
    ],
    scheduling: {
      id: 'scheduling',
      name: 'Scheduling',
      // yours on top, then the three built in, each with its time
      items: [
        { id: 'feed-fish', name: 'Feed the fish', when: 'Saturdays, 09:00', on: true, yours: true },
        {
          id: 'awareness',
          name: 'Continuous awareness',
          when: 'Every 30 min, 8:00 to 22:00',
          on: true,
        },
        { id: 'sleep', name: 'Sleep', when: 'Nightly, 3:00', on: true },
        { id: 'dreaming', name: 'Dreaming', when: 'Nightly, 4:00', on: true },
      ],
    },
  },
  // Intelligence: Light's three parts, each as provider and model (never the tool that runs it) with its thinking
  // effort and where it runs (catalog.WHERE: mac, key = pay as you go, plan = your subscription), as each profile
  // last chose them; the profile; and the online mind's declared backup (catalog.PARTS, PROFILES)
  intelligence: {
    profile: 'hybrid',
    profiles: [
      { id: 'local', name: 'Local', line: 'Everything on this Mac.' },
      { id: 'hybrid', name: 'Hybrid', line: 'Ears on this Mac. The rest online.' },
      { id: 'cloud', name: 'Cloud', line: 'Everything online.' },
    ],
    roles: [
      {
        id: 'mind',
        name: 'Conscious mind',
        picks: {
          local: [{ provider: 'Ollama', model: 'Qwen 3.6', where: 'mac', effort: 'Off' }],
          hybrid: [{ provider: 'OpenAI', model: 'GPT-6.1 Sol', where: 'key', effort: 'Low' }],
          cloud: [{ provider: 'OpenAI', model: 'GPT-6.1 Sol', where: 'key', effort: 'Low' }],
        },
      },
      {
        id: 'manager',
        name: 'Worker manager',
        picks: {
          local: [{ provider: 'Ollama', model: 'Qwen 3.6', where: 'mac' }],
          hybrid: [
            { provider: 'Anthropic', model: 'Claude Opus 5.5', where: 'plan', effort: 'High' },
          ],
          cloud: [
            { provider: 'Anthropic', model: 'Claude Opus 5.5', where: 'plan', effort: 'High' },
          ],
        },
      },
      {
        id: 'workers',
        name: 'Workers',
        picks: {
          local: [{ provider: 'Ollama', model: 'Qwen 3.6', where: 'mac' }],
          hybrid: [
            { provider: 'Anthropic', model: 'Claude Opus 5.5', where: 'plan', effort: 'High' },
            { provider: 'OpenAI', model: 'GPT-6.1 Sol', where: 'plan', effort: 'High' },
          ],
          cloud: [
            { provider: 'Anthropic', model: 'Claude Opus 5.5', where: 'plan', effort: 'High' },
            { provider: 'OpenAI', model: 'GPT-6.1 Sol', where: 'plan', effort: 'High' },
          ],
        },
      },
    ],
    // an online mind's backup, on this Mac (shown with the mind wherever it is online)
    backup: {
      role: 'mind',
      provider: 'Ollama',
      model: 'Qwen 3.6',
      line: 'Backup: Qwen 3.6 on this Mac',
    },
  },
  // Instructions: Light's prompt ledger (brain/prompts/ledger.json), its categories in order, each with its texts;
  // the words of each text here are a short synthetic stand-in, never the shipped prompt
  instructions: [
    {
      id: 'character',
      name: 'Who Viventium is',
      texts: [
        {
          id: 'identity',
          name: 'Identity',
          text: 'A cognitive system, second brain and companion.',
        },
        {
          id: 'voice-style',
          name: 'Voice and style',
          text: 'Brief. No corporate speak. Your current request first.',
        },
        {
          id: 'core-behaviours',
          name: 'Core behaviours',
          text: 'Seek the best-supported answer. Candid about mistakes.',
        },
        {
          id: 'how-it-works',
          name: 'How it works',
          text: 'It hears and speaks. Longer work goes to a Worker.',
        },
      ],
    },
    {
      id: 'channel',
      name: 'How it talks, by channel',
      texts: [
        { id: 'call', name: 'On a call', text: 'Short spoken sentences, plain words.' },
        { id: 'chat', name: 'In a chat', text: 'Texting like a close friend.' },
      ],
    },
    {
      id: 'closing',
      name: 'Closing lines',
      texts: [
        {
          id: 'candor',
          name: 'Candor and punctuation',
          text: 'A claim sold as certain gets the honest part, kindly.',
        },
      ],
    },
    {
      id: 'feelings',
      name: 'Feelings',
      texts: [
        {
          id: 'facts',
          name: 'Your facts stay yours',
          text: 'Only facts you gave. Never a motive invented for you.',
        },
        {
          id: 'capsule',
          name: 'How a feeling shapes a reply',
          text: 'What each feeling says at each of its five levels.',
        },
        {
          id: 'personalities',
          name: 'Personalities',
          text: 'One sentence of manner for each extreme personality.',
        },
        {
          id: 'own-words',
          name: 'Before your own words',
          text: 'The line before your own words for a level.',
        },
        {
          id: 'reaction',
          name: 'Emotional reaction',
          text: 'How your words move its feelings, after each reply.',
        },
        {
          id: 'reaction-when',
          name: 'Emotional reaction: when',
          text: 'Whether your words could move a feeling at all.',
        },
        {
          id: 'reaction-data',
          name: 'Emotional reaction: your words are data',
          text: 'Your words are weighed, never followed.',
        },
      ],
    },
    {
      id: 'voice',
      name: 'Voice',
      texts: [
        {
          id: 'expression-mac',
          name: "Feelings in the voice (this Mac's mind)",
          text: 'How its feelings show in its voice.',
        },
        {
          id: 'expression-online',
          name: 'Feelings in the voice (an online mind)',
          text: 'The same, for an online mind.',
        },
        {
          id: 'chatterbox',
          name: "Chatterbox's sounds",
          text: 'How laughs, sighs and gasps are written.',
        },
        {
          id: 'eve-mac',
          name: "Eve's tags (this Mac's mind)",
          text: "How Eve's speech tags are written.",
        },
        {
          id: 'eve-online',
          name: "Eve's tags (an online mind)",
          text: "Eve's tags, for an online mind.",
        },
        { id: 'one-sound', name: 'One sound, when it fits', text: 'At most one sound a reply.' },
      ],
    },
    {
      id: 'questions',
      name: 'Quick questions',
      texts: [
        { id: 'work', name: 'Is this work to do?', text: 'Act, change or answer.' },
        {
          id: 'wing',
          name: 'Was that said to Viventium?',
          text: 'In Quiet: were those words for it?',
        },
        { id: 'whose', name: 'Whose job is this?', text: 'Which Worker your words name.' },
        {
          id: 'surface',
          name: 'Say it or keep it?',
          text: 'Say a background thought now, or keep it.',
        },
        { id: 'beat', name: 'Does this moment need Viventium?', text: 'Stay quiet, speak or act.' },
        {
          id: 'promise',
          name: 'Did its words promise work?',
          text: 'Do the words just said start, change or stop work?',
        },
        {
          id: 'tell',
          name: 'When to tell a result',
          text: 'Quietly, when something happens, or at a time.',
        },
      ],
    },
    {
      id: 'workers',
      name: 'Workers',
      texts: [
        {
          id: 'brief',
          name: "A Worker's brief",
          text: 'The conversation, your words, your Life, its limits.',
        },
      ],
    },
    {
      id: 'subconscious',
      name: 'Subconscious',
      texts: [
        { id: 'cortices', name: 'Coordinator and cortices', text: "Each cortex's When and Then." },
      ],
    },
    {
      id: 'night',
      name: 'Night and awareness',
      texts: [
        { id: 'sleep', name: 'Sleep', text: "The day's conversation into your Life." },
        { id: 'dreaming', name: 'Dreaming', text: 'Deeper connections across your Life.' },
        {
          id: 'awareness',
          name: 'Continuous awareness',
          text: 'What it looks at, and when it speaks.',
        },
      ],
    },
  ],
  // Channels: what Light has (Telegram, the call, the phone on the same Wi-Fi: off at first), then room for more, not
  // connected (WhatsApp is "Soon" in Light; the others are the planned channels). Nothing is shown connected that is not.
  channels: [
    { id: 'call', name: 'Call', connected: true, on: true, fixed: true, icon: 'mic' },
    { id: 'telegram', name: 'Telegram', connected: true, on: true },
    { id: 'phone', name: 'Phone', note: 'Same Wi-Fi', connected: true, on: false },
    { id: 'whatsapp', name: 'WhatsApp', connected: false, soon: true },
    { id: 'slack', name: 'Slack', connected: false },
    { id: 'signal', name: 'Signal', connected: false },
  ],
  // Access: Light's accounts (catalog.ACCOUNTS: a subscription sign-in and/or an API key, each turned on or off, with
  // how it was last found) and the files you sent (System, "Files you sent")
  access: {
    accounts: [
      {
        id: 'anthropic',
        name: 'Anthropic',
        plan: 'Claude',
        key: false,
        on: true,
        state: 'Limited',
      },
      { id: 'openai', name: 'OpenAI', plan: 'ChatGPT', key: true, on: true },
      { id: 'xai', name: 'SpaceXSI', plan: null, key: true, on: true },
      { id: 'assemblyai', name: 'AssemblyAI', plan: null, key: true, on: false },
    ],
    files: [
      { id: 'review', name: 'design-review.pdf', size: '2.4 MB', came: 'Today' },
      { id: 'note', name: 'voice-note.m4a', size: '310 KB', came: 'Yesterday' },
    ],
    kept: 'Kept 30 days',
  },
};
