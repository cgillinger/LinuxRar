"""Memorable passwords, and a rough check for ones that are easy to guess.

An archive can be attacked offline, as fast as the attacker's hardware allows, so
the limit is higher than for a password to a web service.
"""

from __future__ import annotations

import math
import re
import secrets
from functools import cache
from importlib import resources

WORDS = 6  # about 77 bits
MIN_WORDS, MAX_WORDS = 5, 12  # four would be easy to guess; RAR uses at most 127 characters
_ENOUGH_BITS = 60
_WORD_BITS = math.log2(7776)


@cache
def word_list() -> tuple[str, ...]:
    """EFF's long list: https://www.eff.org/dice, CC BY 4.0."""
    text = resources.files("day41").joinpath("resources/eff_large_wordlist.txt")
    return tuple(line.split("\t")[1] for line in text.read_text(encoding="ascii").splitlines())


def memorable(count: int = WORDS) -> str:
    words = word_list()
    return " ".join(secrets.choice(words) for _ in range(count))


def _looks_random(text: str) -> bool:
    """Mixed characters without anything that could be a word."""
    kinds = (r"[a-z]", r"[A-Z]", r"\d", r"[^a-zA-Z\d]")
    return sum(bool(re.search(k, text)) for k in kinds) >= 3 and not re.search(r"[^\W\d_]{4}", text)


def _bits(part: str) -> float:
    if len(set(part)) <= 2:  # "aaaa", "1212"
        return 5
    if part.isdigit():
        return 7 if len(part) <= 4 else len(part) * 3.3  # years and dates are common
    if not part.isalpha():
        return len(part) * 4
    if len(part) < 3:
        return len(part) * 4.7
    vowels = sum(c in "aeiouyåäö" for c in part) / len(part)
    if 0.2 <= vowels <= 0.65:  # words, perhaps written together
        return _WORD_BITS * math.ceil(len(part) / 7)
    return len(part) * 4.7


def easy_to_guess(password: str) -> bool:
    """Rough and only for advice: a "no" is not a promise."""
    if len(set(password)) >= 8 and _looks_random(password):
        return len(password) * 6 < _ENOUGH_BITS
    parts = set(re.findall(r"[^\W\d_]+|\d+|[\W_]+", password.lower())) - {" "}
    return sum(map(_bits, parts)) < _ENOUGH_BITS
