import pytest

from day41.core.passwords import MAX_WORDS, MIN_WORDS, WORDS, easy_to_guess, memorable, word_list


def test_memorable() -> None:
    assert len(set(word_list())) == 7776
    made = {memorable() for _ in range(50)}
    assert len(made) == 50
    assert all(len(p.split(" ")) == WORDS and set(p.split(" ")) <= set(word_list()) for p in made)
    # RAR ignores everything after 127 characters.
    assert max(map(len, word_list())) * MAX_WORDS + MAX_WORDS - 1 <= 127


@pytest.mark.parametrize(
    "password",
    [
        "a",
        "hunter2",
        "Sommar2026!",
        "password123456",
        "aaaaaaaaaaaaaaaaaaaa",
        "20261231",
        "qwertyuiop",
        "christian christian christian",
        "kX9$",
        "correct horse battery staple",
    ],
)
def test_easy(password: str) -> None:
    assert easy_to_guess(password)


@pytest.mark.parametrize(
    "password", ["kT9$vQ2x!bLm", "mzkqhwtbxnlxrvap", "correct horse battery staple window"]
)
def test_not_easy(password: str) -> None:
    assert not easy_to_guess(password)


def test_what_we_make_is_never_called_easy() -> None:
    # The same word can come twice, but hardly twice in one password.
    assert sum(easy_to_guess(memorable(MIN_WORDS)) for _ in range(500)) <= 2
