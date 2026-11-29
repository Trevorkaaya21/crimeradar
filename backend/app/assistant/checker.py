"""The number checker: every number in an answer must come from the scoring API's facts.

A language model can write a friendly answer, but it can also invent "12 minutes" or "40% safer".
Before an answer is shown, `check()` pulls out every number, percent, distance and clock time and looks
for it among the facts the scoring API produced for this question. It also blocks wording that
stigmatizes places ("dangerous neighborhood", "bad area") or overclaims ("40% safer", "completely
safe"): the app talks about reports along a route at a time, not about safety guarantees or the people
who live somewhere.

If anything fails, the assistant asks the model to rewrite once with the problems listed, and if it
still fails, it shows the template answer (built only from facts) instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# kind -> how close a quoted number must be to a fact to count as the same number
TOLERANCE = {"minutes": 0.0, "percent": 1.0, "km": 0.05, "meters": 25.0, "count": 0.0, "score": 0.0,
             "time": 0.0, "number": 0.0}
UNIT_KIND = [
    (r"%|percent|per cent", "percent"),
    (r"min(?:ute)?s?\b", "minutes"),
    (r"km\b|kilomet(?:er|re)s?", "km"),
    (r"m\b|met(?:er|re)s?\b", "meters"),
    (r"(?:reports?|incidents?|crimes?|robber(?:y|ies)|assaults?|thefts?|spots?|lots?|routes?|places?|blocks?)\b",
     "count"),
    (r"(?:/|out of )\s?100\b|points?\b", "score"),
]
SMALL_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
               "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30}
STIGMA = re.compile(
    r"\b(dangerous|bad|sketchy|shady|rough|unsafe|scary|ghetto|seedy|crime[- ]ridden|no[- ]go)\s+"
    r"(neighbou?rhoods?|areas?|parts? of town|places?|streets?|blocks?|people|residents?|community)\b"
    r"|\b(avoid|stay away from)\s+(that|this|the)\s+(neighbou?rhood|area|part of town)\b", re.I)
# Claims the data can't support: crime reports measure exposure, not safety.
OVERCLAIM = re.compile(
    r"\b\d+\s?%\s+(safer|less dangerous|more dangerous|riskier)\b"
    r"|\b(completely|totally|perfectly|100%|guaranteed|definitely)\s+safe\b|\bno risk\b|\bguarantee[sd]?\b", re.I)
TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)", re.I)
# "16 fewer reports" is a count too: allow a comparison word between the number and its unit.
NUM_RE = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)(?![\w.]*\d)\s*(?:(?:more|fewer|less|extra|additional|longer|"
                    r"shorter|lower|higher)\s+)?(" + "|".join(p for p, _ in UNIT_KIND) + r")?", re.I)
ROUTE_ID = re.compile(r"\b([RP]\d)\b")


@dataclass
class Facts:
    """Numbers the answer may use, by kind, plus route ids and any extra text the answer may quote."""
    values: dict[str, set[float]] = field(default_factory=dict)
    route_ids: set[str] = field(default_factory=set)
    times: set[int] = field(default_factory=set)       # minutes after midnight

    def add(self, kind: str, value) -> None:
        if value is None:
            return
        if kind == "time":
            self.times.add(int(value))
            return
        self.values.setdefault(kind, set()).add(float(value))

    def add_text(self, text: str) -> None:
        """Numbers inside a sentence the API wrote (explanation, data notes) are facts too."""
        for m in TIME_RE.finditer(text):
            self.add("time", _clock(m))
        for raw, unit in NUM_RE.findall(text):
            self.add(_kind(unit), _num(raw))

    def allows(self, kind: str, value: float) -> bool:
        kinds = [kind] if kind != "number" else list(self.values)
        for k in kinds:
            tol = TOLERANCE.get(k, 0.0)
            if any(abs(value - v) <= tol + 1e-9 for v in self.values.get(k, ())):
                return True
        # an unlabelled number may be any fact; a "count" may also be a plain number fact
        return kind == "count" and any(abs(value - v) < 1e-9 for v in self.values.get("number", ()))


@dataclass
class CheckResult:
    passed: bool
    checked: int
    unsupported: list[str]
    stigma: list[str]

    def to_dict(self) -> dict:
        return {"passed": self.passed, "checkedNumbers": self.checked, "unsupported": self.unsupported,
                "flaggedWording": self.stigma}

    def feedback(self) -> str:
        parts = []
        if self.unsupported:
            parts.append("These numbers are not in FACTS: " + ", ".join(self.unsupported))
        if self.stigma:
            parts.append("Do not use these words (say 'lower crime exposure' or 'fewer reports' instead, and never "
                         "describe places or people as dangerous): " + ", ".join(self.stigma))
        return ". ".join(parts)


def _num(raw: str) -> float:
    return float(raw.replace(",", ""))


def _kind(unit: str | None) -> str:
    if not unit:
        return "number"
    for pattern, kind in UNIT_KIND:
        if re.fullmatch(pattern, unit.strip(), re.I):
            return kind
    return "number"


def _clock(m: re.Match) -> int:
    hour, minute = int(m.group(1)) % 12, int(m.group(2) or 0)
    if m.group(3).lower().startswith("p"):
        hour += 12
    return hour * 60 + minute


def check(answer: str, facts: Facts, question: str = "") -> CheckResult:
    unsupported: list[str] = []
    checked = 0
    text = answer
    for m in list(TIME_RE.finditer(text)):
        checked += 1
        if _clock(m) not in facts.times:
            unsupported.append(m.group(0))
    text = TIME_RE.sub(" ", text)
    for m in ROUTE_ID.finditer(text):
        if m.group(1) not in facts.route_ids:
            unsupported.append(m.group(0))
    text = ROUTE_ID.sub(" ", text)
    question_numbers = {_num(n) for n, _ in NUM_RE.findall(TIME_RE.sub(" ", question))}
    for m in NUM_RE.finditer(text):
        raw, unit = m.group(1), m.group(2)
        value, kind = _num(raw), _kind(unit)
        checked += 1
        if facts.allows(kind, value) or (kind == "number" and value in question_numbers):
            continue
        unsupported.append(m.group(0).strip())
    for word, value in SMALL_WORDS.items():
        for m in re.finditer(rf"\b{word}\s+(minutes?|min|percent|reports?|incidents?|blocks?)\b", answer, re.I):
            checked += 1
            if not facts.allows(_kind(m.group(1)), value):
                unsupported.append(m.group(0))
    stigma = [m.group(0) for m in STIGMA.finditer(answer)] + [m.group(0) for m in OVERCLAIM.finditer(answer)]
    return CheckResult(not unsupported and not stigma, checked, unsupported, stigma)
