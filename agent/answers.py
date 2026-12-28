"""Follows the conversation, and works out when an answer sounds read out.

The main evidence is the wording. People who are talking use small everyday words all the time,
such as "like", "just" or "that's", while written text hardly has any. What the candidate did
while they spoke counts too: where they looked, a long pause, or leaving the window.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import accumulate
from statistics import median
from typing import Literal

from eyes import Seen, lines_followed
from transcribe import HESITATIONS, WORD, words

FILLER_PHRASES = {("you", "know"), ("i", "mean"), ("sort", "of"), ("kind", "of")}
# "I had had enough" and "no, no" are not restarts.
FINE_TWICE = {"that", "had", "very", "no", "yeah", "really"}


@dataclass
class Line:
    id: str
    speaker: Literal["interviewer", "candidate"]
    start_ms: int
    end_ms: int
    text: str
    times: list[tuple[int, int]] = field(default_factory=list)
    """Where each bit of the text starts, and when it was said."""

    def after(self, ms: int) -> str:
        """The part that was said after this moment."""
        return self.text[next((place for place, at in self.times if at >= ms), len(self.text)) :]


@dataclass
class Answer:
    question: str
    asked_ms: int | None
    lines: list[Line] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.lines[0].id

    @property
    def start_ms(self) -> int:
        return self.lines[0].start_ms

    @property
    def end_ms(self) -> int:
        return self.lines[-1].end_ms

    @property
    def text(self) -> str:
        return " ".join(line.text for line in self.lines)

    @property
    def silence_ms(self) -> int:
        """The longest silence before the answer got going, so a stalling "um" doesn't hide it."""
        if self.asked_ms is None:
            return 0
        longest, before, said = 0, self.asked_ms, 0
        for line in self.lines:
            longest = max(longest, line.start_ms - before)
            before, said = line.end_ms, said + len(words(line.text))
            if said >= 8:
                break
        return longest


class Conversation:
    """Groups lines into questions and answers. A line may still change while its speaker carries on."""

    def __init__(self) -> None:
        self._lines: dict[str, Line] = {}

    def put(self, line: Line) -> None:
        self._lines[line.id] = line

    def answers(self, unfinished: Line | None = None) -> list[Answer]:
        """All answers so far, counting a line that is still being said if there is one."""
        lines = self._lines | ({unfinished.id: unfinished} if unfinished else {})
        answers: list[Answer] = []
        question: list[Line] = []
        for line in lines.values():
            if line.speaker == "interviewer":
                # "Mm-hmm" or "right" while someone is answering doesn't start a new question.
                if len(words(line.text)) >= 4 or line.text.endswith("?"):
                    question.append(line)
                continue
            if question or not answers:
                asked = question[-1].end_ms if question else None
                answers.append(Answer(" ".join(part.text for part in question), asked))
                question = []
            answers[-1].lines.append(line)
        return answers


# How the answer is worded

EVERYDAY = set(
    "yeah yep yes no oh okay ok gonna wanna gotta kinda really just like maybe stuff thing things something anything "
    "whatever somebody someone actually basically definitely probably literally honestly obviously guess mean know "
    "think say said saying talk talking lot bit kind sort pretty little big cool great nice interesting exactly right "
    "sure well so now anyway got getting doing going trying very much too else let's that's there's what's".split()
)
CASUAL = set(
    "but because then do does did go goes get gets come see look want put out up back even still all every about around "
    "there here what why how people guys good bad hard you if it's don't didn't doesn't can't won't isn't wasn't "
    "couldn't wouldn't i'm i've i'd i'll you're you've we're we've they're they've".split()
)
# Fitted on 45,000 words of engineers talking on podcasts and 60,000 words written by ChatGPT.
HESITATION, SPOKEN, SOMETIMES, LONG, OTHER = -3.0, -3.0, -1.2, 0.8, 0.2
SHORTEST_PASSAGE = 25


@dataclass
class Word:
    text: str
    line: int
    start: int
    end: int  # Takes in the full stop, if there is one.
    ends_sentence: bool


@dataclass
class Passage:
    """Words in a row that are more like writing than talking."""

    first: int
    last: int
    points: float


def said_words(lines: list[Line]) -> list[Word]:
    said = []
    for number, line in enumerate(lines):
        for found in WORD.finditer(line.text.lower()):
            stop = found.end() < len(line.text) and line.text[found.end()] in ".?!"
            said.append(Word(found[0].replace("’", "'"), number, found.start(), found.end() + stop, stop))
        if said:
            said[-1].ends_sentence = True
    return said


def _hesitates(said: list[Word], at: int) -> bool:
    word, before = said[at].text, said[at - 1].text if at else ""
    restart = word == before and word not in FINE_TWICE
    return word in HESITATIONS or restart or (before, word) in FILLER_PHRASES


def _points(said: list[Word]) -> list[float]:
    points = []
    for at, word in enumerate(said):
        if _hesitates(said, at):
            points.append(HESITATION)
        elif word.text in EVERYDAY:
            points.append(SPOKEN)
        elif word.text in CASUAL:
            points.append(SOMETIMES)
        else:
            points.append(LONG if len(word.text) >= 9 else OTHER)
    return points


def written_like(answer: Answer) -> float:
    passages = written_passages(said_words(answer.lines), 0)
    return passages[0].points if passages else 0


def written_passages(said: list[Word], least: float) -> list[Passage]:
    """The passages worded most like writing, strongest first. A natural start doesn't hide them."""
    points, found = _points(said), []
    parts = [(0, len(points))]
    while parts:
        begin, end = parts.pop()
        best, run, first = Passage(begin, begin, 0), 0.0, begin
        for at in range(begin, end):
            run += points[at]
            if run <= 0:
                run, first = 0.0, at + 1
            elif run > best.points:
                best = Passage(first, at, run)
        if best.points >= least and best.last - best.first + 1 >= SHORTEST_PASSAGE:
            found.append(best)
            parts += [(begin, best.first), (best.last + 1, end)]
    return sorted(found, key=lambda passage: -passage.points)


def _whole_sentences(said: list[Word], passage: Passage) -> Passage:
    """Takes in the rest of the first and last sentence too, unless that part is clearly just talking."""
    points, first, last = _points(said), passage.first, passage.last

    def same_style(rest: list[int]) -> bool:
        so_far = list(accumulate(points[at] for at in rest))
        # One everyday word is fine, as in "and so the cache expires".
        return not any(_hesitates(said, at) for at in rest) and (not rest or min(so_far) >= -3.5 and so_far[-1] >= -2.5)

    begin = next((at for at in range(first, 0, -1) if said[at - 1].ends_sentence), 0)
    end = next(at for at in range(last, len(said)) if said[at].ends_sentence)
    if same_style(list(range(first - 1, begin - 1, -1))):
        first = begin
    if same_style(list(range(last + 1, end + 1))):
        last = end
    return Passage(first, last, passage.points)


# What the candidate did

LONG_PAUSE_MS = 4000


def pause_reason(answer: Answer, earlier: list[Answer]) -> str | None:
    silence = answer.silence_ms
    before = [a.silence_ms for a in earlier if a.asked_ms is not None]
    seconds = f"{silence / 1000:.0f} seconds"

    # Waiting for a tool to write each answer gives pauses that are oddly alike.
    recent = [*before[-2:], silence]
    if len(recent) == 3 and min(recent) >= 2000 and max(recent) - min(recent) <= 600:
        return f"Waited about {seconds} before each of the last 3 answers."
    if silence < LONG_PAUSE_MS:
        return None
    # Their usual pause is shown, not used to excuse this one: waiting every time is a sign too.
    usual = f" Their usual pause is {median(before) / 1000:.1f} seconds." if len(before) >= 3 else ""
    return f"Silent for {seconds} before answering.{usual}"


def away_reason(answer: Answer, away: list[tuple[int, int]]) -> str | None:
    """`away` holds the times the candidate was out of the interview window."""
    since = answer.asked_ms if answer.asked_ms is not None else answer.start_ms
    spent = sum(max(0, min(end, answer.end_ms) - max(start, since)) for start, end in away)
    if spent < 2000:
        return None
    return f"Was out of the interview window for {spent / 1000:.0f} seconds of this answer."


@dataclass
class LookedOff:
    """A stretch of talking with the eyes mostly down or away from the screen."""

    start_ms: int
    end_ms: int
    share: float


LOOK_WINDOW_MS, MOSTLY_OFF = 12_000, 0.6


def looked_off(answer: Answer, seen: list[Seen]) -> LookedOff | None:
    """Only looks from while they were talking count, because people look away to think."""
    talking = [look for look in seen if any(line.start_ms <= look.at_ms <= line.end_ms for line in answer.lines)]
    off = [look.where in ("down", "away") for look in talking]
    start = end = None
    first = count = 0
    for last, look in enumerate(talking):
        count += off[last]
        while look.at_ms - talking[first].at_ms > LOOK_WINDOW_MS:
            count -= off[first]
            first += 1
        # The camera has to have been on for most of this time.
        full = look.at_ms - talking[first].at_ms > LOOK_WINDOW_MS - 500 and last - first >= 90
        if full and count >= MOSTLY_OFF * (last - first + 1):
            start = first if start is None else start
            end = last
    if start is None:
        return None
    share = sum(off[start : end + 1]) / (end + 1 - start)
    return LookedOff(talking[start].at_ms, talking[end].at_ms, share)


# Putting it together

# On its own, wording has to be clearer than when something else points the same way.
ALONE, SUPPORTED, WHILE_LOOKING_OFF = 12, 8, 4


@dataclass
class Signs:
    """What the candidate did that fits reading aloud."""

    reasons: list[str]
    looked_off: bool


@dataclass
class Reading:
    """Why an answer sounds read out, and which words do."""

    title: str
    reasons: list[str]
    said: list[Word]
    passages: list[Passage]

    def quote(self, answer: Answer) -> str:
        """How the strongest passage starts, as it stands in the transcript."""
        said = self.said[self.passages[0].first : self.passages[0].last + 1][:30]
        parts = []
        for number, line in enumerate(answer.lines):
            inside = [word for word in said if word.line == number]
            if inside:
                parts.append(line.text[inside[0].start : inside[-1].end])
        return " ".join(parts) + ("\u2026" if self.passages[0].last - self.passages[0].first >= 30 else "")

    def marks(self) -> dict[int, list[tuple[int, int]]]:
        """For each line of the answer, the character positions to highlight."""
        found: dict[int, list[tuple[int, int]]] = {}
        for passage in self.passages:
            for number in {word.line for word in self.said[passage.first : passage.last + 1]}:
                inside = [word for word in self.said[passage.first : passage.last + 1] if word.line == number]
                found.setdefault(number, []).append((inside[0].start, inside[-1].end))
        return {number: sorted(spots) for number, spots in found.items()}


def signs(answer: Answer, earlier: list[Answer], seen: list[Seen], away: list[tuple[int, int]]) -> Signs:
    since = answer.asked_ms if answer.asked_ms is not None else answer.start_ms
    off = looked_off(answer, seen)
    lines = lines_followed([look for look in seen if since <= look.at_ms <= answer.end_ms])
    did = [pause_reason(answer, earlier), away_reason(answer, away)]
    if off:
        seconds = (off.end_ms - off.start_ms) / 1000
        did.append(
            f"Looked down or away from the screen for {off.share * seconds:.0f} of {seconds:.0f} seconds while talking."
        )
    if lines:
        did.append(f"Eyes moved as if following {lines} lines of text: steadily across, then a quick jump back.")
    return Signs([reason for reason in did if reason], off is not None)


def sounds_read(answer: Answer, did: Signs, claude: str | None = None) -> Reading | None:
    """`claude` is why Claude thinks the wording sounds read, if it was asked and does."""
    said = said_words(answer.lines)
    needed = WHILE_LOOKING_OFF if did.looked_off else SUPPORTED if did.reasons or claude else ALONE
    if did.reasons and claude:
        needed = WHILE_LOOKING_OFF
    passages = [_whole_sentences(said, passage) for passage in written_passages(said, needed)]
    if not passages:
        return None
    count = passages[0].last - passages[0].first + 1
    wording = f"{count} words in a row are worded like writing, with almost no small talking words"
    reasons = [*did.reasons, f"{wording} such as \u201clike\u201d or \u201cjust\u201d."]
    if claude:
        reasons.append(claude)
    if not did.reasons:
        reasons.append("Nothing they did points to reading, so it could also be an answer they prepared.")
    title = "This answer sounds read out" if did.reasons else "Sounds read out or rehearsed"
    return Reading(title, reasons, said, passages)


# Used when Claude isn't there to write one about the answer itself. Each needs first-hand memory.
FOLLOW_UPS = [
    "When did you last do this yourself, and what went wrong?",
    "What did you try first that didn't work?",
    "Who disagreed with that choice, and what was their reason?",
    "What would you do differently if you did it again today?",
]
