"""The product's own reading of ``OH_PERSISTENCE_DIR``.

Replaces the vendored ``openhands.sdk.utils.path`` for the product's two
callers (the gate's protected settings file and the user's folders). The
behaviour the callers rely on: an absolute value wins, a relative one is
anchored to the folder the process started in — captured once at import,
so a later ``chdir`` cannot split the state tree — and the warning for a
relative value fires once per distinct value.
"""

import logging
from pathlib import Path

from multiagentg.infrastructure import persistence_dir


def test_an_absolute_env_value_wins(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "store"
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(target))
    assert persistence_dir.directorio_de_persistencia() == target


def test_a_relative_value_anchors_to_the_start_folder(
    tmp_path: Path, monkeypatch
) -> None:
    anchor = tmp_path / "anchor"
    monkeypatch.setattr(persistence_dir, "_ANCLA", anchor)
    monkeypatch.setenv("OH_PERSISTENCE_DIR", "relative-store")
    assert persistence_dir.directorio_de_persistencia() == anchor / "relative-store"


def test_a_relative_value_warns_once_per_value(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    monkeypatch.setattr(persistence_dir, "_ANCLA", tmp_path)
    monkeypatch.setenv("OH_PERSISTENCE_DIR", "otro-store")
    with caplog.at_level(logging.WARNING, logger=persistence_dir.__name__):
        persistence_dir.directorio_de_persistencia()
        persistence_dir.directorio_de_persistencia()
    assert caplog.text.count("otro-store") == 1


def test_the_default_wins_over_home(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)
    default = tmp_path / "defecto"
    assert persistence_dir.directorio_de_persistencia(default) == default


def test_home_is_the_fallback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert persistence_dir.directorio_de_persistencia() == tmp_path / ".openhands"


def test_an_empty_env_value_is_not_a_value(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("OH_PERSISTENCE_DIR", "")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert persistence_dir.directorio_de_persistencia() == tmp_path / ".openhands"
