import numpy as np

from fakes import PitchExtractor, after, learned, voice
from voices import RATE, Speech, VoiceMatcher, find_echo, join


def test_finds_the_part_in_another_voice():
    matcher = learned()
    assert matcher.others(voice(120, 4)) == []
    [other] = matcher.others(after(5000, voice(120, 4), voice(210, 4)))
    assert 8500 <= other.speech.start_ms <= 9500 and other.speech.end_ms == 13_000


def test_one_odd_moment_does_not_lose_what_the_candidate_said():
    matcher = learned()
    assert matcher.is_candidate(after(0, voice(120, 3), voice(210, 1.5), voice(120, 1)))


def test_keeps_learning_a_voice_that_changes_slowly():
    def between(share: float) -> Speech:
        return Speech(0, 6000, (1 - share) * voice(120, 6).samples + share * voice(180, 6).samples)

    matcher = learned()
    assert matcher.others(between(0.75))
    for share in np.arange(0.3, 0.76, 0.05):
        assert matcher.is_candidate(between(share))
    assert not matcher.others(between(0.75))


def test_quieter_speech_counts_as_less_like_the_candidate():
    matcher = learned()
    [near], [far] = matcher.others(voice(210, 2)), matcher.others(voice(210, 2, level=0.01))
    assert abs(near.match - far.match) < 0.01 and near.likeness - far.likeness > 0.2


def test_learning_ignores_someone_quiet_in_the_background():
    matcher = VoiceMatcher(PitchExtractor())
    matcher.learn(voice(210, 3, level=0.005))
    matcher.learn(voice(120, 10))
    assert matcher.is_candidate(voice(120, 3)) and not matcher.is_candidate(voice(210, 3))


def test_a_new_main_voice_is_reported_once_and_then_learned():
    matcher = learned()
    for _ in range(3):
        assert not matcher.is_candidate(voice(210, 6))
        assert matcher.takeover() is None
    matcher.is_candidate(voice(210, 6))
    assert matcher.takeover() is not None
    assert matcher.is_candidate(voice(210, 6)) and matcher.takeover() is None


def test_a_few_words_from_someone_else_is_not_a_takeover():
    matcher = learned()
    for _ in range(6):
        matcher.is_candidate(voice(120, 5))
        matcher.is_candidate(voice(210, 3))
        assert matcher.takeover() is None


def test_a_takeover_starts_where_the_new_voice_does():
    matcher = learned()
    for at in range(0, 30_000, 6000):
        matcher.is_candidate(after(at, voice(120, 6)))
    lines = [after(at, voice(210, 6)) for at in range(30_000, 60_000, 6000)]
    found = [matcher.takeover() for line in lines if not matcher.is_candidate(line)]
    assert [line.start_ms for line in found if line] == [30_000]


def test_tells_an_echo_from_a_different_sound():
    rng = np.random.default_rng(0)

    def talk() -> np.ndarray:
        envelope = np.repeat(rng.random(60), RATE // 10)
        return (rng.normal(size=6 * RATE) * envelope * 0.1).astype(np.float32)

    said = talk()
    late = np.concatenate([np.zeros(int(0.4 * RATE), np.float32), said * 0.1])
    played = Speech(0, 6000, said)
    echo = find_echo(Speech(2000, 5000, late[2 * RATE : 5 * RATE]), played)
    assert echo.strength > 0.2 and abs(echo.delay_ms - 400) <= 20
    both_microphones = find_echo(Speech(2000, 5000, said[2 * RATE : 5 * RATE] * 0.5), played)
    assert both_microphones.strength > 0.2 and abs(both_microphones.delay_ms) <= 20
    assert find_echo(Speech(2000, 5000, talk()[: 3 * RATE]), played).strength < 0.2


def test_joins_pieces_at_their_real_distance():
    first, second = voice(120, 1), voice(210, 1)
    whole = join([first, Speech(1500, 2500, second.samples)])
    assert (whole.start_ms, whole.end_ms, len(whole.samples)) == (0, 2500, 2.5 * RATE)
    assert not whole.samples[RATE : int(1.5 * RATE)].any()
    assert (whole.samples[int(1.5 * RATE) :] == second.samples).all()
