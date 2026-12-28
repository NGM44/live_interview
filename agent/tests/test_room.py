import numpy as np
import pytest

from fakes import after, learned, voice
from room import RoomCheck
from transcribe import Heard
from voices import RATE, Speech

NOBODY = Speech(0, 0, np.zeros(0, np.float32))


class Transcriber:
    text = "Say it uses a hash table"

    def hear(self, samples):
        return Heard(self.text, [])


@pytest.fixture
def transcriber():
    return Transcriber()


@pytest.fixture
def check(transcriber):
    return RoomCheck(learned(), transcriber)


def test_a_clearly_different_voice_is_reported_at_once(check):
    [helper] = check.hear(after(60_000, voice(210, 2, level=0.01)), NOBODY)
    assert (helper.start_ms, helper.end_ms, helper.quiet, helper.repeated) == (60_000, 62_000, True, False)


def test_an_unsure_voice_is_reported_once_it_comes_back(check):
    assert check.hear(after(60_000, voice(210, 2)), NOBODY) == []
    assert check.hear(after(90_000, voice(330, 2)), NOBODY) == []
    again = check.hear(after(300_000, voice(210, 2)), NOBODY)
    assert [voice.start_ms for voice in again] == [60_000, 300_000] and all(voice.repeated for voice in again)
    [third] = check.hear(after(400_000, voice(210, 2)), NOBODY)
    assert third.start_ms == 400_000


def test_a_longer_remark_is_clear_enough_on_its_own(check):
    assert check.hear(after(60_000, voice(210, 2)), NOBODY) == []
    assert len(check.hear(after(90_000, voice(330, 4)), NOBODY)) == 1


def test_the_candidate_is_never_another_voice(check):
    assert check.hear(after(60_000, voice(120, 5)), NOBODY) == []
    assert check.hear(after(70_000, voice(120, 2, level=0.01)), NOBODY) == []


@pytest.mark.parametrize("text", ["", "Thank you.", "Okay, thank you.", "Hmm."])
def test_noise_that_reads_like_a_polite_word_is_not_a_voice(check, transcriber, text):
    transcriber.text = text
    assert check.hear(after(60_000, voice(210, 2, level=0.01)), NOBODY) == []


def test_the_interviewer_coming_back_through_the_speakers_is_not_a_voice(check):
    rng = np.random.default_rng(1)
    envelope = np.repeat(rng.random(60), RATE // 10)
    said = (rng.normal(size=6 * RATE) * envelope * 0.1).astype(np.float32)
    echo = Speech(62_300, 64_300, said[2 * RATE : 4 * RATE] * 0.05)
    assert check.hear(echo, NOBODY)
    assert RoomCheck(learned(), Transcriber()).hear(echo, Speech(60_000, 66_000, said)) == []
