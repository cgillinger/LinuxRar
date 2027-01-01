import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(autouse=True)
def private_home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """The UI tests never see the user's settings, profiles or cache, nor the power switch."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    for name in ("CONFIG", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(home / f".{name.lower()}"))

    def refuse(action: str) -> None:
        raise AssertionError(f"a test tried to run the real power command: {action}")

    monkeypatch.setattr("day41.ui.power.run_power", refuse)
    # The real desktop's default applications are neither asked nor changed.
    monkeypatch.setattr("day41.core.integration._program", lambda: None)


@pytest.fixture(autouse=True)
def told(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """No test locks the real desktop's sleep or sends it notifications."""

    class Lock:
        held = False

        def hold(self, reason: str) -> None:
            self.held = True

        def release(self) -> None:
            self.held = False

    sent: list[tuple[str, str]] = []
    monkeypatch.setattr("day41.ui.jobs.Awake", Lock)
    monkeypatch.setattr("day41.ui.attention.notify", lambda *texts: sent.append(texts))
    monkeypatch.setattr("day41.ui.attention.play_sound", lambda: sent.append(("sound", "")))
    return sent


@pytest.fixture(autouse=True)
def released_clipboard(qapp):  # type: ignore[no-untyped-def]
    yield
    # The offscreen clipboard is this process's own; left filled, PySide crashes on exit.
    QApplication.clipboard().clear()
