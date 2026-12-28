"""Splits a microphone track into speech, and spots a voice that isn't the candidate's."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import sherpa_onnx

RATE = 16_000


@dataclass
class Speech:
    """A stretch of speech between pauses. Times are wall-clock milliseconds."""

    start_ms: int
    end_ms: int
    samples: np.ndarray

    def part(self, start: int, end: int) -> "Speech":
        """The part between two sample positions."""
        return Speech(
            self.start_ms + start * 1000 // RATE,
            self.start_ms + end * 1000 // RATE,
            self.samples[start:end],
        )


def join(pieces: list[Speech]) -> Speech:
    """The pieces at their real distance from each other, with silence in between."""
    first, last = pieces[0], pieces[-1]
    samples = np.zeros((last.end_ms - first.start_ms) * RATE // 1000, np.float32)
    for piece in pieces:
        at = (piece.start_ms - first.start_ms) * RATE // 1000
        room = samples[at : at + len(piece.samples)]
        room[:] = piece.samples[: len(room)]
    return Speech(first.start_ms, last.end_ms, samples)


def loudness(samples: np.ndarray) -> float:
    """Average level in decibels."""
    return float(10 * np.log10(np.mean(samples**2) + 1e-12))


class Splitter:
    """Cuts a live track into Speech at each pause, and keeps recent audio for clips.

    The sensitive kind also reacts to faint speech, such as a helper across the room. It lets
    in some noise too, so whatever it finds still has to contain real words.
    """

    MAX_GAIN = 60
    # The detector reacts a little late. Without this margin, twice as many words come out wrong.
    LEAD_MS, TAIL_MS = 200, 100

    def __init__(self, model: str, sensitive: bool = False, keep_seconds: int = 120):
        self._sensitive = sensitive
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = model
        # The usual 0.5 and 0.25 seconds lose short words such as "Great" or "Yes", in quiet and noisy rooms alike.
        config.silero_vad.threshold = 0.1 if sensitive else 0.25
        config.silero_vad.min_speech_duration = 0.25 if sensitive else 0.1
        config.silero_vad.min_silence_duration = 0.4
        config.silero_vad.max_speech_duration = 15
        config.sample_rate = RATE
        self._vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=60)
        self._keep = keep_seconds * RATE
        self._recent: deque[np.ndarray] = deque()
        self._kept = 0
        self._fed = 0
        self._gain = 1.0
        self._zero_ms: float | None = None
        self._zeros: deque[float] = deque(maxlen=100)
        self._last_end = 0.0

    def unfinished(self) -> Speech | None:
        """What is being said right now, if somebody is in the middle of saying something."""
        if not self._vad.is_speech_detected():
            return None
        segment = self._vad.current_segment
        begins = self._zero_ms + segment.start * 1000 / RATE
        start, end = self._start(begins), begins + len(segment.samples) * 1000 / RATE
        return Speech(int(start), int(end), self.clip(start, end))

    def _start(self, begins: float) -> float:
        # Long speech is cut without a pause, so don't take in words the last piece already had.
        return max(begins - self.LEAD_MS, min(self._last_end, begins))

    def feed(self, samples: np.ndarray, now_ms: float) -> list[Speech]:
        """Adds audio that finished arriving at now_ms. Returns any speech that just ended."""
        self._fed += len(samples)
        zero = now_ms - self._fed * 1000 / RATE
        # Muting or a network gap stops the audio but not the clock, so start over after one.
        if self._zero_ms is not None and abs(zero - self._zero_ms) > 500:
            self._zeros.clear()
        # Audio can arrive late but never early, so the quickest delivery shows the real time best.
        self._zeros.append(zero)
        self._zero_ms = min(self._zeros)
        self._recent.append(samples)
        self._kept += len(samples)
        while self._kept - len(self._recent[0]) >= self._keep:
            self._kept -= len(self._recent.popleft())
        self._vad.accept_waveform(self._turned_up(samples) if self._sensitive else samples)
        return self._ready()

    def _turned_up(self, samples: np.ndarray) -> np.ndarray:
        """Raises quiet audio before detection.

        Drops at once when someone is loud and climbs over about a quarter second of quiet.
        Only the detector hears this copy; clips and voice matching use the original sound.
        """
        louder = np.empty_like(samples)
        for at in range(0, len(samples), 320):
            block = samples[at : at + 320]
            wanted = float(np.clip(0.06 / (np.sqrt(np.mean(block**2)) + 1e-6), 1, self.MAX_GAIN))
            before = self._gain
            self._gain = wanted if wanted < before else before + 0.08 * (wanted - before)
            louder[at : at + 320] = block * np.linspace(before, self._gain, len(block), dtype=np.float32)
        return np.clip(louder, -1, 1)

    def flush(self) -> list[Speech]:
        self._vad.flush()
        return self._ready()

    def _ready(self) -> list[Speech]:
        found = []
        while not self._vad.empty():
            segment = self._vad.front
            begins = self._zero_ms + segment.start * 1000 / RATE
            end = begins + len(segment.samples) * 1000 / RATE + self.TAIL_MS
            start = self._start(begins)
            self._last_end = end
            found.append(Speech(int(start), int(end), self.clip(start, end)))
            self._vad.pop()
        return found

    def recent(self, start_ms: float, end_ms: float) -> Speech:
        """The audio between two wall-clock times, as far as it is still kept."""
        if self._zero_ms is None:
            return Speech(int(start_ms), int(start_ms), np.zeros(0, np.float32))
        oldest = self._fed - self._kept
        first = max(0, int((start_ms - self._zero_ms) * RATE / 1000) - oldest)
        last = max(first, int((end_ms - self._zero_ms) * RATE / 1000) - oldest)
        samples = np.concatenate(self._recent)[first:last]
        start = self._zero_ms + (oldest + first) * 1000 / RATE
        return Speech(int(start), int(start + len(samples) * 1000 / RATE), samples)

    def clip(self, start_ms: float, end_ms: float) -> np.ndarray:
        return self.recent(start_ms, end_ms).samples


@dataclass
class Moment:
    """A second and a half of speech: where it is, how loud, and what the voice is like."""

    start: int
    end: int
    level: float
    fingerprint: np.ndarray


@dataclass
class Voice:
    """A stretch of speech and how much it resembles the candidate."""

    speech: Speech
    fingerprint: np.ndarray
    match: float
    likeness: float


class VoiceMatcher:
    """Learns the candidate's voice, then finds speech that isn't theirs.

    A match runs from about 0 (different people) to 1 (the same person). In natural talk, single
    moments of the candidate's own voice often match badly. So this keeps learning, compares whole
    stretches, and turns the match into a likeness: a little less for every decibel the speech is
    quieter than usual, because a helper sits further from the microphone. The limits were tuned
    on recordings of real people; see README.md for how often they are right.
    """

    WINDOW = int(1.5 * RATE)
    HOP = int(0.5 * RATE)
    SHORTEST = int(0.8 * RATE)
    LEARN_WINDOWS = 16
    SURELY_THEIRS = 0.45
    DOUBTFUL_BELOW = 0.40
    PER_DECIBEL = 0.014
    # What the candidate says must never be lost, so only clear cases count as somebody else's line.
    NOT_THEIR_LINE_BELOW = 0.10
    # Over this much speech, chance evens out: the same person stays above, almost everybody else below.
    TAKEOVER_SECONDS = 20
    SAME_PERSON_ABOVE = 0.50

    def __init__(self, extractor: sherpa_onnx.SpeakerEmbeddingExtractor):
        self._extractor = extractor
        self._learned: np.ndarray | None = None
        self._profile: np.ndarray | None = None
        self.usual_loudness = 0.0
        self._learning: list[Moment] = []
        self._latest: deque[tuple[Speech, list[Moment]]] = deque()

    @property
    def ready(self) -> bool:
        return self._profile is not None

    @property
    def progress(self) -> float:
        return 1.0 if self.ready else min(1.0, len(self._learning) / self.LEARN_WINDOWS)

    def fingerprint(self, samples: np.ndarray) -> np.ndarray:
        # Level the volume first so a quiet voice is compared on its sound, not its loudness.
        level = float(np.sqrt(np.mean(samples**2))) or 1.0
        stream = self._extractor.create_stream()
        stream.accept_waveform(RATE, np.clip(samples * (0.05 / level), -1, 1))
        stream.input_finished()
        return _unit(np.array(self._extractor.compute(stream)))

    def _moments(self, samples: np.ndarray) -> list[Moment]:
        if len(samples) < self.SHORTEST:
            return []
        starts = [0]
        if len(samples) > self.WINDOW:
            starts = list(range(0, len(samples) - self.WINDOW, self.HOP)) + [len(samples) - self.WINDOW]
        parts = [(start, samples[start : start + self.WINDOW]) for start in starts]
        return [Moment(at, at + len(part), loudness(part), self.fingerprint(part)) for at, part in parts]

    def learn(self, speech: Speech) -> None:
        """Adds speech to the voice profile until there is enough to recognise the candidate."""
        self._learning += self._moments(speech.samples)
        # The candidate is the one close to the microphone, so ignore much quieter speech.
        loudest = max((moment.level for moment in self._learning), default=0)
        self._learning = [moment for moment in self._learning if moment.level > loudest - 15]
        if len(self._learning) < self.LEARN_WINDOWS:
            return
        # Someone else may still speak during this, so keep the voice most moments agree on.
        prints = np.array([moment.fingerprint for moment in self._learning])
        agree = prints @ prints.T > 0.45
        main = agree[np.argmax(agree.sum(axis=0))]
        if main.mean() >= 0.6:
            self._learned = prints[main].sum(axis=0)
            self._profile = _unit(self._learned)
            self.usual_loudness = float(np.median([moment.level for moment in self._learning]))
            self._learning = []

    def _compare(self, speech: Speech, moments: list[Moment]) -> Voice:
        whole = _unit(np.mean([moment.fingerprint for moment in moments], axis=0))
        match = float(whole @ self._profile)
        louder = float(np.median([moment.level for moment in moments])) - self.usual_loudness
        return Voice(speech, whole, match, match + self.PER_DECIBEL * min(max(louder, -25), 10))

    def is_candidate(self, speech: Speech) -> bool:
        """Whether the candidate said this. Also learns more of their voice."""
        moments = self._moments(speech.samples)
        if not moments:
            return True
        voice = self._compare(speech, moments)
        for moment in moments:
            if moment.fingerprint @ self._profile >= self.SURELY_THEIRS:
                self._learned = self._learned + moment.fingerprint
        self._profile = _unit(self._learned)
        if loudness(speech.samples) > self.usual_loudness - 10:
            self._latest.append((speech, moments))
            while _seconds(self._latest) - len(self._latest[0][0].samples) / RATE >= self.TAKEOVER_SECONDS:
                self._latest.popleft()
        return voice.likeness >= self.NOT_THEIR_LINE_BELOW

    def may_be_candidate(self, speech: Speech) -> bool:
        """The same question about speech that isn't finished. It changes nothing."""
        moments = self._moments(speech.samples) if self.ready else []
        return not moments or self._compare(speech, moments).likeness >= self.NOT_THEIR_LINE_BELOW

    def takeover(self) -> Speech | None:
        """The start of a new main voice, once it has been the one at the microphone for a while.

        A new headset can cause this, and so can a different person. Either way the old profile
        no longer fits, so this learns the new voice instead of calling everything a stranger.
        """
        if not self.ready or _seconds(self._latest) < self.TAKEOVER_SECONDS:
            return None
        together = np.mean([moment.fingerprint for _, moments in self._latest for moment in moments], axis=0)
        if _unit(together) @ self._profile >= self.SAME_PERSON_ABOVE:
            return None
        new = [line for line, moments in self._latest if self._compare(line, moments).match < self.SAME_PERSON_ABOVE]
        self._profile, self._learning = None, []
        self._latest.clear()
        for line in new:
            if not self.ready:
                self.learn(line)
        return new[0]

    def others(self, speech: Speech) -> list[Voice]:
        """The parts of this speech that may be in someone else's voice."""
        if not self.ready:
            return []
        found: list[list[Moment]] = []
        for moment in self._moments(speech.samples):
            if moment.fingerprint @ self._profile >= self.DOUBTFUL_BELOW:
                continue
            if found and moment.start <= found[-1][-1].end:
                found[-1].append(moment)
            else:
                found.append([moment])
        return [self._compare(speech.part(group[0].start, group[-1].end), group) for group in found]


def _seconds(lines: Iterable[tuple[Speech, list[Moment]]]) -> float:
    return sum(len(speech.samples) for speech, _ in lines) / RATE


def _unit(vector: np.ndarray) -> np.ndarray:
    return vector / (np.linalg.norm(vector) + 1e-9)


def _pattern(samples: np.ndarray) -> np.ndarray:
    """Loudness in 24 frequency bands every 10 ms, relative to each band's average."""
    size, step, bands = 512, 160, 24
    if len(samples) < size + step:
        return np.zeros((0, bands))
    frames = np.lib.stride_tricks.sliding_window_view(samples, size)[::step]
    power = np.abs(np.fft.rfft(frames * np.hanning(size), axis=1)) ** 2
    edges = np.geomspace(6, power.shape[1], bands + 1).astype(int)
    energy = np.add.reduceat(power, edges[:-1], axis=1)
    # Treat anything 35 dB below the loudest speech as silence, whether it is hiss or pure zero.
    floor = np.quantile(energy, 0.99, axis=0) * 10**-3.5 + 1e-9
    levels = np.log(np.maximum(energy, floor))
    return levels - levels.mean(axis=0)


@dataclass
class Echo:
    strength: float
    delay_ms: int


def find_echo(heard: Speech, played: Speech) -> Echo:
    """How clearly `heard` is a copy of something in `played`, and how much later it came.

    Without headphones, the interviewer's voice can come out of the candidate's speakers and
    back in through their microphone. A copy lines up with the original at one delay far better
    than at any other, and the strength is that lead: about 0.5 for an echo, under 0.2 for a person.
    """
    a, b = _pattern(heard.samples), _pattern(played.samples)
    if len(a) == 0 or len(b) <= len(a):
        return Echo(0.0, 0)
    match = sum(np.correlate(b[:, k], a[:, k], "valid") for k in range(a.shape[1]))
    energy = np.concatenate([[0], np.cumsum((b**2).sum(axis=1))])
    size = np.sqrt(np.maximum(energy[len(a) :] - energy[: -len(a)], 1e-9))
    likeness = match / (np.linalg.norm(a) * size + 1e-9)
    best = int(likeness.argmax())
    elsewhere = likeness[np.abs(np.arange(len(likeness)) - best) > 12]
    lead = float(likeness[best] - elsewhere.max()) if len(elsewhere) else 0.0
    return Echo(lead, heard.start_ms - played.start_ms - best * 10)
