"""Follows where the candidate looks: at the screen, away from it, or along lines of text."""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass
from itertools import takewhile
from statistics import median
from typing import Literal

import mediapipe as mp
import numpy as np

# Face landmarks for each eye: two corners, upper lid, lower lid, iris centre.
EYES = ((33, 133, 159, 145, 468), (362, 263, 386, 374, 473))
# The iris moves this share of the eye's width for each unit of sin(angle).
IRIS_TRAVEL = 0.38


@dataclass(slots=True)
class Look:
    """One look at the face. Angles are in degrees, to the right and up as seen in the picture."""

    at_ms: int
    across: float | None  # Eyes within the head. None while the eyelids hide them.
    up: float | None
    turn: float  # The head itself.
    tilt: float
    open: float  # Height of the opening between the eyelids, as a share of its width.


class EyeTracker:
    def __init__(self, model: str):
        vision = mp.tasks.vision
        self._landmarker = vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(
                base_options=mp.tasks.BaseOptions(model_asset_path=model),
                running_mode=vision.RunningMode.VIDEO,
                output_facial_transformation_matrixes=True,
            )
        )
        self._first_ms: int | None = None
        self._last_ms = -1

    def see(self, rgb: np.ndarray, at_ms: int) -> Look | None:
        """What the eyes are doing in this picture, or None if there is no face in it."""
        if self._first_ms is None:
            self._first_ms = at_ms
        # The face model needs a clock that only moves forward.
        self._last_ms = max(self._last_ms + 1, at_ms - self._first_ms)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        found = self._landmarker.detect_for_video(image, self._last_ms)
        if not found.face_landmarks:
            return None
        height, width = rgb.shape[:2]
        points = np.array([(p.x * width, p.y * height) for p in found.face_landmarks[0]])
        turn, tilt = head_angles(np.asarray(found.facial_transformation_matrixes[0]))
        return look(at_ms, [points[list(eye)] for eye in EYES], turn, tilt)


def head_angles(pose: np.ndarray) -> tuple[float, float]:
    """How far the head is turned and tilted away from the camera, wherever the face is in the picture."""
    facing, place = pose[:3, 2], pose[:3, 3]
    turn = np.arctan2(facing[0], facing[2]) - np.arctan2(-place[0], -place[2])
    tilt = np.arctan2(facing[1], facing[2]) - np.arctan2(-place[1], -place[2])
    return float(np.degrees(turn)), float(np.degrees(tilt))


def look(at_ms: int, eyes: list[np.ndarray], turn: float, tilt: float) -> Look:
    across, up, opening = [], [], []
    for left, right, upper, lower, iris in eyes:
        line = right - left
        length = max(1.0, float(np.linalg.norm(line)))
        opening.append(float(np.linalg.norm(upper - lower)) / length)
        offset = iris - (left + right) / 2
        across.append(float(offset @ line) / length**2)
        up.append(float(line[1] * offset[0] - line[0] * offset[1]) / length**2)
    lids = sum(opening) / 2
    # Nearly closed eyes show too little of the iris to place it.
    if min(opening) < 0.1:
        return Look(at_ms, None, None, turn, tilt, lids)
    return Look(at_ms, eye_angle(across), eye_angle(up), turn, tilt, lids)


def eye_angle(offsets: list[float]) -> float:
    return float(np.degrees(np.arcsin(np.clip(sum(offsets) / len(offsets) / IRIS_TRAVEL, -1, 1))))


Where = Literal["screen", "down", "away", "hidden"]


@dataclass(slots=True)
class Seen:
    """Where the candidate was looking at one moment."""

    at_ms: int
    side: float  # Degrees to the side of where they usually look.
    where: Where


class Usual:
    """A running percentile over the whole call, without keeping every value."""

    def __init__(self, low: float, high: float, step: float):
        self._low, self._step = low, step
        self._counts = np.zeros(round((high - low) / step))

    def add(self, value: float, times: int = 1) -> None:
        place = int((value - self._low) / self._step)
        self._counts[min(max(place, 0), len(self._counts) - 1)] += times

    def share(self, share: float) -> float:
        """The value that this share of everything seen so far stays below."""
        total = np.cumsum(self._counts)
        return self._low + self._step * (int(np.searchsorted(total, share * total[-1])) + 0.5)


class Gaze:
    """Works out, look by look, whether the candidate is looking at the screen.

    Everything is measured against that person's own usual, so narrow eyes or a camera off to
    one side don't count as looking away. The limits come from real people on webcams, reading
    and answering questions; see README.md.
    """

    SIDE, UP = 20, 18
    # Reading something on the desk lowers the eyelids to about a third of their widest.
    LOWERED = 0.5
    # Longer than a blink, so blinking never counts as looking down.
    SETTLE_MS = 500

    def __init__(self) -> None:
        self.seen: deque[Seen] = deque(maxlen=20 * 60 * 15)
        self._side, self._up, self._open = Usual(-90, 90, 1), Usual(-90, 90, 1), Usual(0, 0.8, 0.01)
        # Until enough is known about them, assume they usually look near the camera.
        self._side.add(0, 100)
        self._up.add(-5, 100)
        self._eyes = 0.0
        self.counts: Counter[Where] = Counter()
        self._recent: deque[tuple[int, float, Where]] = deque()

    def add(self, look: Look | None, at_ms: int) -> Seen:
        side, where = self._judge(look)
        self._recent.append((at_ms, side, where))
        while self._recent[0][0] <= at_ms - self.SETTLE_MS:
            self._recent.popleft()
        lately = [where for _, _, where in self._recent]
        steady = median([side for _, side, _ in list(self._recent)[-3:]])
        # On a tie the earlier one wins, so a long blink changes nothing.
        now = Seen(at_ms, steady, max(lately, key=lately.count))
        self.seen.append(now)
        self.counts[now.where] += 1
        return now

    def since(self, ms: int) -> list[Seen]:
        """The latest looks, back to this moment."""
        return list(takewhile(lambda look: look.at_ms >= ms, reversed(self.seen)))[::-1]

    def _judge(self, look: Look | None) -> tuple[float, Where]:
        if look is None:
            return (self._recent[-1][1] if self._recent else 0.0), "hidden"
        self._open.add(look.open)
        lowered = look.across is None or look.open < self.LOWERED * self._open.share(0.95)
        if not lowered:
            self._eyes = look.across
            self._side.add(look.across + look.turn)
            self._up.add(look.up + look.tilt)
        # Lowered eyelids hide the eyes, so then only the head shows which way they face.
        side = self._eyes + look.turn - self._side.share(0.5)
        if lowered:
            return side, "down"
        up = look.up + look.tilt - self._up.share(0.5)
        return side, "away" if abs(side) > self.SIDE or up > self.UP else "screen"


STEP_MS = 50
# About three degrees, which is a narrow column of text.
SMALLEST_JUMP = 3
# Never reached in 86 stretches of real people answering questions.
ENOUGH_LINES = 4


def lines_followed(seen: list[Seen]) -> int:
    """The number of lines of text the eyes seem to have followed, or 0 if it doesn't look like reading.

    Reading is lopsided: the eyes creep along a line, then jump back in one go to start the next.
    Glancing away and back isn't, because both halves are quick. People reading close to the
    camera barely move their eyes, so this misses most of them: it can only support other signs.
    """
    looks = [look for look in seen if look.where != "hidden"]
    if len(looks) < 30:
        return 0
    times = np.array([look.at_ms for look in looks], float)
    clock = np.arange(times[0], times[-1], STEP_MS)
    # The camera faces the candidate, so their left-to-right is right-to-left in the picture.
    track = np.interp(clock, times, [-look.side for look in looks])
    after = np.clip(np.searchsorted(times, clock), 1, len(times) - 1)
    # A gap of nearly half a second means the face was out of sight, so nothing is known.
    track[np.minimum(np.abs(times[after] - clock), np.abs(times[after - 1] - clock)) > 400] = np.nan
    lines = _most_lines(track)
    return lines if lines >= ENOUGH_LINES else 0


def _most_lines(track: np.ndarray) -> int:
    """Longest run of slow rises, each ended by one quick drop of about the same size."""
    quick = 300 // STEP_MS
    drop = np.zeros_like(track)
    drop[quick:] = np.nan_to_num(track[:-quick] - track[quick:])
    returns: list[int] = []
    at = quick
    while at < len(track):
        if drop[at] >= SMALLEST_JUMP:
            at += int(np.argmax(drop[at : at + quick]))
            returns.append(at)
            at += quick
        at += 1

    best = run = 0
    for start, end in zip(returns, returns[1:]):
        rise = track[start : end - quick + 1]
        run = run + 1 if _is_line(rise, drop[end]) else 0
        best = max(best, run)
    return best + 1 if best >= 2 else 0


def _is_line(rise: np.ndarray, jump: float) -> bool:
    seconds = len(rise) * STEP_MS / 1000
    if not 0.8 <= seconds <= 7 or np.isnan(rise).any() or np.ptp(rise) == 0:
        return False
    steady = np.corrcoef(np.arange(len(rise)), rise)[0, 1]
    return steady >= 0.8 and 0.6 <= (rise[-1] - rise[0]) / jump <= 1.6
