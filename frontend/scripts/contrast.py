"""WCAG contrast check for the CrimeRadar "paper and spruce" colors (see docs/DESIGN.md).
Run it from the repository root after any color change: python -I apps/web/scripts/contrast.py
It prints every pair and exits with 1 if a pair is below its minimum (4.5:1 for text, 3:1 for focus rings)."""


def lin(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def rgb(hex_color: str):
    h = hex_color.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def lum(hex_color: str) -> float:
    r, g, b = rgb(hex_color)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def over(fg: str, alpha: float, bg: str) -> str:
    f, b = rgb(fg), rgb(bg)
    return '#' + ''.join(f'{round(f[i] * alpha + b[i] * (1 - alpha)):02x}' for i in range(3))


def ratio(fg: str, bg: str) -> float:
    a, b = lum(fg), lum(bg)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


PANEL, CARD, GREET = '#fbf7ef', '#fffdf8', '#f6efe0'  # GREET: the paper of the Day Dial card
INK, INK2, INK3 = '#2a2118', '#594c3e', '#6d604f'
SPRUCE, SPRUCE_HOVER, CREAM = '#1f5a46', '#174a39', '#fbf7ef'
BROWN = '#4a341c'  # the warm tint used for surface-2 / surface-3 (rgba(74,52,28,a))

pairs = [
    ('text on panel', INK, PANEL, 4.5),
    ('text on card', INK, CARD, 4.5),
    ('text-2 on panel', INK2, PANEL, 4.5),
    ('text-2 on card', INK2, CARD, 4.5),
    ('text-3 on panel', INK3, PANEL, 4.5),
    ('text-3 on card', INK3, CARD, 4.5),
    ('text-3 on a stat tile (surface-2)', INK3, over(BROWN, 0.05, PANEL), 4.5),
    ('text-3 on a segmented control (surface-2)', INK3, over(BROWN, 0.05, PANEL), 4.5),
    ('text-2 on a chip count (surface-3)', INK2, over(BROWN, 0.09, CARD), 4.5),
    ('spruce text on panel', SPRUCE, PANEL, 4.5),
    ('spruce text on card', SPRUCE, CARD, 4.5),
    ('spruce text on brand-weak tile', SPRUCE, over(SPRUCE, 0.10, CARD), 4.5),
    ('cream on spruce (primary button, chip on, dock)', CREAM, SPRUCE, 4.5),
    ('cream on spruce hover', CREAM, SPRUCE_HOVER, 4.5),
    ('focus ring (UI, 3:1)', SPRUCE, PANEL, 3.0),
    ('text-2 on the Day Dial card', INK2, GREET, 4.5),
    ('spruce on the Day Dial card (the accent word of the greeting, "Now")', SPRUCE, GREET, 4.5),
    ('text on the Day Dial card', INK, GREET, 4.5),
    ('danger button text', '#fff6ea', '#b23a26', 4.5),
    ('danger button hover', '#fff6ea', '#a23220', 4.5),
    ('ok button text', '#f6fff0', '#2f7048', 4.5),
    ('ok button hover', '#f6fff0', '#28633f', 4.5),
    ('band color: morning (Day Dial, badge, chip)', '#2a1d00', '#ecc468', 4.5),
    ('band color: afternoon', '#10301f', '#b3d3c4', 4.5),
    ('band color: evening', '#3a1805', '#e59a72', 4.5),
    ('band color: night', '#f6ecd8', '#4b4036', 4.5),
    # The time keys on top of the Day Dial card: a name on a key that is not chosen, on a key the pointer is on, the "Now" badge, the focus ring.
    # (A chosen key is the band color with its ink: the four "band color" pairs above, and "cream on spruce" for a lens key.)
    ('time key: name on a key that is not chosen', INK, CARD, 4.5),
    ('time key: name, pointer on the morning key', INK, over('#ecc468', 0.24, CARD), 4.5),
    ('time key: name, pointer on the afternoon key', INK, over('#b3d3c4', 0.24, CARD), 4.5),
    ('time key: name, pointer on the evening key', INK, over('#e59a72', 0.24, CARD), 4.5),
    ('time key: name, pointer on the night key', INK, over('#4b4036', 0.24, CARD), 4.5),
    ('time key: the "Now" badge (dark ink on honey)', '#2a1d00', '#d9a441', 4.5),
    ('time key: focus ring on the Day Dial card (UI, 3:1)', SPRUCE, GREET, 3.0),
    ('text-3 on the Day Dial card (the hint under the words)', INK3, GREET, 4.5),
    # The Day Dial: an icon on a wedge that is not chosen (a picture: 3:1)
    ('dial icon, morning wedge not chosen', INK, over('#ecc468', 0.68, PANEL), 3.0),
    ('dial icon, afternoon wedge not chosen', INK, over('#b3d3c4', 0.68, PANEL), 3.0),
    ('dial icon, evening wedge not chosen', INK, over('#e59a72', 0.68, PANEL), 3.0),
    ('dial icon, night wedge not chosen', INK, over('#4b4036', 0.68, PANEL), 3.0),
    ('dial hour label (12 PM, 6 PM, 12 AM, 6 AM): text-2 on the paper disc', INK2, CARD, 4.5),
    ('dial hour label on the dusk half of the paper disc', INK2, over('#4b4036', 0.09, CARD), 4.5),
    ('dial: the red arc of the busiest hour (a picture: 3:1)', '#c8472f', CARD, 3.0),
    ('step number on its dark badge (Walk with me)', CREAM, INK, 4.5),
    ('highlight card: kicker text-3 on the card, hint spruce on the card', INK3, CARD, 4.5),
    ('fold: summary text-2 on the fold card', INK2, CARD, 4.5),
    ('Day Dial tag: busiest hour', '#a02e1a', over('#c8472f', 0.12, GREET), 4.5),
    ('Day Dial pill: Busiest: 8 PM (red ink on the card)', '#a02e1a', CARD, 4.5),
    ('weekday / weekend: text-2 on the pill', INK2, over(BROWN, 0.06, GREET), 4.5),
    # The screens that run on the team API
    ('Home: a button on hover (text-2 on brand-weak)', INK2, over(SPRUCE, 0.10, CARD), 4.5),
    ('Go somewhere: the better time (low ink on low-bg over the panel)', '#25663b', over('#3a8350', 0.13, PANEL), 4.5),
    ('Ask: an error message (high ink on high-bg over the panel)', '#a02e1a', over('#c8472f', 0.12, PANEL), 4.5),
    ('map legend: text-2 under the title', INK2, '#fdfaf3', 4.5),
    ('map legend: the note, text-3', INK3, '#fdfaf3', 4.5),
    ('map legend: low level badge', '#25663b', over('#3a8350', 0.13, '#fdfaf3'), 4.5),
    ('map legend: elevated level badge', '#85500e', over('#d98a2b', 0.16, '#fdfaf3'), 4.5),
    ('map legend: high level badge', '#a02e1a', over('#c8472f', 0.12, '#fdfaf3'), 4.5),
    ('server note: text-2 on the saved-demo paper (honey tint)', INK2, over('#d9a441', 0.12, '#fdfaf3'), 4.5),
    ('server note: text on the saved-demo paper', INK, over('#d9a441', 0.12, '#fdfaf3'), 4.5),
    ('server note: the API is down (high ink on a red tint)', '#a02e1a', over('#c8472f', 0.08, '#fdfaf3'), 4.5),
    # The screen tabs on the edge of the panel: the tabs that are not open are a darker paper
    ('tab label on tab paper', INK2, '#efe6d3', 4.5),
    ('tab label on tab paper, hover', INK, '#f6efdf', 4.5),
    ('status low', '#25663b', over('#3a8350', 0.13, CARD), 4.5),
    ('status elevated', '#85500e', over('#d98a2b', 0.16, CARD), 4.5),
    ('status high', '#a02e1a', over('#c8472f', 0.12, CARD), 4.5),
    ('practice badge (honey ink)', '#7a5410', over('#d9a441', 0.20, CARD), 4.5),
    ('juno bubble: Juno', INK, '#f1e7d2', 4.5),
    ('juno bubble: you', CREAM, SPRUCE, 4.5),
    ('toast text', '#fbf7ef', '#2a2118', 4.5),
    ('toast link', '#f0c36a', '#2a2118', 4.5),
    ('call: live label', '#25663b', PANEL, 4.5),
    ('call: muted button (cream on ink)', PANEL, INK, 4.5),
    ('survival text', '#fff4e6', '#1d1109', 4.5),
    ('survival link', '#f3d9a4', '#1d1109', 4.5),
    ('survival text on panel', '#fff4e6', over('#1d1109', 0.97, '#1d1109'), 4.5),
    ('MAP day: label on land', '#4a4a50', '#f4f3ef', 4.5),
    ('MAP day: label on park', '#4a4a50', '#cfe8bf', 4.5),
    ('MAP day: water label on water', '#244f78', '#a8d5f7', 4.5),
    ('MAP night: label on land', '#d6d9de', '#22262c', 4.5),
    ('MAP night: label on park', '#d6d9de', '#203328', 4.5),
    ('MAP night: water label on water', '#8fb7dd', '#152a40', 4.5),
    ('NAV turn banner text', '#ffffff', '#1c1c1e', 4.5),
    ('NAV End button', '#ffffff', '#ff3b30', 3.0),
    ('NAV Re-center', '#0a84ff', '#ffffff', 3.0),
    ('SIM text on bg', '#f6ecd8', '#1d1710', 4.5),
    ('SIM muted on bg', '#b9a98f', '#1d1710', 4.5),
    ('SIM muted on panel', '#b9a98f', over('#241c14', 0.86, '#1d1710'), 4.5),
    ('SIM accent on panel', '#7bbf8a', '#241c14', 4.5),
    ('SIM run button text', '#12301c', '#7bbf8a', 4.5),
    ('REPORT button text', '#fff6ea', '#2a2118', 4.5),
    ('REPORT button flag icon', '#ffb59f', '#2a2118', 3.0),
    ('REPORT chosen kind', '#fff6ea', '#2a2118', 4.5),
    ('REPORT 911 note on tint', '#a02e1a', over('#c8472f', 0.12, PANEL), 4.5),
    ('LIVE pin mark', '#ffffff', '#b23a26', 3.0),
    ('LIVE crime pin edge on map', '#ffffff', '#7a1f12', 3.0),
    ('SIGNIN demo note', '#2a2118', over('#1f5a46', 0.10, PANEL), 4.5),
]

bad = 0
for name, fg, bg, need in pairs:
    r = ratio(fg, bg)
    ok = r >= need
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {r:5.2f}  (need {need})  {name}   {fg} on {bg}")
print(f"\n{len(pairs) - bad} of {len(pairs)} pass")
raise SystemExit(1 if bad else 0)

