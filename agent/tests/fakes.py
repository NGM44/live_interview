"""Voices made of one pitch each, and a voice model that can tell them apart."""

import numpy as np

from voices import RATE, Speech, VoiceMatcher


class PitchExtractor:
    class Stream:
        def accept_waveform(self, rate, samples):
            self.samples = samples

        def input_finished(self):
            pass

    def create_stream(self):
        return self.Stream()

    def compute(self, stream):
        spectrum = np.abs(np.fft.rfft(stream.samples, RATE))
        return spectrum[50:400] + 1e-6


def voice(pitch: float, seconds: float, level: float = 0.1) -> Speech:
    samples = level * np.sin(2 * np.pi * pitch * np.arange(int(seconds * RATE)) / RATE).astype(np.float32)
    return Speech(0, int(seconds * 1000), samples)


def after(start_ms: int, *parts: Speech) -> Speech:
    """The parts one after the other."""
    samples = np.concatenate([part.samples for part in parts])
    return Speech(start_ms, start_ms + len(samples) * 1000 // RATE, samples)


def learned() -> VoiceMatcher:
    """Knows a candidate who talks at 120 Hz."""
    matcher = VoiceMatcher(PitchExtractor())
    matcher.learn(voice(120, 10))
    assert matcher.ready
    return matcher
