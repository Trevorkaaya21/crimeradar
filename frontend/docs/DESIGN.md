# Design: paper and spruce

CrimeRadar looks like a field guide, not a dashboard. The panel is a sheet of cream paper laid over the map.
The surfaces are flat. The lines are thin and warm. One deep green is the only action color.
Only the map changes with the time of day.

## Principles

1. **Say what the number means, in words.** Each score has a word (Lower, Elevated, High) and the line "A low score means fewer reports, not that a place is safe".
2. **Color is never the only signal.** Each status has an icon and a word. The colors are tested against WCAG AA (see Accessibility).
3. **One job for each screen.** Home starts three tasks. Each other screen does one thing.
4. **The map is the stage.** The panel is narrow and short. The map shows the same choice: the light of the hour, the blocks, the routes, the pins.
5. **Short panels.** A long panel is boring to scroll. Details live in folds ("About the numbers") and in a row of highlight cards you swipe.
6. **Fair.** The app shows blocks and routes at a time. It never ranks or labels neighborhoods, or the people in them.

## Colors

All colors are CSS variables in `src/styles/app.css`. Use a variable. Do not write a hex value in a component.

| Role | Variable | Value |
|---|---|---|
| Page, panel, card | `--page`, `--glass`, `--solid` | `#f1ebe0`, `#fbf7ef`, `#fffdf8` |
| Ink (text, quiet text, hints) | `--text`, `--text-2`, `--text-3` | `#2a2118`, `#594c3e`, `#6d604f` |
| Action (spruce) | `--brand`, `--brand-hover`, `--brand-ink` | `#1f5a46`, `#174a39`, `#fbf7ef` |
| Honey ("now", small marks) | `--honey`, `--honey-ink` | `#d9a441`, `#7a5410` |
| Lower | `--low`, `--low-ink` | `#3a8350`, `#25663b` |
| Elevated | `--elevated`, `--elevated-ink` | `#d98a2b`, `#85500e` |
| High | `--high`, `--high-ink` | `#c8472f`, `#a02e1a` |

Spruce is the only action color. A button, a chosen key, a link and a focus ring are spruce.
Honey and vermilion are for small marks that mean something: "now" and "high".

## Type

- **Fraunces** (soft, with its SOFT axis at 100, and italics) for the brand, the headings and the hour on the time card.
- **Atkinson Hyperlegible Next** for everything you read or tap. It was made for low vision, so its letters are easy to tell apart.
- Body text is 14.5 px. Hints are 12.5 px. The smallest text is bold and 10 px: the "Now" badge and the labels of the chart.

## Layout

- **Computer.** The panel is on the left. Its width is `clamp(412px, 30.5vw, 472px)`: wide enough for the time card, and wider on a big screen.
  The seven tabs stick out of its right edge like the index tabs of a notebook. The open tab has the paper of the panel, so the two are one piece.
  A window shorter than 720 px shows icons only, so the seven tabs always fit.
- **Tablet (761 to 900 px).** The same, with icons only on the tabs.
- **Phone (760 px and less).** The panel is a bottom sheet that you drag. The tabs are a bar under it, with short names (Map, Route, Park, Ask, Walk, Safe, Alerts).
  The layout is checked down to 320 px.
- **On the map.** The legend is at the top left. The Help and You buttons are at the top right, with the map tools under them.
  The note about the server is at the bottom left. Nothing covers the map in the middle.

## The time card

The crime map and Home both start with the time card. It has four parts, and they are linked: point at one and the others light up.

```
  Morning  Afternoon  Evening  Night        four keys: the obvious choice
        ______                              the Day Dial: the picture of the day
       /  12  \     9 PM                    the hour in words, "Now", "Busiest: 8 PM"
      | 6    6 |    Evening
       \  12  /     6 PM–12 AM
        ‾‾‾‾‾‾
  [Weekday|Weekend]        Play the day     the foot: day type, and "Play the day"
```

- **The first version had only the dial.** People did not see that it could be clicked. The four named keys are now the obvious way in.
  The dial is the picture. A tap or a drag on it chooses an hour. On Home, a hint says "Tap the clock or a key to choose the hour".
- **One color for each part of the day**, everywhere (the key, the wedge, the chip in the legend):
  Morning honey `#ecc468`, Afternoon sage `#b3d3c4`, Evening clay `#e59a72`, Night umber `#4b4036`. Each has its own dark or light ink.
  The parts are Night 12 AM to 6 AM, Morning 6 AM to 12 PM, Afternoon 12 PM to 6 PM and Evening 6 PM to 12 AM.
- **A key chooses a typical hour** (3 AM, 9 AM, 3 PM, 9 PM). The key of the part you are in now chooses the hour it is now.
- **The Day Dial** is a 24-hour clock face: noon at the top, midnight at the bottom. A spruce pointer shows the hour.
  A honey dot on the rim shows "now". A red arc on the bezel shows the busiest hour of the lens (from `/api/risk/meta`).
  The pill "Busiest: 8 PM" jumps there.
- **Keyboard.** The four keys are radio buttons (arrow keys move between them). The dial is a slider:
  Right and Up add one hour, Left and Down take one away, Page Up and Page Down move six hours, Home goes to 12 AM and End to 11 PM.
- **Play the day** (crime map only) steps through the 24 hours, one every 1.2 seconds. The map and its light follow.

## The map

- **Blocks.** The API scores blocks of about 220 m. A block is drawn flat or as a 3D column. The score is 0 to 100.
  Elevated starts at the 75th percentile of block-hours. High starts at the 95th.
- **Color ramp.** In daylight the ramp goes from honey to oxblood (more is darker). At dusk it goes from brick to cream (more is brighter).
  Both are warm, so no pink or purple. The legend shows the ramp for the hour on the map.

  | Score | Day | Dusk |
  |---|---|---|
  | 0 | `#f6d98a` | `#7a3b2c` |
  | 18 | `#f0b055` | `#b8502f` |
  | 46 | `#e4793a` | `#e87d3a` |
  | 70 | `#c8472f` | `#f6b94f` |
  | 100 | `#7d1f2a` | `#fff1c2` |

- **Light.** The basemap (OpenFreeMap "positron", recolored) is warm paper by day. From 6 PM to 6 AM it is a warm dusk: umber land, olive parks, deep teal water.
  It is never a dark theme.
- **Blips.** Rings pulse on the highest-scoring blocks (at least about 600 m apart), so you can find them at a glance.
- **Routes.** The line color compares the routes: recommended `#2d8a55`, moderate `#e09a26`, most exposed `#c8472f`.
  An inner stripe on the chosen route shows the level of each stretch when you pass it. R1 to R3 pills name the routes. Red markers are high blocks.
- **The score ring** on a route card has the color of the level, the same as its badge. The role of the route is the stripe, the R1 chip and the tag.
  A route can be the recommended one and still be high risk. The ring and the badge must not disagree.
- **Parking.** Pins P1 to P3 are spruce badges with a tail. The chosen pin is dark and larger.

## Components

- **Route card.** A ring, a level badge, the minutes, the extra minutes, tags, one line of evidence ("10 walker crimes reported within 60 m…"), "Why?",
  and Start trip and Simulate. Only the chosen route is open. The others stay short.
- **Level badge.** An icon and a word: Lower, Elevated, High. "Not scored" has a neutral badge.
- **Highlights.** A row of cards you swipe. Each card says one thing that the numbers show right now, with a small picture. A tap does something.
- **Fold.** A title and one line that open to the details.
- **Server note.** "Waking up the server…" (with a count of seconds), "The CrimeRadar API is not answering", or "Saved demo answers". It is a card at the bottom left of the map.
  The saved-answers note has a close button (the header pill "Saved demo" stays). The other two notes cannot be closed: they say why nothing has loaded yet.
- **Danger alert.** "High-score block ahead" 120 m before a high stretch, and "You are in a high-score block". Each stretch is announced once. A tip fits the way you travel.

## Motion

Motion is small and has a reason: the pointer of the dial turns to the new hour, a key presses in, the legend chip pops when the part of the day changes,
the tabs slide out from behind the panel. With `prefers-reduced-motion` all of this stops.

## Accessibility

- `python -I scripts/contrast.py` checks 84 color pairs (text 4.5:1, pictures and focus rings 3:1). CI runs it.
- Every control works with the keyboard. The focus ring is 3 px spruce.
- Results are announced (`aria-live`): the sentence on Home, the status under the lens keys, the route cards, the chat.
- The dial is a slider with `aria-valuetext` (for example "9 PM, evening, now"). The keys are real radio buttons with labels.
- The tabs are real links (`#/explore`, `#/directions`…). The address always matches the screen.
- Touch targets are at least 24 px (WCAG 2.2 AA). The main keys and tabs are 50 px or more.
- **Not yet tested:** a real screen reader, and real phones. See the known gaps in `../README.md`.

## What was left out, and why

- **A neighborhood ranking and a crime-type picker.** The API has neither. The principle says no to neighborhood labels.
- **Car mode.** Parking is its own tab, with its own API.
- **A satellite map by default.** Aerial pictures come with a provider's terms. The app uses free and open data only.
  Set `VITE_SATELLITE_TILES` to turn it on with tiles you may use.
- **A time slider on the map.** The time card in the panel is the one place to choose the time. A second control would be one more thing to learn.
