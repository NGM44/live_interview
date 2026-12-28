from transcribe import hint_list
from vocabulary import expected_words


def test_software_jobs_get_common_software_terms():
    terms = expected_words("Founding Engineer", "Frontend")
    assert terms[0] == "Frontend" and {"React", "TypeScript", "Kubernetes"} <= set(terms)


def test_names_count_for_more_and_unwritable_words_are_left_out():
    letters = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ .'")
    hints = hint_list(["React", "C++", "CI/CD", "Go"], ["Priya", "O'Brien", "Rāman", "Jo"], letters)
    assert hints == "Priya :3.0/O'Brien :3.0/React/CI CD"


def test_other_jobs_only_get_names_from_the_topics():
    topics = "ICU care, ECG reading. Ask about Epic EHR and night shifts\nWound care: VAC dressing"
    assert expected_words("Nurse", topics) == ["ICU care", "ECG reading", "VAC dressing"]
    assert expected_words("Marketing lead", "Google Ads, SEO, brand voice") == ["Google Ads", "SEO"]
    assert expected_words("Chef", "") == []
