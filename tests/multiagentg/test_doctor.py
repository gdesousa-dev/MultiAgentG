"""Tests for the environment self-check."""

import os
import socket
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from multiagentg.infrastructure import doctor


@pytest.fixture
def free_port() -> int:
    """Reserve an ephemeral port and release it for the test to reuse."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def busy_port() -> Iterator[int]:
    """Hold an ephemeral port open for the duration of the test."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        yield holder.getsockname()[1]


def test_check_python_passes_on_a_supported_interpreter() -> None:
    """La regla, probada con un intérprete que sí cumple.

    Se le pasa la versión en vez de mirar la del entorno: así el caso "va bien" se
    prueba igual en un 3.14 (el objetivo del proyecto) y en un 3.11 (este taller).
    """
    result = doctor.check_python((*doctor.MIN_PYTHON, 0))
    assert result.status is doctor.Status.OK
    assert f"{doctor.MIN_PYTHON[0]}.{doctor.MIN_PYTHON[1]}" in result.detail


def test_check_python_fails_on_an_older_interpreter() -> None:
    """Y el caso "va mal", que es el que avisa al usuario de que actualice."""
    viejo = (doctor.MIN_PYTHON[0], doctor.MIN_PYTHON[1] - 1, 0)
    result = doctor.check_python(viejo)
    assert result.status is doctor.Status.FAIL
    assert ".".join(map(str, viejo)) in result.detail
    assert ".".join(map(str, doctor.MIN_PYTHON)) in result.detail
    assert result.hint, "un fallo sin salida no sirve de nada"


def test_check_python_reports_this_interpreter_truthfully() -> None:
    """Sin argumento mira el intérprete de verdad, y dice la verdad sobre él."""
    soportado = sys.version_info[:2] >= doctor.MIN_PYTHON
    result = doctor.check_python()
    assert (result.status is doctor.Status.OK) is soportado


def test_check_port_reports_a_free_port(free_port: int) -> None:
    result = doctor.check_port(free_port)
    assert result.status is doctor.Status.OK
    assert str(free_port) in result.detail


def test_check_port_reports_a_taken_port(busy_port: int) -> None:
    result = doctor.check_port(busy_port)
    assert result.status is doctor.Status.FAIL
    assert result.hint  # an actionable hint must accompany a failure


def test_check_state_dir_creates_and_probes_the_directory(tmp_path) -> None:
    target = tmp_path / "nested" / "state"
    result = doctor.check_state_dir(target)
    assert result.status is doctor.Status.OK
    assert target.is_dir()
    # The write probe must not survive the check.
    assert not (target / ".write-probe").exists()


def test_check_state_dir_fails_on_an_unwritable_parent(tmp_path) -> None:
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory", encoding="utf-8")
    result = doctor.check_state_dir(blocker / "child")
    assert result.status is doctor.Status.FAIL


def test_check_lock_is_available_on_a_clean_directory(tmp_path) -> None:
    result = doctor.check_lock(tmp_path)
    assert result.status is doctor.Status.OK


@pytest.mark.skipif(os.name == "nt", reason="msvcrt locking is not fd-scoped")
def test_check_lock_warns_when_another_instance_holds_it(tmp_path) -> None:
    # A second descriptor on the same file is how a real second process looks
    # from here, so this exercises the contention branch.
    path = tmp_path / "mag.lock"
    # POSIX only; the test is skipped on Windows.
    import fcntl

    holder = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = doctor.check_lock(tmp_path)
    finally:
        fcntl.flock(holder, fcntl.LOCK_UN)
        os.close(holder)
    assert result.status is doctor.Status.WARN
    assert "mag stop" in result.hint


def test_check_agents_never_fails(tmp_path) -> None:
    # A fresh install legitimately has no coding agent; that is a warning,
    # never a hard failure, so `doctor` stays usable in CI.
    result = doctor.check_agents()
    assert result.status in {doctor.Status.OK, doctor.Status.WARN}


def test_exit_code_is_zero_without_failures() -> None:
    checks = (
        doctor.Check("a", doctor.Status.OK, ""),
        doctor.Check("b", doctor.Status.WARN, ""),
        doctor.Check("c", doctor.Status.SKIP, ""),
    )
    assert doctor.exit_code(checks) == 0


def test_exit_code_is_one_on_any_failure() -> None:
    checks = (
        doctor.Check("a", doctor.Status.OK, ""),
        doctor.Check("b", doctor.Status.FAIL, ""),
    )
    assert doctor.exit_code(checks) == 1


def test_render_includes_the_hint_only_when_present() -> None:
    bare = doctor.Check("x", doctor.Status.OK, "detalle").render()
    assert "->" not in bare

    hinted = doctor.Check(
        "x", doctor.Status.FAIL, "detalle", hint="arregla esto"
    ).render()
    assert "arregla esto" in hinted


def test_run_all_returns_every_check_in_order(free_port: int, tmp_path) -> None:
    checks = doctor.run_all(port=free_port, state_dir=tmp_path)
    names = [c.name for c in checks]
    assert names == ["python", "puerto", "estado", "instancia", "agentes", "ollama"]
    # El entorno está limpio; lo único que puede tumbar el código de salida es que
    # el intérprete no llegue al mínimo, y eso se afirma en su caso y en el otro.
    soportado = sys.version_info[:2] >= doctor.MIN_PYTHON
    assert doctor.exit_code(checks) == (0 if soportado else 1)


def test_the_python_floor_is_declared_once_and_repeated_the_same_way() -> None:
    """Una sola versión, dicha igual en los cinco sitios que la dicen.

    Ya pasó una vez: `requires-python` decía 3.14, `.python-version` decía 3.14, CI
    decía 3.14 y `ruff` apuntaba a 3.14, pero `doctor.MIN_PYTHON` decía 3.12. Nada
    lo delataba hasta que alguien corría `mag doctor` en un intérprete intermedio
    (3.13), donde el doctor fallaba y `uv` no dejaba ni instalarlo.
    """
    repo = Path(__file__).resolve().parents[2]
    pyproject = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((repo / "uv.lock").read_text(encoding="utf-8"))

    def piso(texto: str) -> tuple[int, int]:
        mayor, _, resto = texto.strip().lstrip(">= ").partition(".")
        return int(mayor), int(resto.split(".")[0])

    objetivo = pyproject["tool"]["ruff"]["target-version"]  # "py314"
    digitos = objetivo.removeprefix("py")
    declarado = {
        "pyproject.toml": piso(pyproject["project"]["requires-python"]),
        "uv.lock": piso(lock["requires-python"]),
        ".python-version": piso((repo / ".python-version").read_text(encoding="utf-8")),
        "tool.ruff.target-version": (int(digitos[0]), int(digitos[1:])),
        "doctor.MIN_PYTHON": doctor.MIN_PYTHON,
    }
    assert len(set(declarado.values())) == 1, (
        f"la versión de Python se dice de varias formas: {declarado}"
    )


def test_state_dir_sufijo_por_canal(monkeypatch) -> None:
    monkeypatch.delenv("MULTIAGENTG_HOME", raising=False)
    monkeypatch.setenv("MAG_DIR_SUFFIX", " Beta")
    assert doctor.default_state_dir().name == ".multiagentg-beta"
    monkeypatch.setenv("MAG_DIR_SUFFIX", "../../x")
    assert doctor.default_state_dir().name == ".multiagentg"


def test_cli_canal_valido():
    from multiagentg.presentation.cli import build_parser

    assert build_parser().parse_args(["server", "--canal", "beta"]).canal == "beta"
    assert build_parser().parse_args(["server"]).canal == "prod"
