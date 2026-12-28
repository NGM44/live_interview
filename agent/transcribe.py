"""Turns speech into text on this machine, keeping the hesitations other services remove."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import numpy as np
import sherpa_onnx

from voices import RATE

HESITATIONS = {"um", "uh", "er", "erm", "ah", "eh", "mm", "hmm", "mhm", "mm-hmm", "uh-huh"}
# What the transcriber tends to write for coughs, laughter and noise.
SMALL_WORDS = HESITATIONS | set(
    "yeah yes yep okay ok oh ooh no right so the a i ha haha hah aha huh wow whoa woo hey "
    "thank thanks you please sorry hello hi bye goodbye welcome".split()
)


# Too common to show that one person repeated another.
COMMON_WORDS = set(
    "about actually also because been before being could does doing done down even every first from going "
    "good have here into just know like little look make many maybe mean more most much need only other over "
    "people really right same should some something sort still such take than that their them then there "
    "these they thing things think this those through time very want well were what when where which while "
    "will with would your".split()
)


WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")


def words(text: str) -> list[str]:
    return WORD.findall(text.lower())


def real_words(text: str) -> list[str]:
    """Words that show somebody was really talking."""
    return [word for word in words(text) if word not in SMALL_WORDS]


def telling_words(text: str) -> set[str]:
    """Words specific enough that hearing them twice means something."""
    return {word for word in real_words(text) if len(word) >= 4} - COMMON_WORDS


@dataclass
class Heard:
    text: str
    times: list[tuple[int, int]]
    """Where each bit of the text starts, and when it was said in milliseconds from the start."""


# High enough that terms and names come out right, and not so high that they turn up where nobody said them.
HINT_STRENGTH, NAME_STRENGTH = 2.0, 3.0

# How many guesses it follows at once. With 4, it often gave up on a name before the hint could help.
GUESSES = 8


def hint_list(terms: list[str], names: list[str], letters: set[str]) -> str:
    """The words to expect, in the form the transcriber takes them.

    A single one with a character it can't write, such as "C++", would switch off all of them.
    """

    def usable(term: str) -> bool:
        return 3 <= len(term) <= 40 and set(term) <= letters

    plain = [" ".join(term.replace("/", " ").split()) for term in terms]
    stronger = [f"{name} :{NAME_STRENGTH}" for name in names if usable(name)]
    return "/".join(stronger + [term for term in plain if usable(term)])


def with_capitals(text: str) -> str:
    """About one line in twenty comes out without any capitals."""
    if any(letter.isupper() for letter in text):
        return text
    return text[:1].upper() + re.sub(r"\bi\b", "I", text[1:])


class Transcriber:
    """Turns speech into text on this computer."""

    def __init__(self, folder: Path, threads: int = 4):
        self._folder, self._threads = folder, threads
        tokens = (line.split(" ")[0].lstrip("▁") for line in (folder / "tokens.txt").read_text().splitlines())
        self._letters = {token for token in tokens if len(token) == 1} | {" "}
        self._hints = ""

    def load(self) -> None:
        """Takes about a second. Without this, it happens at the first speech."""
        _ = self._recognizer

    @cached_property
    def _recognizer(self) -> sherpa_onnx.OfflineRecognizer:
        folder = self._folder
        return sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(folder / "encoder.int8.onnx"),
            decoder=str(folder / "decoder.int8.onnx"),
            joiner=str(folder / "joiner.int8.onnx"),
            tokens=str(folder / "tokens.txt"),
            num_threads=self._threads,
            provider=f"cpu:{Path(__file__).with_name('speech.config')}",
            model_type="nemo_transducer",
            decoding_method="modified_beam_search",
            max_active_paths=GUESSES,
            modeling_unit="bpe",
            bpe_vocab=str(folder / "bpe.vocab"),
            hotwords_score=HINT_STRENGTH,
        )

    def expect(self, terms: list[str], names: list[str] | None = None) -> None:
        """Technical words and people's names that are likely to come up."""
        self._hints = hint_list(terms, names or [], self._letters)

    def hear(self, samples: np.ndarray) -> Heard:
        level = float(np.sqrt(np.mean(samples**2))) + 1e-9
        stream = self._recognizer.create_stream(self._hints) if self._hints else self._recognizer.create_stream()
        stream.accept_waveform(RATE, np.clip(samples * (0.05 / level), -1, 1))
        self._recognizer.decode_stream(stream)
        result = stream.result
        whole = "".join(result.tokens)
        skipped, at, times = len(whole) - len(whole.lstrip()), 0, []
        for token, seconds in zip(result.tokens, result.timestamps):
            times.append((max(0, at - skipped), round(seconds * 1000)))
            at += len(token)
        # A single letter is what it writes for a click or a breath.
        if len(whole.strip(" .")) < 2:
            return Heard("", [])
        return Heard(with_capitals(whole.strip()), times)
