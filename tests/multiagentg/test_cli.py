"""Tests for the ``mag`` command-line interface."""


import socket
import sys

import pytest

from multiagentg import __version__
from multiagentg.infrastructure import doctor
from multiagentg.presentation import cli


@pytest.fixture
def free_port() -> int:
    """Reserve an ephemeral port and release it for the test to reuse."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_version_prints_the_package_version(capsys) -> None:
    assert cli.main(["version"]) == 0
    assert f"multiagentg {__version__}" in capsys.readouterr().out


def test_version_verbose_includes_the_interpreter(capsys) -> None:
    assert cli.main(["version", "--verbose"]) == 0
    out = capsys.readouterr().out
    assert "python" in out
    assert "arquitectura" in out


def test_doctor_on_a_clean_environment_follows_the_python_floor(
    capsys, free_port, tmp_path, monkeypatch
) -> None:
    """En un entorno limpio, el código de salida lo decide el intérprete y nada más.

    Con el intérprete del proyecto (3.14) sale 0 y el doctor dice `[ ok ] python`;
    por debajo del mínimo sale 1 y lo dice. Lo que no puede pasar es que el doctor
    mienta sobre el intérprete que está corriendo.
    """
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    soportado = sys.version_info[:2] >= doctor.MIN_PYTHON
    assert cli.main(["doctor", "--port", str(free_port)]) == (0 if soportado else 1)
    out = capsys.readouterr().out
    assert ("[ ok ] python" in out) is soportado
    assert "comprobaciones" in out


def test_doctor_fails_when_the_port_is_taken(capsys, monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        taken = holder.getsockname()[1]
        assert cli.main(["doctor", "--port", str(taken)]) == 1
    assert "[fail] puerto" in capsys.readouterr().out


def test_no_command_prints_help(capsys) -> None:
    assert cli.main([]) == 0
    assert "usage: mag" in capsys.readouterr().out


def test_help_flag_is_handled_as_help_not_as_a_server() -> None:
    # legacy's `legacy-server --help` starts the server instead of
    # printing help. That is the defect this test pins down.
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--help"])
    assert excinfo.value.code == 0
