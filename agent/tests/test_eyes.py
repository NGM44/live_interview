"""Simulated looks, 15 times a second, with tracker noise."""

import numpy as np

from eyes import EYES, Gaze, Look, Seen, lines_followed, look


def glance(at: int, side: float = 0, lids: float = 0.36, turn: float = 0, up: float = -5) -> Look:
    hidden = lids < 0.1
    return Look(at, None if hidden else side, None if hidden else up, turn, 0, lids)


def watch(gaze: Gaze, start: int, seconds: float, **how) -> list[Seen]:
    rng = np.random.default_rng(start)
    side, lids = how.pop("side", 0), how.pop("lids", 0.36)
    return [
        gaze.add(glance(at, side + rng.normal(), lids + rng.normal() * 0.015, **how), at)
        for at in range(start, start + round(seconds * 1000), 66)
    ]


def share(seen: list[Seen], where: str) -> float:
    return sum(look.where == where for look in seen) / len(seen)


def test_blinking_is_not_looking_down():
    gaze = Gaze()
    watch(gaze, 0, 5)
    for start in range(5000, 25_000, 3000):
        assert share(watch(gaze, start, 0.2, lids=0.04), "down") == 0
        assert share(watch(gaze, start + 200, 2.8), "screen") == 1


def test_reading_something_on_the_desk_is_looking_down():
    gaze = Gaze()
    assert share(watch(gaze, 0, 10), "screen") == 1
    assert share(watch(gaze, 10_000, 8, lids=0.12)[8:], "down") == 1
    assert share(watch(gaze, 18_000, 5)[8:], "screen") == 1


def test_a_second_monitor_is_looking_away_with_eyes_or_head():
    gaze = Gaze()
    watch(gaze, 0, 10)
    assert share(watch(gaze, 10_000, 4, side=28)[8:], "away") == 1
    assert share(watch(gaze, 14_000, 4)[8:], "screen") == 1
    assert share(watch(gaze, 18_000, 4, turn=-30)[8:], "away") == 1


def test_narrow_eyes_and_a_camera_to_the_side_are_still_on_the_screen():
    gaze = Gaze()
    seen = watch(gaze, 0, 60, side=16, lids=0.19)
    assert share(seen, "screen") > 0.97
    assert share(watch(gaze, 60_000, 5, side=16, lids=0.07)[8:], "down") == 1


def test_losing_sight_of_the_face_keeps_the_line_where_it_was():
    gaze = Gaze()
    watch(gaze, 0, 3)
    gone = [gaze.add(None, at) for at in range(3000, 6000, 66)]
    assert gone[-1].where == "hidden" and abs(gone[-1].side) < 4
    assert gaze.counts["hidden"] > 30 and gaze.since(5000)[0].at_ms >= 5000


def test_measures_eyes_from_landmarks():
    eye = np.array([[0, 0], [100, 0], [50, -18], [50, 18], [50 + 19, -10]], float)
    seen = look(0, [eye] * len(EYES), 0, 0)
    assert round(seen.across) == 30 and round(seen.up) == 15 and round(seen.open, 2) == 0.36


def reading(rng: np.random.Generator, seconds: int = 25, width: float = 9) -> list[Seen]:
    """Eyes that creep along each line, from right to left in the picture, and jump back for the next one."""
    times, places, now = [], [], 0.0
    while now < seconds * 1000:
        length = 3000 * rng.uniform(0.75, 1.3)
        times += [now, now + length - 60]
        places += [width / 2, -width / 2]
        now += length
    at = np.arange(0, seconds * 1000, 66)
    return [Seen(int(t), float(p), "screen") for t, p in zip(at, np.interp(at, times, places) + rng.normal(size=len(at)) * 0.5)]


def glancing(rng: np.random.Generator, seconds: int = 25) -> list[Seen]:
    seen, now, place = [], 0.0, 0.0
    for at in range(0, seconds * 1000, 66):
        if at >= now:
            now = at + rng.exponential(1300) + 150
            place = rng.normal() * (9 if rng.random() < 0.45 else 1.2)
        seen.append(Seen(at, place + rng.normal() * 0.5, "screen"))
    return seen


def test_follows_lines_of_text():
    assert sum(lines_followed(reading(np.random.default_rng(seed))) > 0 for seed in range(20)) >= 18


def test_ordinary_glancing_is_not_reading():
    assert sum(lines_followed(glancing(np.random.default_rng(seed))) > 0 for seed in range(100)) <= 2


def test_too_little_to_judge():
    assert lines_followed([]) == 0
    assert lines_followed([Seen(0, 0, "screen"), Seen(66, 0, "screen")]) == 0
