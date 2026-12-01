"""Understand a trip question: what the person wants (intent) and the trip details (slots).

Rules handle the common phrasings with no model at all. When the local model is available it reads
anything the rules miss. Follow-ups ("what if I leave at 11?", "by bike?") only change the slots they
mention; the rest come from the previous turn's `context`, which the app sends back (the server
keeps nothing).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from . import llm

INTENTS = ("route", "best_time", "area", "parking", "help")


@dataclass
class Slots:
    intent: str = "route"
    origin: str | None = None          # place name as typed
    destination: str | None = None
    mode: str = "walk"
    preference: str = "balanced"
    leave_at: str | None = None        # ISO local time
    lens: str = "walk"
    parsed_by: str = "rules"
    changed: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


TIME_RE = re.compile(r"\b(?:at|around|by|for)?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?(?=\b|\s|$)", re.I)
EVENING_WORDS = {"tonight", "late tonight", "this evening", "evening", "night", "tonight late"}
WORD_TIMES = {"tonight": 21, "this evening": 19, "evening": 19, "late tonight": 23, "midnight": 0, "noon": 12,
              "this morning": 8, "morning": 8, "this afternoon": 15, "afternoon": 15, "after work": 18,
              "late night": 23, "night": 22}


def parse_time(text: str, now: datetime) -> str | None:
    t = text.lower()
    day = now
    if "tomorrow" in t:
        day = now + timedelta(days=1)
    m = re.search(r"\bin (\d{1,2}|an?|one|two|three) (hours?|hrs?|minutes?|mins?)\b", t)
    if m:
        n = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}.get(m.group(1)) or int(m.group(1))
        delta = timedelta(hours=n) if m.group(2).startswith(("h",)) else timedelta(minutes=n)
        return (now + delta).replace(second=0, microsecond=0).isoformat(timespec="minutes")
    if re.search(r"\b(right now|now|asap|immediately)\b", t):
        return now.replace(second=0, microsecond=0).isoformat(timespec="minutes")
    for m in TIME_RE.finditer(t):
        hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "")
        if not ampm and m.group(2) is None and not re.search(rf"\b(at|around|by)\s*{m.group(1)}\b", t):
            continue  # a bare number ("3 blocks") is not a time
        if hour > 23 or minute > 59 or (ampm and hour > 12):
            continue
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        candidates = [hour] if ampm or hour == 0 or hour >= 12 else [hour, hour + 12]  # "at 9": next 9 am or 9 pm
        times = [day.replace(hour=h, minute=minute, second=0, microsecond=0) for h in candidates]
        if "tomorrow" not in t:
            times = [w if w >= now - timedelta(minutes=30) else w + timedelta(days=1) for w in times]
        return min(times).isoformat(timespec="minutes")
    for words, hour in sorted(WORD_TIMES.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{words}\b", t):
            when = day.replace(hour=hour, minute=0, second=0, microsecond=0)
            if "tomorrow" not in t and when < now - timedelta(minutes=30):
                # "Tonight" asked at 10:15 pm means now, not tomorrow night (it used to jump a day).
                if words in EVENING_WORDS and now.hour >= 17 and day.date() == now.date():
                    when = now.replace(second=0, microsecond=0)
                else:
                    when += timedelta(days=1)
            return when.isoformat(timespec="minutes")
    return None


_STOP = r"(?=\s+(?:at|around|by|tonight|tomorrow|this|on|in|now|right now|after|before|if|when|and|but|walking|biking|cycling|by bike|on foot)\b|[?.!,]|$)"
FROM_TO = [
    re.compile(rf"\bfrom\s+(?P<o>.+?)\s+to\s+(?P<d>.+?){_STOP}", re.I),
    re.compile(rf"\b(?:to|for)\s+(?P<d>.+?)\s+from\s+(?P<o>.+?){_STOP}", re.I),
    re.compile(rf"\bbetween\s+(?P<o>.+?)\s+and\s+(?P<d>.+?){_STOP}", re.I),
    re.compile(rf"^(?:is it safe to |can i |should i |how do i |what'?s the safest way to )?(?:walk|bike|cycle|get|go|head)\s+(?P<o>.+?)\s+to\s+(?P<d>.+?){_STOP}", re.I),
    re.compile(rf"^(?P<o>[A-Za-z][\w .'&-]+?)\s+(?:to|->|→)\s+(?P<d>[A-Za-z][\w .'&-]+?){_STOP}", re.I),
]
TO_ONLY = re.compile(rf"\b(?:to|towards?|get to|reach|walk to|bike to|going to|go to|head to|(?:leave|head|set off|start out|depart) for)\s+(?P<d>.+?){_STOP}", re.I)
AREA = re.compile(r"\b(?:is|how(?:'s| is)?|what about|how about)\s+(?P<p>[A-Za-z][\w .'&/-]+?)"
                  r"(?=\s+(?:safe|busy|like|at|around|tonight|this|after|in the|on)\b|\s*[?.!]|$)", re.I)
# "park" as a verb: lower case, or capitalised only at the start ("Park near ..."), so place names like
# "Green Lake Park at 9pm" are not parking requests; "at" must be followed by a place, not a time.
PARK = re.compile(rf"(?:^[Pp]|(?<![A-Za-z])p)ark(?:ing)?\s+(?:near|by|around|close to|at)\s+"
                  rf"(?P<p>(?!\d|tonight|noon|midnight|night\b)[A-Za-z].+?){_STOP}")


def _clean_place(text: str | None) -> str | None:
    if not text:
        return None
    text = re.sub(r"^(?:the|my)\s+", "", text.strip(" ,.?!'\""), flags=re.I)
    text = re.sub(r"\s+(?:please|safely|tonight|today)$", "", text, flags=re.I)
    first = text.lower().split()[0] if text.split() else ""
    if text.lower() in {"it", "this", "that", "there", "safe", "ok", "okay"} or first in {
            "walking", "biking", "cycling", "driving", "bike", "foot", "leaving", "later", "earlier", "now"}:
        return None   # "what about walking instead" is a follow-up, not a place
    return text or None


def parse_rules(message: str, now: datetime, previous: Slots | None = None) -> Slots:
    s = Slots(**{k: v for k, v in (previous.to_dict() if previous else {}).items() if k not in ("changed", "parsed_by")})
    t = message.strip()
    low = t.lower()
    changed = []

    if re.search(r"\b(bike|biking|cycle|cycling|bicycle)\b", low):
        s.mode, s.lens = "bike", "walk"; changed.append("mode")
    elif re.search(r"\b(walk|walking|on foot|stroll)\b", low):
        s.mode = "walk"; changed.append("mode")
    if re.search(r"\b(fastest|quickest|shortest|in a hurry)\b", low):
        s.preference = "fastest"; changed.append("preference")
    elif re.search(r"\b(safest|safer|safe as possible|avoid)\b", low):
        s.preference = "safer"; changed.append("preference")

    if (m := PARK.search(t)) or re.search(r"\b(park my car|where (?:should|can) i park|parking)\b", low):
        s.intent, s.lens = "parking", "park"
        if m:
            s.destination = _clean_place(m.group("p"))
            changed.append("destination")
    elif re.search(r"\b(when should i (?:leave|go)|best time|what time should|safest time)\b", low):
        s.intent = "best_time"
    elif re.search(r"\b(help|what can you do)\b", low) and len(low) < 40:
        s.intent = "help"

    for pat in FROM_TO:
        if (m := pat.search(t)):
            s.origin, s.destination = _clean_place(m.group("o")), _clean_place(m.group("d"))
            changed += ["origin", "destination"]
            if s.intent not in ("parking", "best_time"):
                s.intent = "route"
            break
    else:
        if s.intent != "parking" and (m := TO_ONLY.search(t)) and not re.match(r"^(?:what if|how about)", low):
            s.destination = _clean_place(m.group("d")); changed.append("destination")
            if s.intent == "help":
                s.intent = "route"
        elif s.intent in ("route", "area") and (m := AREA.search(t)) and _clean_place(m.group("p")):
            s.destination, s.intent, s.origin = _clean_place(m.group("p")), "area", None
            changed.append("destination")

    when = parse_time(t, now)
    if when:
        s.leave_at = when; changed.append("leave_at")
    s.changed, s.parsed_by = changed, "rules"
    return s


SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": list(INTENTS)},
        "origin": {"type": ["string", "null"]},
        "destination": {"type": ["string", "null"]},
        "mode": {"type": "string", "enum": ["walk", "bike"]},
        "preference": {"type": "string", "enum": ["fastest", "balanced", "safer"]},
        "leave_at": {"type": ["string", "null"], "description": "ISO local time YYYY-MM-DDTHH:MM or null"},
    },
    "required": ["intent", "origin", "destination", "mode", "preference", "leave_at"],
}


def parse_llm(message: str, now: datetime, previous: Slots | None) -> Slots:
    prev = previous.to_dict() if previous else {}
    system = (
        "Extract trip details for a Seattle walking/biking safety app. intent: route (how to get from A to B), "
        "best_time (when to leave), area (how a place is at some time), parking (where to park near a place), "
        "help. Keep place names exactly as written. If the message is a follow-up, keep the previous values "
        "for anything it does not change. Times are Seattle local; resolve 'tonight', 'at 9' (evening), "
        f"'in 2 hours' relative to now = {now.isoformat(timespec='minutes')} ({now:%A})."
    )
    user = f"Previous: {prev or 'none'}\nMessage: {message}"
    out = llm.chat_json([{"role": "system", "content": system}, {"role": "user", "content": user}], SCHEMA,
                        temperature=0.0, timeout=30, max_tokens=150)
    s = Slots(**{k: v for k, v in prev.items() if k not in ("changed", "parsed_by")}) if prev else Slots()
    changed = [k for k in SCHEMA["required"] if out.get(k) != prev.get(k)]
    for k in SCHEMA["required"]:
        if out.get(k) is not None or k in ("origin", "destination", "leave_at") and k in changed and not prev.get(k):
            setattr(s, k, out.get(k))
    s.lens = "park" if s.intent == "parking" else "walk"
    s.changed, s.parsed_by = changed, "model"
    return s


def parse(message: str, now: datetime, previous: Slots | None = None) -> Slots:
    """Rules first; the local model fills in when the rules can't find where the person is going."""
    rules = parse_rules(message, now, previous)
    if rules.destination or rules.intent == "help" or not llm.available():
        return rules
    try:
        model = parse_llm(message, now, previous)
    except llm.LLMUnavailable:
        return rules
    if model.leave_at:
        try:
            datetime.fromisoformat(model.leave_at)
        except ValueError:
            model.leave_at = rules.leave_at
    return model if model.destination else rules
