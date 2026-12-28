from answers import ALONE, Answer, Conversation, Line, looked_off, said_words, signs, sounds_read, written_like, written_passages
from eyes import Seen

NATURAL = (
    "Um, so, we actually did this once, uh, for our partner system. We, we started with just a counter, per key, "
    "and it was fine until one partner sent everything at the start of the minute, so then we, um, moved to a "
    "token bucket, which, you know, lets a small burst through."
)
WRITTEN = (
    "A rate limiter controls the number of requests a client can make within a given time window. Common approaches "
    "include the token bucket, the leaky bucket, and the sliding window algorithm. The token bucket algorithm is "
    "widely adopted because it permits short bursts while enforcing a consistent average rate."
)
# The kind of answer AI tools write to be said out loud. Harder to tell from talking.
CASUALLY_WRITTEN = (
    "Closures let a function remember variables from the scope where it was created, even after that scope has "
    "finished running. I use them often for data privacy and for creating specialized functions. For example, a "
    "debounce utility keeps a timer in a closure so each call can reset it."
)


def line(text: str, start: int = 10_500, end: int = 40_000, name: str = "a", speaker: str = "candidate") -> Line:
    return Line(name, speaker, start, end, text)


def answer(text: str, silence: int = 500) -> Answer:
    return Answer("How?", 10_000, [line(text, 10_000 + silence)])


def looks(where: str, start: int, end: int) -> list[Seen]:
    return [Seen(at, 0, where) for at in range(start, end, 66)]


def judge(this: Answer, earlier=(), seen=(), away=(), claude=None):
    return sounds_read(this, signs(this, list(earlier), list(seen), list(away)), claude)


def test_groups_lines_into_questions_and_answers():
    talk = Conversation()
    talk.put(Line("1", "interviewer", 0, 2000, "What is a cache?"))
    talk.put(Line("2", "candidate", 3000, 5000, "A faster copy."))
    talk.put(Line("3", "interviewer", 5100, 5400, "Right."))
    talk.put(Line("4", "candidate", 5500, 7000, "And it can go stale."))
    talk.put(Line("5", "interviewer", 8000, 8400, "Why?"))
    talk.put(Line("6", "candidate", 9000, 9900, "Because the source changes."))
    assert [a.question for a in talk.answers()] == ["What is a cache?", "Why?"]
    assert [a.text for a in talk.answers()] == ["A faster copy. And it can go stale.", "Because the source changes."]


def test_a_line_can_grow_and_unfinished_lines_are_not_kept():
    talk = Conversation()
    talk.put(Line("1", "candidate", 0, 1000, "I moved"))
    talk.put(Line("1", "candidate", 0, 3000, "I moved it to React."))
    assert talk.answers()[0].text == "I moved it to React."
    assert talk.answers(Line("2", "candidate", 3500, 4000, "Then"))[0].text == "I moved it to React. Then"
    assert talk.answers()[0].text == "I moved it to React."


def test_a_stalling_um_does_not_hide_a_long_silence():
    lines = [line("Um.", 11_000, 11_400), line(WRITTEN, 17_000, 30_000, "b")]
    assert Answer("How?", 10_000, lines).silence_ms == 5600


def test_talking_is_not_marked_whatever_else_happened():
    this = answer(NATURAL, silence=6000)
    assert written_like(this) < 4
    assert judge(this, seen=looks("down", 16_000, 40_000), away=[(10_000, 15_000)]) is None


def test_plain_written_text_is_enough_on_its_own_but_says_it_may_be_prepared():
    found = judge(answer(f"{WRITTEN} {WRITTEN}"))
    assert found.title == "Sounds read out or rehearsed" and "prepared" in found.reasons[-1]


def test_casually_written_text_needs_another_sign():
    this = answer(CASUALLY_WRITTEN)
    assert written_like(this) < ALONE and judge(this) is None
    found = judge(this, away=[(10_500, 14_000)])
    assert found.title == "This answer sounds read out" and "out of the interview window" in found.reasons[0]


def test_marks_only_the_words_that_were_read():
    start = "Yeah, so, um, I think it's like, you know, it's really just about traffic."
    found = judge(Answer("How?", 10_000, [line(start, name="a"), line(f"Okay so um. {WRITTEN} {WRITTEN}", name="b")]))
    marks = found.marks()
    assert list(marks) == [1]
    [(first, last)] = marks[1]
    assert f"Okay so um. {WRITTEN} {WRITTEN}"[first:last] == f"{WRITTEN} {WRITTEN}"
    assert found.quote(Answer("How?", 0, [line(start), line(f"Okay so um. {WRITTEN} {WRITTEN}")])).startswith("A rate limiter")


def marked(text: str) -> list[str]:
    found = judge(answer(text), seen=looks("down", 10_500, 40_000))
    return [text[first:last] for first, last in found.marks()[0]]


def test_marks_whole_sentences_unless_the_rest_is_just_talking():
    read = "Every index speeds up lookups considerably while adding storage requirements and maintenance overhead"
    more = "Databases typically maintain separate structures for frequently requested columns, organized as balanced trees"
    assert marked(f"{more}. {read}, so inserts become slower.") == [f"{more}. {read}, so inserts become slower."]
    assert marked(f"{more}. {read}, so yeah I think that's it.") == [f"{more}. {read}"]
    assert marked(f"{more}. {read}, um, and inserts become slower across every table.") == [f"{more}. {read}"]
    assert marked(f"I think, like, {more}. {read}.") == [f"{more}. {read}."]


def test_finds_two_read_parts_around_a_natural_one():
    said = said_words([line(f"{WRITTEN} {NATURAL} {WRITTEN}")])
    assert len(written_passages(said, 8)) == 2


def test_pauses():
    assert not signs(answer(WRITTEN, silence=1500), [], [], []).reasons
    assert "Silent for 5 seconds" in signs(answer(WRITTEN, silence=5000), [], [], []).reasons[0]
    alike = [answer(NATURAL, silence=2700), answer(NATURAL, silence=2900)]
    assert "each of the last 3" in signs(answer(WRITTEN, silence=3000), alike, [], []).reasons[0]
    usual = [answer(NATURAL, silence=ms) for ms in (800, 1200, 1900)]
    assert "Their usual pause is 1.2 seconds." in signs(answer(WRITTEN, silence=6000), usual, [], []).reasons[0]


def test_leaving_the_window_counts_only_around_the_answer():
    assert not signs(answer(WRITTEN), [], [], [(2000, 9000)]).reasons
    assert signs(answer(WRITTEN), [], [], [(10_500, 14_000)]).reasons


def test_looking_down_while_talking():
    this = answer(CASUALLY_WRITTEN)
    assert looked_off(this, looks("screen", 10_500, 40_000)) is None
    assert looked_off(this, looks("screen", 10_500, 20_000) + looks("down", 20_000, 26_000)) is None
    seen = looks("screen", 10_500, 15_000) + looks("down", 15_000, 35_000) + looks("screen", 35_000, 40_000)
    off = looked_off(this, seen)
    assert 10_500 <= off.start_ms <= 15_000 and 35_000 <= off.end_ms <= 40_000
    assert "Looked down or away from the screen for" in judge(this, seen=seen).reasons[0]


def test_looking_away_to_think_before_talking_does_not_count():
    assert looked_off(answer(NATURAL, silence=15_000), looks("away", 10_000, 24_500) + looks("screen", 25_000, 40_000)) is None


def test_claude_can_settle_a_close_call():
    this = answer(CASUALLY_WRITTEN)
    assert judge(this, claude="Reads like documentation.").reasons[1] == "Reads like documentation."
    assert judge(answer(NATURAL), claude="Reads like documentation.") is None
