// Juno, the robot companion on the Walk with me screen: her words. A rule-based engine (no AI model, no internet).
// Juno only TALKS. She never alerts anyone: the timer, the code words and the buttons do that (see docs/WALK_WITH_ME.md).
// She is honest (a computer program, not a person), stays calm, asks one easy question at a time, and remembers what
// the person said. Everything she says lives in the arrays below, so a person can edit it. The text is read aloud by
// speech synthesis: no emoji, no symbols, short sentences.

export type Mood = 'calm' | 'worried';
/** What the screen should offer next. */
export type CompanionAction = 'help' | 'breathe' | 'end' | null;
type Pending = 'meal' | 'meal-what' | 'name' | 'breathe' | 'keep' | 'open' | 'yn' | 'none';

/** Everything Juno remembers. Plain data: the screen keeps it and passes it back. */
export interface CompanionState {
  name: string | null;
  facts: Record<string, string>;
  hour: number;
  pending: Pending;
  queue: string[];
  next: Record<string, number>;
  said: string[];
  jokes: number;
  seattle: number;
  shorts: number;
  quiet: number;
  muted: boolean;
  mood: Mood;
  turns: number;
  breatheOffered: boolean;
  helpTold: boolean;
  reminded: boolean;
  recalled: boolean;
  /** Calm messages in a row since the person was last worried. */
  calmTurns: number;
  /** The topic she asked about last, and the topics she already followed up. */
  lastTopic: string;
  followed: string[];
}

export interface Reply { text: string; state: CompanionState; mood: Mood; action: CompanionAction; chips: string[] }
export interface StartOptions { hour: number; name?: string | null; rng?: () => number }

// ---------- her words ----------

const TOPICS: { id: string; qs: string[] }[] = [
  { id: 'day', qs: ['How has your day been so far?', 'What was the best part of your day?', 'Did anything make you smile today?', 'Is it a busy day, or a slow one?'] },
  { id: 'music', qs: ['What do you like to listen to when you walk?', 'Do you have a song you could play on repeat?', 'If you could see any band live, who would it be?', 'What song always cheers you up?'] },
  { id: 'weather', qs: ['How is the weather where you are?', 'Do you like the rain? This is Seattle, after all.', 'What is your favorite kind of weather?', 'Do you have a favorite season?'] },
  { id: 'plans', qs: ['What will you do when you get there?', 'Do you have any plans for tonight?', 'Is there something you are looking forward to this week?', 'What is the first thing you will do when you get home?'] },
  { id: 'people', qs: ['Who is someone that makes you laugh?', 'Do you have a best friend? What are they like?', 'Who did you talk to today?', 'Do you have a big family or a small one?'] },
  { id: 'pets', qs: ['Do you have a pet, or would you like one?', 'If you could have any animal as a pet, which one would you pick?', 'Do you like dogs or cats more?'] },
  { id: 'hobbies', qs: ['What do you like to do for fun?', 'Is there something you are learning right now?', 'What is something you are really good at?', 'Do you like to cook, draw, play games, or something else?'] },
  { id: 'place', qs: ['What is your favorite place in Seattle?', 'If you could travel anywhere tomorrow, where would you go?', 'What is the best view you have ever seen?'] },
  { id: 'shows', qs: ['Are you watching any good shows right now?', 'What is a movie you could watch again and again?', 'Do you like to read? What was the last book you enjoyed?'] },
  { id: 'memory', qs: ['What is a happy memory that makes you smile?', 'What was your favorite thing to do as a kid?', 'Who taught you something you still remember?'] },
  { id: 'good', qs: ['Can you tell me one good thing that happened today?', 'What is something small that you are thankful for?', 'What made you feel proud this week?'] },
];

const POSITIVE = [
  'That sounds lovely.', 'Nice, I like that.', 'That sounds really good.', 'I am glad to hear that.', 'That is great.', 'Oh, that is nice.',
  'That makes me happy to hear.', 'How wonderful.', 'That sounds like a good time.', 'That is a lovely thing.', 'Good for you.', 'I like the sound of that.',
  'That sounds like a good one.', 'What a nice thing to say.',
];
const NEUTRAL = [
  'I see.', 'Okay, thanks for telling me.', 'That makes sense.', 'Got it.', 'Mm hm, I hear you.', 'Thanks for sharing that.', 'Ah, I understand.',
  'That is good to know.', 'Interesting.', 'I can picture that.', 'Fair enough.', 'Alright.', 'Sure, that makes sense.', 'Okay, noted.',
  'I like learning about you.', 'Thanks, that helps me know you.', 'Mm, I understand.', 'Right, I follow you.', 'That is a good answer.', 'Okay, I hear you.',
];
const NEGATIVE = [
  'I am sorry it has been like that.', 'That sounds tiring. I am here with you.', 'Thanks for telling me. That sounds hard.', 'That is okay. Some days are like that.',
  'I hear you. That is a lot.', 'It is okay to feel that way.', 'I am glad you told me.', 'That sounds rough. You are doing fine.',
];
const ECHO = ['{x}. That sounds good.', 'Oh, {x}. Nice choice.', '{x}, I like that.', 'Ah, {x}. That sounds tasty.'];
const ECHO_ANY = ['Oh, {x}. Tell me more.', '{x}, that sounds interesting.', 'Ah, {x}. I like that.'];
const JOKES = [
  'Why did the robot go on vacation? It needed to recharge.',
  'What do you call a sleeping bull? A bulldozer.',
  'Why did the scarecrow win a prize? He was outstanding in his field.',
  'What do you call a fish with no eyes? A fsh.',
  'Why do bees have sticky hair? They use honeycombs.',
  'What did the ocean say to the beach? Nothing, it just waved.',
];
const SEATTLE = [
  'Did you know the Space Needle was built for the 1962 World Fair?',
  'Did you know the first Starbucks opened near Pike Place Market in 1971?',
  'Did you know Seattle is called the Emerald City because of its green trees?',
  'Did you know Pike Place Market is one of the oldest public markets in the United States?',
  'Did you know Seattle sits between Puget Sound and Lake Washington?',
  'Did you know the Seattle Great Wheel stands over Elliott Bay?',
];

/** When she follows an answer up, one question for the topic that was just asked. */
const FOLLOW: Record<string, string> = {
  day: 'What was the hardest part of it?', music: 'Is there a song you could listen to all day?', weather: 'Do you have the right clothes for it?',
  plans: 'Are you looking forward to it?', people: 'What do the two of you like to do together?', pets: 'What is it like?',
  hobbies: 'How did you get started with that?', place: 'What do you love most about it?', shows: 'What is it about?',
  memory: 'What made it so special?', good: 'What made it so good?',
};
/** Words that show a topic was already covered, so she does not ask about it again. */
const COVERED: [string, RegExp][] = [
  ['pets', /\b(dog|cat|puppy|kitten|pet|hamster|parrot|bunny)\b/], ['music', /\b(music|song|songs|band|jazz|rock|playlist|guitar|piano)\b/],
  ['weather', /\b(rain|rainy|sunny|snow|cold|warm|windy|cloudy|weather|drizzle)\b/], ['shows', /\b(movie|movies|show|series|book|books|novel)\b/],
  ['people', /\b(sister|brother|mom|mother|dad|father|friend|friends|family|wife|husband|partner|kids|son|daughter)\b/],
  ['hobbies', /\b(hiking|cooking|drawing|gaming|games|knitting|running|biking|painting|gardening)\b/], ['plans', /\b(tonight|tomorrow|weekend)\b/],
];
const CALMING = ['Good, you are doing really well.', 'That is great. Keep breathing slowly.', 'Nice. You are safe in this moment, and I am right here.'];
const GROUND = ['Can you tell me something you can hear right now?', 'What is one thing you can feel, like your feet on the ground?', 'Can you name one thing you can smell?'];

const SAFE_DANGER = [
  'I am here with you. If you are in danger, call 911 now or tap the red Help button. I cannot call for you. Tell me when you are safe.',
  'Stay with me. If you feel in danger, call 911 now or tap the red Help button. I am still here. Tell me when you are safe.',
];
const SELF_HARM = 'I am really glad you told me. You deserve support right now. In the United States you can call or text 988 any time. If you are in danger, call 911.';

// ---------- small helpers ----------

const clone = (s: CompanionState): CompanionState => JSON.parse(JSON.stringify(s)) as CompanionState;
const norm = (t: string) => t.toLowerCase().replace(/[‘’]/g, "'").replace(/[^a-z0-9' ]+/g, ' ').replace(/\s+/g, ' ').trim();
const pick = <T,>(list: T[], rng: () => number): T => list[Math.min(list.length - 1, Math.floor(rng() * list.length))];
/** A Fisher-Yates shuffle: the same random numbers give the same order on every browser (a random sort does not). */
function shuffle<T>(list: T[], rng: () => number): T[] {
  const a = [...list];
  for (let i = a.length - 1; i > 0; i -= 1) {
    const j = Math.min(i, Math.floor(rng() * (i + 1)));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}
const words = (t: string) => t.split(/\s+/).filter(Boolean).length;

/** Pick a line that was not said yet in this talk. */
function unusedLines(s: CompanionState, list: string[]): string[] {
  // A line that had the name added ("..., Sam.") still counts as used.
  const plain = (l: string) => (s.name ? l.replace(`, ${s.name}.`, '.') : l);
  const used = new Set(s.said.map(plain));
  return list.filter((l) => !used.has(l));
}
function fresh(s: CompanionState, list: string[], rng: () => number): string {
  const unused = unusedLines(s, list);
  return pick(unused.length ? unused : list, rng);
}
/** A short reaction that was not said yet, or none once they are all used: people do not react to every answer. */
function freshReaction(s: CompanionState, list: string[], rng: () => number): string {
  const unused = unusedLines(s, list);
  return unused.length ? pick(unused, rng) : '';
}

const SWEAR = /\b(fuck\w*|shit\w*|bitch\w*|asshole|damn|crap|dick|bastard)\b/;
const DANGER = /^help( please)?$|\b(being (followed|chased|stalked)|(follow(ing|ed)?|chas(ed|ing)|stalk(ed|ing)) me|chased by|(he|she|they|someone|a man|a guy) (is|are|was) (following|chasing|behind|stalking)|attack(ed|ing)?|gun|knife|weapon|hit me|hurt me|grabbed me|emergency|911|call (the )?police|help me|i need help|in danger|not safe)\b/;
const NOT_DANGER = /\b(not|never|no longer) (in )?(danger|unsafe|scared|afraid)\b|\b(no|not) (emergency)\b/;
const SELF = /\b(kill myself|end my life|suicid\w*|want to die|wanna die|end it all|do not want to live|don't want to live|do not want to be here|don't want to be here|better off dead|no reason to live|hurt myself|self harm|cut myself)\b/;
const FEAR = /\b(scared|afraid|nervous|anxious|panic\w*|worried|uneasy|creeped out|terrified|frightened|freaked out|unsafe|tense|on edge|shaky|stressed)\b/;
const SAFE_AGAIN = /\b(i'?m|i am) (safe|fine|ok|okay|home|better|calm)( now)?\b|\bsafe now\b|\bfeel (better|calmer|safe)\b|^calmer\b/;
const YES = /^(y(es|eah|ep|up|a)?|sure|of course|i did|i have|definitely|absolutely|uh huh|ok(ay)?|please|let'?s (do it|try)|go ahead|keep chatting)\b/;
const NO = /^(no|nope|nah|not (really|yet)|i didn'?t|i haven'?t|never|skip)\b/;
const UNSURE = /\b(don'?t know|not sure|maybe|dunno|no idea|idk|not really sure)\b/;
const GOOD_WORDS = /\b(good|great|fine|happy|nice|love|loved|awesome|amazing|wonderful|excited|fun|best)\b/;
const BAD_WORDS = /\b(tired|sad|bad|stressed|bored|lonely|upset|exhausted|awful|terrible|rough|worst|angry|sick)\b/;
const NAME_STOP = new Set(['fine', 'good', 'ok', 'okay', 'great', 'tired', 'hungry', 'scared', 'afraid', 'nervous', 'sad', 'happy', 'home', 'here', 'walking', 'safe', 'ready', 'back', 'sorry', 'just', 'not', 'so', 'very', 'really', 'still', 'going', 'on', 'at', 'in', 'yes', 'no', 'sure', 'well', 'alone', 'lost', 'cold', 'wet', 'late', 'busy', 'bored', 'worried', 'anxious', 'calm', 'better', 'okay']);

function cleanSlot(raw: string): string | null {
  let x = raw.split(/\b(for|today|this|earlier|and|with|but|because|at|from|when|that|it|so)\b/)[0] ?? '';
  x = x.replace(/^(a|an|some|the|my|just|like|really)\s+/g, '').replace(/\s+/g, ' ').trim();
  const n = words(x);
  if (!x || n > 4 || x.length < 2 || x.length > 26 || /\d/.test(x) || SWEAR.test(x) || /^(yes|no|nothing|idk|dont|not)$/.test(x)) return null;
  return x;
}

/** Put a word into a template. A template that starts with the word gets a capital letter. */
const fill = (template: string, x: string) => template.replace('{x}', template.startsWith('{x}') ? x[0].toUpperCase() + x.slice(1) : x);

function slotAfter(t: string, re: RegExp): string | null {
  const m = re.exec(t);
  return m ? cleanSlot(m[1]) : null;
}

const FOOD_RE = /\b(?:had|ate|eating|having|eat|got)\s+((?:a |an |some |the |my )?[a-z][a-z' ]{1,26})/;

function mealFor(hour: number): { word: string; q: string } {
  if (hour >= 5 && hour < 10) return { word: 'breakfast', q: 'Did you have breakfast today?' };
  if (hour >= 10 && hour < 15) return { word: 'lunch', q: 'Did you have lunch today?' };
  if (hour >= 15 && hour < 17) return { word: 'a snack', q: 'Did you get a snack this afternoon?' };
  if (hour >= 17 && hour < 22) return { word: 'dinner', q: 'Have you had dinner yet?' };
  return { word: 'something', q: 'Have you had something to eat or drink tonight?' };
}

const isYesNo = (q: string) => /^(do|did|have|are|is|can|would|will|was|were)\b/i.test(q);
const chipsFor = (q: string): string[] => (isYesNo(q) ? ['Yes', 'No'] : ['Not sure', 'Skip this one']);

/** The next easy question from the topics that were not used yet. */
function nextQuestion(s: CompanionState, rng: () => number): string {
  if (!s.queue.length) {
    const ids = TOPICS.map((t) => t.id).filter((id) => (s.next[id] ?? 0) < TOPICS.find((t) => t.id === id)!.qs.length);
    const pool = ids.length ? ids : TOPICS.map((t) => t.id);
    if (!ids.length) s.next = {};
    s.queue = shuffle(pool, rng);
  }
  const id = s.queue.shift()!;
  const topic = TOPICS.find((t) => t.id === id)!;
  s.lastTopic = id;
  const i = s.next[id] ?? 0;
  s.next[id] = i + 1;
  return topic.qs[i % topic.qs.length];
}

function make(s: CompanionState, text: string, o: { mood?: Mood; action?: CompanionAction; chips?: string[]; pending?: Pending }): Reply {
  text = text.replace(/\s{2,}/g, ' ').trim(); // an empty reaction leaves a space at the start
  // Remember each sentence, so a line is not used twice in one talk.
  for (const part of text.split(/(?<=[.?!])\s+/)) s.said.push(part);
  if (s.said.length > 160) s.said.splice(0, s.said.length - 160);
  if (o.pending) s.pending = o.pending;
  s.mood = o.mood ?? s.mood;
  return { text, state: s, mood: s.mood, action: o.action ?? null, chips: (o.chips ?? []).slice(0, 3) };
}

/** A reaction to what the person said, then the next question. `deeper` = the answer had something to ask more about. */
function carryOn(s: CompanionState, reaction: string, rng: () => number, deeper = false): Reply {
  // While the person is worried, only calm, easy questions: what they can hear, feel and smell.
  if (s.mood === 'worried') {
    const i = s.next.ground ?? 0;
    if (i < GROUND.length) {
      s.next.ground = i + 1;
      return make(s, `${CALMING[i % CALMING.length]} ${GROUND[i]}`, { pending: 'open', chips: [] });
    }
    s.next.ground = 0;
    s.calmTurns = 0;
    return make(s, 'You did really well. How are you feeling now?', { mood: 'calm', pending: 'open', chips: ['Calmer', 'Still tense'] });
  }
  // Something to ask more about: one follow-up for the topic she asked last.
  if (deeper && s.lastTopic && FOLLOW[s.lastTopic] && !s.followed.includes(s.lastTopic)) {
    s.followed.push(s.lastTopic);
    return make(s, `${reaction} ${FOLLOW[s.lastTopic]}`, { pending: 'open', chips: ['Not sure', 'Skip this one'] });
  }
  // Now and then she asks the person's name, or remembers something they said earlier.
  if (!s.name && s.turns >= 3 && s.pending !== 'name' && !s.said.some((l) => /call you/.test(l))) {
    return make(s, `${reaction} By the way, what should I call you?`, { pending: 'name', chips: ['Skip this one'] });
  }
  if (!s.recalled && s.facts.food && s.turns >= 8) {
    s.recalled = true;
    return make(s, `${reaction} By the way, earlier you mentioned ${s.facts.food}. Do you like to cook?`, { pending: 'yn', chips: ['Yes', 'No'] });
  }
  const q = nextQuestion(s, rng);
  return make(s, `${reaction} ${q}`, { pending: isYesNo(q) ? 'yn' : 'open', chips: chipsFor(q) });
}

// ---------- the talk ----------

export function startChat(o: StartOptions): Reply {
  const rng = o.rng ?? Math.random;
  const s: CompanionState = {
    name: o.name ?? null, facts: {}, hour: o.hour, pending: 'meal', queue: [], next: {}, said: [], jokes: 0, seattle: 0,
    shorts: 0, quiet: 0, muted: false, mood: 'calm', turns: 0, breatheOffered: false, helpTold: false, reminded: false, recalled: false, calmTurns: 0, lastTopic: '', followed: [],
  };
  void rng;
  const meal = mealFor(o.hour);
  return make(s, `Hi, I'm Juno. I'm a computer program, and I'll keep you company on your walk. ${meal.q}`, { chips: ['Yes', 'Not yet'] });
}

export function reply(state: CompanionState, userText: string, rng: () => number = Math.random): Reply {
  const s = clone(state);
  s.turns += 1;
  s.quiet = 0;
  s.muted = false;
  const t = norm(userText);
  const pending = s.pending;

  // Nothing clear: ask again, kindly.
  if (t.length < 2 || /^(uh+|um+|hm+|mm+|er+|ah+|oh+)$/.test(t)) {
    return make(s, fresh(s, ["I didn't catch that. Could you say it again?", 'Sorry, I missed that. Could you say it once more?'], rng), { chips: [] });
  }

  // 1. Safety first.
  if (SELF.test(t)) {
    s.helpTold = true;
    s.calmTurns = 0;
    return make(s, SELF_HARM, { mood: 'worried', action: 'help', chips: [] });
  }
  if (DANGER.test(t) && !NOT_DANGER.test(t)) {
    s.helpTold = true;
    s.calmTurns = 0;
    return make(s, fresh(s, SAFE_DANGER, rng), { mood: 'worried', action: 'help', chips: ['I am safe now'] });
  }
  // Worry fades after a few calm messages, so the screen does not stay on alert for the rest of the walk.
  if (s.mood === 'worried' && !FEAR.test(t)) {
    s.calmTurns += 1;
    if (s.calmTurns >= 6) { s.mood = 'calm'; s.calmTurns = 0; }
  }
  if (SAFE_AGAIN.test(t) && s.mood === 'worried') {
    s.mood = 'calm';
    s.calmTurns = 0;
    s.next.ground = 0;
    return make(s, 'I am so glad you are okay. Would you like to keep chatting?', { mood: 'calm', pending: 'keep', chips: ['Yes please', 'Quiet please'] });
  }
  if (/^(stop|bye|goodbye)\b|\b(goodbye|good bye|bye bye|see you|talk later|end the (talk|chat)|stop (talking|the talk))\b/.test(t)) {
    return make(s, 'Thanks for the company. Walk safe, and talk to me any time.', { action: 'end', mood: 'calm', chips: [] });
  }
  if (/\b(be quiet|stay quiet|keep quiet|quiet please|quiet down|silence please|no talking|stop talking|shh+)\b/.test(t)) {
    s.muted = true;
    return make(s, "Okay, I'll be quiet. I'm here if you want me.", { chips: [] });
  }
  if (FEAR.test(t) && !/\bnot (scared|afraid|nervous)\b/.test(t)) {
    s.calmTurns = 0;
    if (!s.breatheOffered) {
      s.breatheOffered = true;
      return make(s, "That sounds scary, and it's okay to feel that way. Want to try a slow breathing exercise with me? It takes about a minute.", { mood: 'worried', action: 'breathe', pending: 'breathe', chips: ['Yes', 'No thanks'] });
    }
    if (!s.reminded) {
      s.reminded = true;
      return make(s, "I'm right here with you. If you ever feel in danger, call 911 or tap Help. Can you tell me three things you can see around you?", { mood: 'worried', action: 'help', chips: [] });
    }
    return make(s, "You're doing well. Take one slow breath with me. Now tell me, what is one thing you can hear right now?", { mood: 'worried', chips: [] });
  }
  if (/\b(breath|calm me|calm down|relax)\b/.test(t) || (pending === 'breathe' && YES.test(t))) {
    s.breatheOffered = true;
    return make(s, "Okay, let's breathe together. Follow my words, nice and slow.", { action: 'breathe', pending: 'none', chips: [] });
  }
  if (pending === 'breathe' && NO.test(t)) {
    return carryOn(s, "That's okay. We can just talk.", rng);
  }
  if (pending === 'keep') {
    if (YES.test(t)) return carryOn(s, 'Great, I like talking with you.', rng);
    if (NO.test(t)) { s.muted = true; return make(s, "Okay, I'll be quiet. I'm here if you want me.", { pending: 'none', chips: [] }); }
  }

  // 2. Questions to Juno and small requests.
  if (/\b(are you|r u) (a |an )?(robot|real|human|person|ai|bot|alive)\b/.test(t)) {
    return make(s, "Yes, I'm a robot, a computer program. I'm not a person, but I'm happy to keep you company. What about you, how are you feeling?", { chips: ['Good', 'A bit tired'] });
  }
  if (/\b(who|what) are you\b|what'?s your name|your name\b/.test(t)) {
    return make(s, "My name is Juno. I'm a friendly robot who talks with you on your walk. What should I call you?", { pending: 'name', chips: ['Skip this one'] });
  }
  if (/\bhow are you\b|how'?s it going|how do you feel/.test(t)) {
    return make(s, "I'm doing well, thanks for asking. How are you feeling right now?", { chips: ['Good', 'A bit tired'] });
  }
  if (/\bjoke\b/.test(t)) {
    s.jokes += 1;
    return make(s, fresh(s, JOKES, rng), { chips: ['Another one', 'Something else'] });
  }
  if (/\b(fact|tell me something|something about seattle)\b/.test(t)) {
    s.seattle += 1;
    return make(s, fresh(s, SEATTLE, rng), { chips: ['Another one', 'Something else'] });
  }
  if (/\b(change|different) (the )?(topic|subject)\b|something else|talk about something|another one/.test(t)) {
    const q = nextQuestion(s, rng);
    return make(s, `Sure. ${q}`, { pending: isYesNo(q) ? 'yn' : 'open', chips: chipsFor(q) });
  }
  if (/\b(thanks|thank you|thx)\b/.test(t)) {
    return carryOn(s, "You're welcome. I'm happy to walk with you.", rng);
  }
  if (/^(hi|hello|hey)\b/.test(t) && words(t) <= 3) {
    return carryOn(s, 'Hello again.', rng);
  }

  // Short, unsure answers in a row: she switches to something easier (a fact from Seattle).
  const yes = YES.test(t);
  const no = NO.test(t);
  const unsure = UNSURE.test(t);
  if (unsure || (no && words(t) <= 2 && pending === 'open') || /^(nothing|nope nothing|idk)$/.test(t)) s.shorts += 1; else s.shorts = 0;
  if (s.shorts >= 3) {
    s.shorts = 0;
    s.seattle += 1;
    return make(s, `No problem. ${fresh(s, SEATTLE, rng)}`, { pending: 'none', chips: ['Another one', 'Something else'] });
  }

  // 3. The name.
  if (pending === 'name' || /\b(my name is|call me|this is|(i am|i'm|im) (called|named))\b/.test(t)) {
    const m = /\b(?:my name is|call me|this is|(?:i am|i'm|im) (?:called|named)|i am|i'm|im)\s+([a-z]{2,15})\b/.exec(t) ?? (words(t) === 1 ? /^([a-z]{2,15})$/.exec(t) : null);
    const name = m?.[1];
    if (name && !NAME_STOP.has(name) && !SWEAR.test(name)) {
      s.name = name[0].toUpperCase() + name.slice(1);
      return carryOn(s, `Nice to meet you, ${s.name}.`, rng);
    }
    // "No", "skip": no name is fine. Any other answer is not a name: it goes on to the normal handling below.
    if (pending === 'name' && /^(no|nope|skip|none|no thanks|rather not|prefer not|i do not|i don't)\b/.test(t)) return carryOn(s, "That's okay, no name needed.", rng);
  }

  // 4. The answer to the question she asked.
  if (pending === 'meal') {
    const food = slotAfter(t, FOOD_RE);
    if (yes || food) {
      if (food) { s.facts.food = food; return make(s, `${fill(pick(ECHO, rng), food)} Did you make it yourself?`, { pending: 'yn', chips: ['Yes', 'No'] }); }
      return make(s, 'Nice. What did you have?', { pending: 'meal-what', chips: ['Not sure', 'Skip this one'] });
    }
    if (no || /\b(nothing|not yet|haven'?t eaten|skipped)\b/.test(t)) return make(s, "That's okay, it's good to eat when you can. What would you like to eat later?", { pending: 'open', chips: ['Not sure', 'Skip this one'] });
    return carryOn(s, pick(NEUTRAL, rng), rng);
  }
  if (pending === 'meal-what') {
    const food = slotAfter(t, FOOD_RE) ?? (words(t) <= 3 ? cleanSlot(t.replace(/^(yes|yeah|yep|a|an|some)\s+/, '')) : null);
    if (food) {
      s.facts.food = food;
      return make(s, `${fill(pick(ECHO, rng), food)} Did you make it yourself?`, { pending: 'yn', chips: ['Yes', 'No'] });
    }
    return carryOn(s, pick(NEUTRAL, rng), rng);
  }

  // Topics the person already covered by themselves are not asked again.
  for (const [id, re] of COVERED) if (re.test(t)) s.next[id] = 99;

  // A pet's name: "my dog is called Max".
  const named = /\b(?:named|called)\s+([a-z]{2,15})\b/.exec(t)?.[1];
  if (named && !NAME_STOP.has(named) && !SWEAR.test(named)) {
    const pet = named[0].toUpperCase() + named.slice(1);
    s.facts.pet = pet;
    s.followed.push('pets');
    return make(s, `${pet} is a great name. What is ${pet} like?`, { pending: 'open', chips: ['Not sure', 'Skip this one'] });
  }

  let reaction: string;
  const slot = slotAfter(t, /\b(?:i like|i love|my favorite is|favorite is|i listen to|listening to|i watch|watching|reading)\s+([a-z][a-z' ]{1,26})/);
  if (slot && !BAD_WORDS.test(t)) {
    s.facts.thing = slot;
    reaction = fill(pick(ECHO_ANY, rng), slot);
  } else if (BAD_WORDS.test(t)) reaction = freshReaction(s, NEGATIVE, rng);
  else if (GOOD_WORDS.test(t) || (yes && pending === 'yn')) reaction = freshReaction(s, POSITIVE, rng);
  else reaction = freshReaction(s, NEUTRAL, rng);
  if (s.name && rng() < 0.18) reaction = reaction.replace(/\.$/, `, ${s.name}.`);
  return carryOn(s, reaction, rng, !!slot || words(t) >= 5);
}

export function nudge(state: CompanionState, rng: () => number = Math.random): Reply | null {
  if (state.muted || state.quiet >= 2) return null;
  const s = clone(state);
  s.quiet += 1;
  if (s.quiet === 1) return make(s, fresh(s, ["I'm still here. Take your time.", "No rush. I'm right here with you."], rng), { chips: [] });
  return make(s, 'Would you like to keep chatting, or would you like some quiet?', { pending: 'keep', chips: ['Keep chatting', 'Quiet please'] });
}

export function sayBye(state: CompanionState): Reply {
  const s = clone(state);
  return make(s, 'Thanks for the company. Walk safe, and talk to me any time.', { action: 'end', mood: 'calm', chips: [] });
}

/** One cycle of box breathing: in 4, hold 4, out 4, hold 4. */
export const BREATHING: { say: string; seconds: number }[] = [
  { say: 'Breathe in slowly.', seconds: 4 },
  { say: 'Hold.', seconds: 4 },
  { say: 'Breathe out slowly.', seconds: 4 },
  { say: 'Hold.', seconds: 4 },
];
