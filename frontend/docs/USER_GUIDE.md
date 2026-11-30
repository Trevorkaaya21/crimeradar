# CrimeRadar user guide

CrimeRadar shows where and when crime was reported in Seattle. It also suggests a safer route for the time you travel, and a safer place to park.
It is a decision aid. A high score does not mean danger, and a low score does not mean safety.

## The screen

A map of Seattle fills the window. A paper panel is on the left (a sheet at the bottom on a phone). The panel shows the screen you are on.

- **The tabs** on the edge of the panel switch screens: Crime map, Go somewhere, Parking, Ask, Walk with me, Safe places, Alerts. On a phone they are a bar under the sheet.
- **Home** is the short start screen. Tap the CrimeRadar name to go there.
- **Help** (top right) opens a sheet to call 911, tell your people, or find a safe place.
- **You** (the round button next to Help) opens your places and settings. They are stored only in this browser.
- **Map tools** (under Help): map layers, 3D, your location, zoom.
- **The note at the bottom left of the map** says when the data is not live (the server is waking up, or the answers are saved).

## Choose a time

The time card is on Home and on the Crime map. It has four parts:

| Part | What to do |
|---|---|
| **Four keys**: Morning (6 AM to 12 PM), Afternoon (12 to 6 PM), Evening (6 PM to 12 AM), Night (12 to 6 AM) | Tap one. The map changes at once. The key with the honey **Now** badge is the part of the day it is now in Seattle. |
| **The Day Dial** (a 24-hour clock: noon at the top) | Tap or drag round it to choose an hour. With the keyboard, use the arrow keys (one hour), Page Up and Page Down (six hours), Home and End. The honey dot on its rim is now. The **red arc** is the busiest hour. |
| **The words** | The hour, **Now** (back to the time it is now), and **Busiest: 8 PM** (jump to the busiest hour). |
| **Weekday or Weekend** | Crime has a different shape on a weekend. |

From 6 PM to 6 AM the map turns to a warm dusk.

## Crime map

- **Lens keys** choose what the map counts: **Walk** (crimes against people on foot), **Park** (car break-ins and thefts) or **Home** (burglary).
  The line under them says when that lens is busiest.
- **Blocks.** Each block is about 220 m. Its score is 0 to 100. **Elevated** and **High** blocks have a label. Hover or tap a block for its score.
  Pulsing rings mark the highest-scoring blocks.
- **Play the day** steps through the 24 hours, one every 1.2 seconds. Press **Stop**, or choose a time, to stop it.
- **Highlights** are cards you swipe, with one plain sentence each: the busiest hour, how many blocks are high, what the city hides, a lens to try. Tap a card to do what it says.
- **About the numbers** says what the score means, how many years of reports it uses, and what the data cannot show.
- **Map layers** (the first map tool): flat blocks or 3D columns, lower-score blocks on or off, safe places and alert areas on or off.

## Go somewhere

1. Choose **From** (it starts at your location when you have set one) and **To**. Type a place, or use a saved place, a recent trip, **Nearest safe place**, or the crosshair to pick on the map.
2. Choose **Walk** or **Bike**, and how much of a detour you accept: **Fastest** (none), **Balanced** (small) or **Safer** (longer).
3. Choose **Leave now**, or **Leave at…** a time.

CrimeRadar compares up to three routes (R1 to R3) for the time you pass each block. Only the route you chose is open.

| On a route card | Meaning |
|---|---|
| **Recommended**, **Fastest**, **Least crime exposure** | What the route is best at. The line **Why R1?** above the cards says why it is recommended. |
| **The ring** and **Lower, Elevated or High risk** | The score of the whole route at the time you travel (0 to 100), and its level. The ring has the color of the level. A route can be the recommended one and still be high risk: it is only the best choice. |
| **The minutes**, **+2 min**, **arrive** | The time, the extra time against the fastest route, and the arrival time. |
| **One line of evidence** | How many reports were made near the route, in the same kind of day and hour. |
| **Why?** | The reason for the recommendation, the numbers of this route, and the turn-by-turn steps. |

On the map the colors compare the routes: green is recommended, orange is moderate, red is the most exposed. Red dots are high blocks.

- **Leave later?** shows how the exposure of the route changes if you leave later, every 30 minutes for the next 6 hours. A message can also say "Leaving at … would cut crime exposure by …%".
- **Start trip** guides you turn by turn from your location and warns you **before** you enter a high-score block. **Simulate** plays the trip on the map at high speed, so you can see the alerts anywhere.

## Parking

Choose where you are going, when you arrive and how long you stay. CrimeRadar ranks up to three public lots within 600 m by car break-ins and thefts during your stay,
and shows the walk to the door. The pins P1 to P3 are on the map. Each card shows the level, the walking time, the reason and the reports near the lot.
The lots come from OpenStreetMap, so a lot can be missing or out of date.

## Ask

Type a question, or tap an example: "Is it safe to walk from Pike Place to Capitol Hill at 10pm?", "What if I leave at 11?", "By bike?", "Where should I park near Lumen Field?".
A follow-up uses the last answer. Each answer shows **every number checked**: the scoring API checks each number in the text. The routes, the lots or the area appear on the map.
Questions go to the CrimeRadar server. Nothing is sent to an AI company.

## Walk with me

Walk with me checks on you while you walk alone. It runs in your browser. A web page cannot send a message by itself, so you tap the buttons.

1. Add the people to tell (a name and a phone number). You can try a **practice walk** first. Nothing real is sent, and it shows what the full version would do.
2. Start a walk. CrimeRadar asks "Are you OK?" every few minutes. Tap **I'm OK**.
3. If nobody answers, an alert opens with a loud alarm (you can turn it off) and big **Call 911**, **Text** and **Call** buttons. You tap each one.
   The text has a map link to the place where the alert started.
4. The **I need help** button, and the **Help** button on every screen, raise an alert at once. They work with no walk.

**Juno** is a friendly robot on the same screen. **Call Juno** talks with you like a phone call: just speak. Tap Juno to make her stop. **Mute** stops her hearing you.
**Hang up** ends the call. You can also **Chat** by typing.
Chrome and Edge send what you say to their speech service. Firefox has no speech recognition, so the call buttons are hidden there and chat still works.
Juno is a computer program with ready-made topics, not a person. She cannot call anyone and she never decides to alert anyone: the timer and the buttons do that.
A web page cannot listen with the screen off, so keep the screen on during a walk.

## Safe places and Alerts

- **Safe places** shows where to go in a hazard (earthquake, flood, tsunami and others): safe places near you, and safer areas to head for.
- **Alerts** shows active alerts for your place, the outlook, and the hazard map. Turn **Danger alerts** on in the You menu to get a warning before a high-score block, with or without a trip.
  It uses your location only if you already allowed it.

## When the server is slow, or not there

The free API host sleeps when idle. The first request can take about a minute. The note says "Waking up the server…" and the app tries again by itself.
If the API does not answer, the app shows **saved demo answers** (real answers recorded from the API, for example Pike Place to Capitol Hill, and parking at Lumen Field) and says so.
Open the page with `?demo=1` to use them on purpose.

## Privacy

- The points of a trip and the text of a question go to the CrimeRadar server in the body of a request, never in a web address.
- Your places, your trips and your settings are stored only in this browser.
- The names you type in a search box go to the free search service Photon (or Nominatim of OpenStreetMap if Photon fails). The search leans to
  downtown Seattle. Your location is not sent.
- In a hazard (the Safe places screen), the walking route to a safe place comes from the free OSRM service of FOSSGIS. It receives the start and the end of that walk.
- Map pictures come from OpenFreeMap, and terrain from AWS Terrain Tiles. Your browser asks those services for the part of the map you look at.

## Limits (say them if asked)

- Police reports show reported crime, not all crime.
- About half of the crimes against persons have no location in the public data. The city hides it to protect victims. The map shows the share hidden.
- The newest 14 days of reports are left out because they are still coming in.
- A score describes a block or a route at a time. It never describes a neighborhood or the people in it.
