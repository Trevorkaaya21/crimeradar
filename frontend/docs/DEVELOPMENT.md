# Development guide

How the frontend is built, how to change it, and how to test it.

## Set up

You need Node 24 (22.18 or newer also works) and npm. You do not need Python for the app. You need it only for `scripts/contrast.py`.

```bash
cd frontend
npm ci
npm run dev                 # http://localhost:5173, uses the hosted API
```

| Command | What it does |
|---|---|
| `npm run dev` | Vite dev server with hot reload |
| `npm run typecheck` | `tsc --noEmit` (strict, no unused code) |
| `npm test` | `node --test "tests/*.test.ts"` |
| `npm run build` | typecheck, then a production build in `dist/` (two pages: the app and `simulator.html`) |
| `npm run preview` | serve `dist/` on port 4173 |
| `python -I scripts/contrast.py` | WCAG contrast of 84 color pairs. It exits with 1 if a pair fails |

Environment variables (put them in `frontend/.env.local`, or in front of the command):

| Variable | Default | Use |
|---|---|---|
| `VITE_API_BASE` | `https://crimeradar-0dvf.onrender.com` | The API. For a local one use `http://localhost:8000` (see [backend/README.md](../../backend/README.md)) |
| `VITE_SATELLITE_TILES` | none | A `{z}/{x}/{y}` tile URL you may use. With none, the Satellite choice is hidden |
| `VITE_SATELLITE_ATTRIBUTION` | none | The credit for those tiles |

The hosted API allows any origin (CORS), so the dev server needs no proxy.

## How it fits together

```
 App.tsx ── owns the map (useMapBoot → MapController), the tabs, the trip, survival mode
   │
   ├── Panel ─ one screen at a time: EasyHome · ExploreView · DirectionsView · ParkingView · AssistantView · WalkView · PlacesView · AlertsView
   │            │
   │            ├── lib/exploreStore.ts   lens, day type, hour, layer: shared by Home, the crime map and the map tools
   │            ├── lib/heatmap.ts        loads blocks from /api/risk/heatmap, keeps the last 24 answers
   │            └── api.ts                the one place that talks to the API
   │
   └── MapController (lib/map/controller.ts) draws the data: risk blocks, routes, pins, blips
```

- **A screen draws on the map in an effect and cleans up in the cleanup of that effect.** `ExploreView` calls `ctrl.setRisk(data)` and clears it when it closes.
  Do the same in a new screen, or the next screen starts with the old layers.
- **`context.ts`** has `useApp()`: the map controller, the model info from `/api/risk/meta`, the landmarks, your places and settings, `toast()`, `locate()` and `startPick()`.
- **`lib/storage.ts`** keeps settings, places and trips in `localStorage`. Every read and write is in a `try`, so a blocked store never breaks the app.
- **Time is Seattle time.** `lib/clock.ts` converts to the hour and the day type (weekday or weekend) of Seattle. The API wants hour 0 to 23 and `dayType`.
- **Blocks.** The grid is 0.002° tall and 0.003° wide, and a block is numbered `row * 100 + col`. `lib/blocks.ts` has the same formula as the API, so the app can find the block under a point.

## The API client (`src/api.ts`)

- Every endpoint is a typed function: `api.riskMeta()`, `api.heatmap(...)`, `api.routes(...)`, `api.parking(...)`, `api.assistant(...)` and so on.
  Point queries are POST requests with a JSON body, as the API wants. A web address never holds a coordinate.
- **The free host sleeps.** A network error or a gateway error (502, 503, 504 with no JSON) is tried again with a growing wait, for up to 110 seconds.
  `useServerState()` says `waking`, `awake`, `down` or `demo`, and `ServerBanner` shows it. A request that waits has a timeout of 60 seconds.
- **Saved answers.** With `?demo=1`, or after the wake-up wait fails, `demoKey()` maps a request to a file in `public/demo-data/`.
  To record them again run `python3 demo-ui/scripts/record_demo_data.py`, then copy `demo-ui/public/demo-data/` to `frontend/public/demo-data/`.
- **To add an endpoint:** write the types from the guide in `backend/API_GUIDE.md` and from the answer of the API, add a typed function to `api`,
  add its saved answer to `demoKey()` and the recorder, then use it in a screen.

## The map (`src/lib/map/`)

- `style.ts` has the palettes (day and dusk), the score ramps, the route colors and the layers that CrimeRadar adds to the OpenFreeMap "positron" style.
- `controller.ts` is the only code that touches MapLibre. Screens call its methods (`setRisk`, `setRiskMode`, `setBlips`, `drawRoutes`, `setParking`, `setArea`, `setEndpoints`, `fit`, `flyTo`).
- The light follows the hour: `ctrl.setDark(isDarkHour(hour))` (dusk from 6 PM to 6 AM).

## Styles

Plain CSS with variables, in this order (`main.tsx`): `app.css` (tokens and base), `crimeradar.css`, `easy.css`, `theme.css` (paper and spruce refinements),
`controls.css` (tabs, legend, map controls), `panel.css` (folds, highlights, route cards), `dial.css` (time card, keys, dial), `companion.css` (Walk with me), `team.css` (the screens on the team API).
A later file wins when the weight is the same. Use the variables. Do not write a color in a component.
After any color change run `python -I scripts/contrast.py` and add a pair for each new text or background color.

## Tests

`npm test` runs `tests/*.test.ts` with the Node test runner. Node strips the types, so the files under test must follow three rules:

1. Import other `src` files at run time with the `.ts` ending (`import { x } from './geo.ts'`). `import type` is erased and needs no ending.
2. No parameter properties (`constructor(private x: T)`), no `enum`, no `namespace`.
3. No React and no DOM in a file that a test imports. Put the logic in `lib/` and keep the component thin.

| Test file | What it covers |
|---|---|
| `blocks.test.ts` | The block of a point (row and column), the high blocks of a heatmap, the counts and the radar blips |
| `clock.test.ts` | Seattle hour and day type (also at a day change), the parts of the day, the 12-hour labels, the departure time for the API |
| `dial.test.ts` | The angle of an hour, the hour at an angle, the wedges, the turn to the shortest way round |
| `insights.test.ts` | The text of the highlight cards from the model info, the lens and the counts |
| `trip.test.ts` | The turns of an API route as guidance steps, and the stretches of the route by level |
| `danger.test.ts` | When the warning comes (120 m before a high stretch), once for each stretch, the wait between warnings |
| `walk.test.ts`, `companion.test.ts`, `speech.test.ts` | Walk with me, the companion's words, and listening |
| `nav.test.ts` | How a change of screen changes the browser history, so that Back stays short |

The screens have no component tests. Check a change by hand: `npm run dev`, then open `/?demo=1` (the same answers every time) and the live app.
Check the layout at 1280 px, 768 px, 414 px and 320 px, and use the keyboard (Tab, the arrow keys on the dial, Enter and Space).

## Work together

The team rules are in the [root README](../../README.md#repository-layout-and-who-owns-what): a branch and a pull request for every change, reviewed by one teammate. CI runs the tests on every pull request.
Run `npm test`, `npm run build` and the contrast script before you push.
