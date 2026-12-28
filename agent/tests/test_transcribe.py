from transcribe import real_words, with_capitals


def test_lines_without_capitals_get_them():
    assert with_capitals("um so i would use a cache i think") == "Um so I would use a cache I think"
    assert with_capitals("so i'd say it's fine") == "So I'd say it's fine"
    assert with_capitals("we moved to Redis and i liked it") == "we moved to Redis and i liked it"
    assert with_capitals("") == ""


def test_what_noise_is_written_down_as_does_not_count_as_talking():
    assert real_words("Um, thank you. Okay, bye.") == []
    assert real_words("Use a hash table") == ["use", "hash", "table"]
