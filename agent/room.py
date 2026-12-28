"""Finds anyone other than the candidate speaking near the candidate's microphone."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from transcribe import Transcriber, real_words
from voices import Speech, VoiceMatcher, find_echo, loudness


@dataclass
class OtherVoice:
    start_ms: int
    end_ms: int
    text: str
    quiet: bool
    fingerprint: np.ndarray
    around: Speech
    """The stretch of sound this voice was in."""
    reported: bool = False
    repeated: bool = False


class RoomCheck:
    """Tells a helper from the odd moments in which the candidate doesn't sound like themselves.

    Those odd moments are short and don't resemble each other, but a helper sounds the same every
    time. So a voice counts when it is clearly someone else's, or when the same other voice was
    there before. The limits are likenesses, see VoiceMatcher.
    """

    ECHO_ABOVE = 0.2
    UNSURE_BELOW = 0.26
    # The longer somebody talks, the less it can be a coincidence, so the limit rises with the length.
    REMARK_SECONDS, CLEAR_BELOW = (2.5, 4.0), (-0.06, 0.15)
    SAME_VOICE_ABOVE = 0.4

    def __init__(self, matcher: VoiceMatcher, transcriber: Transcriber):
        self._matcher = matcher
        self._transcriber = transcriber
        self._heard: list[OtherVoice] = []

    def hear(self, speech: Speech, interviewer: Speech) -> list[OtherVoice]:
        """Other voices to report now, including earlier ones that only this speech makes certain.

        `interviewer` is what the interviewer said around the same time, starting a little
        earlier, so their voice coming back through the candidate's speakers can be ruled out.
        """
        found = []
        for voice in self._matcher.others(speech):
            if voice.likeness >= self.UNSURE_BELOW:
                continue
            part = voice.speech
            text = self._transcriber.hear(part.samples).text
            if len(set(real_words(text))) < 2:
                continue
            if find_echo(part, interviewer).strength > self.ECHO_ABOVE:
                continue
            quiet = loudness(part.samples) < self._matcher.usual_loudness - 10
            heard = OtherVoice(part.start_ms, part.end_ms, text, quiet, voice.fingerprint, speech)
            before = [other for other in self._heard if other.fingerprint @ heard.fingerprint > self.SAME_VOICE_ABOVE]
            self._heard.append(heard)
            if not before and voice.likeness >= self._clear_below(part):
                continue
            for other in [*before, heard]:
                other.repeated = bool(before)
                if not other.reported:
                    other.reported = True
                    found.append(other)
        return found

    def _clear_below(self, part: Speech) -> float:
        seconds = (part.end_ms - part.start_ms) / 1000
        return float(np.interp(seconds, self.REMARK_SECONDS, self.CLEAR_BELOW))
