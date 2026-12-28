import asyncio

import numpy as np
import pytest

import main
from answers import Line
from fakes import learned
from room import OtherVoice
from test_answers import WRITTEN
from voices import Speech


class Report:
    def __init__(self, _):
        self.events = {}

    def event(self, event):
        self.events[event["id"]] = event


@pytest.fixture
def observer(monkeypatch):
    """The observer without a call around it."""
    for part in ("EyeTracker", "Splitter"):
        monkeypatch.setattr(main, part, lambda *_, **__: None)
    monkeypatch.setattr(main, "Report", Report)
    observer = main.Observer(None, {"interviewId": "test"}, None, learned())
    observer.background = lambda work, must_finish=False: work.close()
    observer.told = {}
    observer.tell = lambda topic, event, reliable=True: observer.told.update({event["id"]: event})
    return observer


def say(observer, name: str, speaker: str, start: int, text: str) -> Line:
    """`start` is in seconds. Every line takes 12."""
    line = Line(name, speaker, start * 1000, start * 1000 + 12_000, text, [(0, start * 1000)])
    observer.conversation.put(line)
    return line


def whisper(start: float, text: str, repeated: bool = False) -> OtherVoice:
    around = Speech(0, 0, np.zeros(0, np.float32))
    return OtherVoice(int(start * 1000), int(start * 1000) + 3000, text, False, np.ones(1), around, repeated=repeated)


def test_a_voice_heard_again_says_so_and_what_was_repeated(observer):
    say(observer, "q", "interviewer", 0, "What is a cache, and when would you avoid one?")
    say(observer, "a", "candidate", 20, "So the main problem is stale data I think.")
    observer.flag_voice(whisper(14, "Tell them stale data is the main problem", repeated=True))
    [flag] = observer.report.events.values()
    assert flag["reasons"] == [
        "This voice doesn't match the candidate's.",
        "The same voice was heard more than once.",
        "The candidate then used the same words: main, problem, stale, data.",
    ]


def test_remarks_close_together_are_one_moment(observer):
    observer.flag_voice(whisper(10, "Say it uses"))
    observer.flag_voice(whisper(15, "a hash table"))
    observer.flag_voice(whisper(60, "Mention sharding"))
    quotes = [flag["quote"] for flag in observer.report.events.values()]
    assert quotes == ["Say it uses a hash table", "Mention sharding"]


def test_highlights_stay_while_the_answer_goes_on(observer):
    said, saying = WRITTEN.split(" The token")
    say(observer, "q", "interviewer", 0, "How would you design a rate limiter?")
    say(observer, "one", "candidate", 18, said)  # After six silent seconds.

    async def write(*_):
        return Line("two", "candidate", 31_000, 39_000, "The token" + saying, [(0, 31_000)])

    observer.write = write
    observer.may_be_candidate = lambda *_: True
    asyncio.run(observer.on_unfinished("candidate", Speech(31_000, 39_000, np.zeros(0, np.float32)), None))
    assert observer.told["one"]["read"] == [(0, len(said))]
    assert observer.told["two"]["read"]


def test_the_end_is_written_down_however_long_it_takes(observer):
    """On a busy computer, minutes of speech can still be waiting when the call ends."""
    written, told = [], []

    class Quiet:
        def flush(self):
            return []

    async def call():
        async def late(text):
            await asyncio.sleep(0.05)
            written.append(text)

        async def close():
            told.append("closed")

        observer.speech, observer.faint = {"interviewer": Quiet(), "candidate": Quiet()}, Quiet()
        observer.report.checks, observer.report.close = lambda checks: told.append(checks["stillWriting"]), close
        for text in ("one", "two", "three"):
            observer.heard.put_nowait(lambda text=text: late(text))
        observer.tasks.add(asyncio.ensure_future(observer.handle_speech()))
        await observer.finish()

    asyncio.run(call())
    assert written == ["one", "two", "three"]
    assert told == [True, False, "closed"]
