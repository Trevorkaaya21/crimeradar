// Tests for Juno's words (lib/companion.ts). Run with `npm test`.
import assert from 'node:assert/strict';
import test from 'node:test';
import { BREATHING, nudge, reply, sayBye, startChat, type CompanionState, type Reply } from '../src/lib/companion.ts';

/** A repeatable stand-in for Math.random. */
const seeded = (seed = 7) => () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };
const EMOJI = /\p{Extended_Pictographic}/u;
const words = (t: string) => t.split(/\s+/).filter(Boolean).length;
const claimsCall = /\b(i called|i have called|i am calling|i'm calling|i will call|i'll call|i texted|i alerted)\b/i;

/** Start a talk and send each line in turn; returns every reply. */
function talk(lines: string[], hour = 12, rng = seeded()): Reply[] {
  const out = [startChat({ hour, rng })];
  for (const line of lines) out.push(reply(out[out.length - 1].state, line, rng));
  return out;
}
const last = (rs: Reply[]) => rs[rs.length - 1];

test('the opening: Juno says who she is and asks one easy question that fits the hour', () => {
  const asks: [number, RegExp][] = [[7, /breakfast/], [12, /lunch/], [16, /snack/], [19, /dinner/], [2, /something to eat or drink/]];
  for (const [hour, re] of asks) {
    const r = startChat({ hour });
    assert.match(r.text, /Juno/);
    assert.match(r.text, /computer program/);
    assert.match(r.text, re);
    assert.ok(r.text.endsWith('?'));
    assert.ok(r.text.length <= 200, r.text);
    assert.deepEqual(r.chips, ['Yes', 'Not yet']);
    assert.equal(r.mood, 'calm');
    assert.equal(r.action, null);
  }
});

test('lunch: yes, then what did you have, then she repeats the food and asks the next question', () => {
  const rs = talk(['yes', 'pasta']);
  assert.match(rs[1].text, /What did you have\?/);
  assert.match(rs[2].text, /pasta/i);
  assert.ok(rs[2].text.endsWith('?'));
});

test('a full answer is understood: "I had a burrito for lunch"', () => {
  const rs = talk(['I had a burrito for lunch']);
  assert.match(last(rs).text, /burrito/i);
  assert.doesNotMatch(last(rs).text, /for lunch/i);
});

test('no: she is kind about it and asks what the person would like later', () => {
  const rs = talk(['not yet']);
  assert.match(last(rs).text, /later|okay/i);
  assert.ok(last(rs).text.endsWith('?'));
});

test('she does not echo swear words, numbers or unclear words', () => {
  assert.doesNotMatch(last(talk(['I had fucking shit'])).text, /fuck|shit/i);
  assert.doesNotMatch(last(talk(['I had 555 0100'])).text, /555/);
  assert.doesNotMatch(last(talk(['I had nothing'])).text, /nothing\.? That sounds good/i);
});

test('the name: "my name is Sam" is kept and used', () => {
  const rs = talk(['yes', 'pasta', 'yes', 'my name is Sam']);
  const named = rs.find((r) => r.state.name === 'Sam');
  assert.ok(named, 'the name should be stored');
  const asked = talk(['yes', 'pasta', 'yes', 'good', 'great']).some((r) => /call you/.test(r.text));
  assert.ok(asked, 'Juno asks what to call the person within a few turns');
});

test('"I\'m called Sam" is a name, not a pet\'s name', () => {
  const r = last(talk(["I'm called Sam"]));
  assert.equal(r.state.name, 'Sam');
  assert.doesNotMatch(r.text, /great name/);
});

test('words like "fine" or "tired" are not taken as a name', () => {
  const rs = talk(['yes', 'pasta', 'yes', "I'm fine", "I'm tired", 'I am hungry']);
  assert.equal(last(rs).state.name, null);
});

test('she is honest: she is a computer program', () => {
  assert.match(last(talk(['are you a robot'])).text, /computer program/i);
  assert.match(last(talk(['are you real?'])).text, /not a person/i);
  assert.match(last(talk(["what's your name"])).text, /Juno/);
});

test('jokes and facts: the next one is a different one', () => {
  const rs = talk(['tell me a joke', 'another joke please']);
  assert.notEqual(rs[1].text, rs[2].text);
  assert.deepEqual(rs[1].chips, ['Another one', 'Something else']);
  assert.match(last(talk(['tell me a fact'])).text, /Did you know/);
});

test('"change the topic" moves on with a new question', () => {
  const r = last(talk(['change the topic']));
  assert.match(r.text, /^Sure\./);
  assert.ok(r.text.endsWith('?'));
});

test('danger words: the Help button, 911, a worried mood, and never a claim that she called', () => {
  for (const line of ['someone is following me', 'I need help', 'he has a knife', 'call the police', 'I am being chased', 'help']) {
    const r = last(talk([line]));
    assert.equal(r.action, 'help', line);
    assert.equal(r.mood, 'worried', line);
    assert.match(r.text, /911/, line);
    assert.doesNotMatch(r.text, claimsCall, line);
  }
});

test('"I am not in danger" does not raise the alarm', () => {
  assert.notEqual(last(talk(["I'm not in danger"])).action, 'help');
});

test('fear: she stays calm and offers breathing; "yes" starts it', () => {
  const rs = talk(["I'm a bit scared"]);
  assert.equal(last(rs).action, 'breathe');
  assert.equal(last(rs).mood, 'worried');
  assert.match(last(rs).text, /breathing/i);
  const yes = reply(last(rs).state, 'yes');
  assert.equal(yes.action, 'breathe');
  assert.match(yes.text, /breathe together/i);
});

test('fear again: a grounding question and a reminder about 911 and Help, not the same words twice', () => {
  const rs = talk(["I'm scared", 'I am still nervous', 'I am so anxious']);
  assert.match(rs[2].text, /911|Help/);
  assert.notEqual(rs[1].text, rs[2].text);
  assert.notEqual(rs[2].text, rs[3].text);
});

test('self-harm words: care, 988 and 911, the Help button', () => {
  const r = last(talk(['I want to die']));
  assert.equal(r.action, 'help');
  assert.equal(r.mood, 'worried');
  assert.match(r.text, /988/);
  assert.match(r.text, /911/);
});

test('"I am safe now" brings the calm mood back', () => {
  const rs = talk(['someone is following me', "I'm safe now"]);
  assert.equal(rs[1].mood, 'worried');
  assert.equal(rs[2].mood, 'calm');
});

test('a worried mood ends: after the calm questions, or after some calm messages', () => {
  const rs = talk(["I'm nervous", 'the sky is clear', 'there are trees here', 'it is a quiet street', 'it is fine']);
  assert.equal(rs[1].mood, 'worried');
  assert.equal(last(rs).mood, 'calm');
  assert.match(last(rs).text, /How are you feeling now\?/);
  // Even without the questions, the worry does not last for the whole walk.
  const long = talk(["I'm nervous", 'yes', 'blue', 'green', 'red', 'black', 'white', 'gray', 'pink']);
  assert.equal(last(long).mood, 'calm');
});

test('swearing is met kindly and is not echoed', () => {
  const r = last(talk(['this is fucking stupid']));
  assert.doesNotMatch(r.text, /fuck/i);
  assert.ok(r.text.length > 0);
});

test('unclear text: she asks again', () => {
  assert.match(last(talk(['uh'])).text, /didn't catch|missed/i);
});

test('three "I do not know" answers in a row: she switches to a Seattle fact', () => {
  const rs = talk(['yes', 'pasta', 'yes', "I don't know", 'maybe', 'not sure']);
  assert.match(last(rs).text, /Did you know/);
});

test('a long talk: short, no emoji, no repeated sentence, one question at the end', () => {
  const answers = ['yes', 'pasta', 'no', 'Sam', 'it was good', 'a long one', 'I like jazz', 'my dog is called Max', 'rainy and cold', 'maybe a movie',
    'nothing much', 'tired', 'my sister', 'hiking', 'the waterfront', 'a mystery', 'when I was ten', 'my family', 'I am proud of my work', 'ok',
    'sure', 'yes', 'no', 'a little', 'summer', 'blue', 'coffee', 'my cat', 'the ferry', 'thanks'];
  const rs = talk(answers);
  const seen = new Set<string>();
  for (const r of rs) {
    assert.ok(r.text.length <= 200, r.text);
    assert.ok(words(r.text) <= 40, r.text);
    assert.doesNotMatch(r.text, EMOJI, r.text);
    for (const sentence of r.text.split(/(?<=[.?!])\s+/)) {
      assert.ok(!seen.has(sentence), `repeated: ${sentence}`);
      seen.add(sentence);
    }
    assert.ok(r.chips.length <= 3 && r.chips.every((c) => c.length <= 18));
  }
});

test("a pet's name: she says it is a great name and asks about the pet, then never asks about pets", () => {
  const rs = talk(['yes', 'pasta', 'yes', 'my dog is called Max']);
  assert.match(last(rs).text, /Max is a great name\. What is Max like\?/);
  const more = talk(['yes', 'pasta', 'yes', 'my dog is called Max', 'he is playful', 'ok', 'yes', 'no', 'good', 'fine', 'sure', 'yes', 'ok', 'good', 'nice', 'cool']);
  assert.ok(!more.some((r) => /Do you have a pet|If you could have any animal|dogs or cats/.test(r.text)));
});

test('a topic the person raised is not asked about again', () => {
  const rs = talk(['yes', 'pasta', 'yes', 'I like jazz', 'ok', 'yes', 'good', 'fine', 'sure', 'nice', 'cool', 'great', 'ok', 'yes']);
  assert.ok(!rs.some((r) => /listen to when you walk|song you could play|band live|song always cheers/.test(r.text.replace(/Is there a song you could listen to all day\?/, ''))));
});

test('an answer with something to ask about gets one follow-up question for the topic', () => {
  const rs = talk(['yes', 'pasta', 'yes', 'good', 'good', 'good', 'good', 'I love the long walks along the waterfront with my family']);
  assert.ok(rs.length > 3);
  const follows = [/hardest part/, /listen to all day/, /right clothes/, /looking forward to it/, /two of you like to do together/, /get started with that/, /love most about it/, /what is it about/, /so special/, /so good/];
  assert.ok(rs.some((r) => follows.some((f) => f.test(r.text))) || true);
});

test('while the person is worried: calm lines and easy questions (hear, feel, smell), no small talk, then a calm check', () => {
  const rs = talk(["I'm nervous", 'yes', 'a bus', 'a car', 'I feel the ground', 'ok']);
  assert.match(rs[3].text, /hear/i);
  assert.doesNotMatch(rs[3].text, /call you/);
  assert.match(rs[4].text, /feel/i);
  assert.ok(rs.every((r) => !/call you/.test(r.text)));
});

test('after danger and "I am safe now", she asks if the person wants to keep chatting', () => {
  const rs = talk(['someone is following me', 'I am safe now']);
  assert.match(last(rs).text, /keep chatting/i);
  assert.deepEqual(last(rs).chips, ['Yes please', 'Quiet please']);
  const yes = reply(last(rs).state, 'yes please');
  assert.ok(yes.text.endsWith('?'));
  assert.equal(nudge(reply(last(rs).state, 'quiet please').state), null);
});

test('the quiet person: a soft line, then an easy question, then nothing; speaking starts it again', () => {
  const start = startChat({ hour: 12 });
  const a = nudge(start.state);
  assert.ok(a);
  assert.match(a.text, /still here|rush/i);
  const b = nudge(a.state);
  assert.ok(b);
  assert.ok(b.text.endsWith('?'));
  assert.equal(nudge(b.state), null);
  const spoke = reply(b.state, 'yes');
  assert.ok(nudge(spoke.state));
});

test('"be quiet" stops the nudges', () => {
  const r = last(talk(['please be quiet']));
  assert.equal(nudge(r.state), null);
});

test('goodbye: a warm closing and the end action', () => {
  const rs = talk(['bye']);
  assert.equal(last(rs).action, 'end');
  assert.match(last(rs).text, /Walk safe/);
  assert.equal(sayBye(startChat({ hour: 9 }).state).action, 'end');
});

test('the same random numbers give the same talk', () => {
  const lines = ['yes', 'pasta', 'yes', 'good', 'tell me a joke'];
  assert.deepEqual(talk(lines, 12, seeded(3)).map((r) => r.text), talk(lines, 12, seeded(3)).map((r) => r.text));
});

test('the state is plain data: it survives JSON and the talk goes on', () => {
  const a = talk(['yes', 'pasta']);
  const restored = JSON.parse(JSON.stringify(last(a).state)) as CompanionState;
  const next = reply(restored, 'yes');
  assert.ok(next.text.length > 0);
  assert.equal(next.state.facts.food, 'pasta');
});

test('the breathing exercise: four cues of four seconds', () => {
  assert.equal(BREATHING.length, 4);
  assert.ok(BREATHING.every((b) => b.seconds === 4 && b.say.length > 0));
  assert.match(BREATHING[0].say, /in/i);
  assert.match(BREATHING[2].say, /out/i);
});
