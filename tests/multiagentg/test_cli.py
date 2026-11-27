"""Tests for the ``mag`` command-line interface."""

import functools
import os
import socket
import subprocess
import sys
import types
from pathlib import Path

import pytest

from multiagentg import __version__
from multiagentg.infrastructure import clave_secretos, doctor
from multiagentg.presentation import cli

REPO = Path(__file__).resolve().parents[2]

_DPAPI_PROBE = b"p105-dpapi-probe"


@functools.lru_cache(maxsize=1)
def _dpapi_available() -> bool:
    """P-105: does DPAPI encrypt and decrypt on this machine?

    Measured with `clave_secretos` itself (one in-memory
    `proteger`/`desproteger` round trip), not by re-implementing the
    `CryptProtectData` call: with the user profile in the state that turned
    `main`'s `pytest` red on 2026-11-01 (`[WinError 5] Access is denied`), the
    `test_persistencia_vendor_*` group and the `mag secreto` ones died while
    writing the key, on a green tree.
    """
    if sys.platform != "win32":
        return False
    try:
        return (
            clave_secretos.desproteger(clave_secretos.proteger(_DPAPI_PROBE))
            == _DPAPI_PROBE
        )
    except clave_secretos.ClaveSecretosError:
        return False


@pytest.fixture(autouse=True)
def _a_working_backend(monkeypatch):
    """P-105: without a usable DPAPI, `clave_secretos`' backend without a system.

    These tests assert behaviour (the key is set, the vendor receives it, `mag
    secreto` stores and removes), not the DPAPI path: when it does not answer,
    they run against the backend without a system instead of failing because of
    the profile's state.
    """
    if _dpapi_available():
        yield
        return
    # `clave_secretos` picks the backend with `sys.platform`; only its own
    # reference changes, not the process's, which other modules do read.
    monkeypatch.setattr(clave_secretos, "sys", types.SimpleNamespace(platform="linux"))
    yield


def _correr_el_modulo(*args: str) -> subprocess.CompletedProcess[str]:
    """Ejecuta el CLI **como módulo** (`python -m multiagentg.presentation.cli`).

    Es la única forma de ver el defecto: el `mag` instalado pasa por
    `[project.scripts]`, que sí llama a `main()`.
    """
    ya_este = [x for x in os.environ.get("PYTHONPATH", "").split(os.pathsep) if x]
    pythonpath = os.pathsep.join([str(REPO / "src"), *ya_este])
    return subprocess.run(
        [sys.executable, "-m", "multiagentg.presentation.cli", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        cwd=str(REPO),
        env={**os.environ, "PYTHONPATH": pythonpath},
    )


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
    # An entry point that starts the server when given `--help` instead of
    # printing help is a defect; this test pins it down.
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--help"])
    assert excinfo.value.code == 0


def test_el_modulo_se_ejecuta() -> None:
    """`python -m multiagentg.presentation.cli` tiene que hacer algo (P-001).

    Sin guard `__main__`, `main()` estaba definido pero el intérprete no lo llamaba:
    el comando salía con **éxito vacío** —exit 0 y cero bytes de salida—, que es peor
    que un fallo porque se confunde con una puerta que pasó. Nadie lo notaba con el
    `mag` instalado; lo notaba quien intentara correrlo sin instalar, que es justo
    como se verifica en un taller sin entorno montado.
    """
    resultado = _correr_el_modulo("capas", "--check")
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert "capas: R1..R6" in resultado.stdout


def test_el_codigo_de_salida_del_modulo_llega_al_shell() -> None:
    """Un fallo no se aplanar a 0: el guard es `raise SystemExit(main())`.

    Si el `-m` llamara a `main()` y tirara el entero, la puerta local sería
    decorativa: `python -m ... && git commit` commitearía con las capas rotas.
    """
    resultado = _correr_el_modulo("comando-que-no-existe")
    assert resultado.returncode == 2, resultado.stdout + resultado.stderr


def test_la_version_de_pyproject_y_la_del_lock_no_se_separan() -> None:
    """El `uv.lock` repite la versión del proyecto, y hay que mantenerlos juntos.

    `CONTRIBUTING.md` («Versioning») pide bump en `pyproject.toml` **y** update del
    lock en el mismo commit cuando se toca código de runtime. Lo comprueba CI con
    `uv export --locked` en el paso «Fingerprint dependencies» — pero ese paso es
    justo el que dejó muertos cinco jobs durante media vida del repo, así que la
    comprobación no puede depender de que CI tenga a bien ejecutar nada. Aquí se
    mira en local, leyendo los dos ficheros: si el lock dice otra cosa, el PR se
    va a negro en once segundos y nadie sabe por qué.
    """
    import tomllib

    raiz = REPO
    pyproject = tomllib.loads((raiz / "pyproject.toml").read_text(encoding="utf-8"))
    declarada = pyproject["project"]["version"]

    lock = (raiz / "uv.lock").read_text(encoding="utf-8")
    bloque = lock[lock.index('name = "multiagentg"') :]
    encontrada = bloque.split("version = ", 1)[1].split("\n", 1)[0].strip().strip('"')

    assert encontrada == declarada, (
        f"`pyproject.toml` dice {declarada!r} y `uv.lock` {encontrada!r}: "
        "actualiza el lock en el mismo commit (`uv lock`), o CI fallará en "
        "«Fingerprint dependencies» antes de correr cualquier puerta."
    )


def test_la_version_del_paquete_no_retrocede() -> None:
    """La versión declarada no baja de `6.2.39`, el suelo histórico del paquete.

    No es un detalle cosmético: si alguien «arregla» la versión del paquete
    bajándola, el bump que pide CONTRIBUTING desaparece y se pierde la señal de
    que el código ya cambió. Se comprueba el orden, no el número exacto.
    """
    import tomllib

    declarada = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    suelo = (6, 2, 39)
    actual = tuple(int(x) for x in declarada.split("."))
    assert actual >= suelo, f"{declarada} es anterior al suelo de versión {suelo}"


def test_vendor_dir_finds_materialized_tree(tmp_path: Path) -> None:
    (tmp_path / "vendor" / "openhands").mkdir(parents=True)
    anchor = tmp_path / "some" / "deep" / "place.py"
    assert cli._vendor_dir(anchor) == tmp_path / "vendor"


def test_vendor_dir_none_when_absent(tmp_path: Path) -> None:
    assert cli._vendor_dir(tmp_path / "lonely" / "place.py") is None


def test_persistencia_vendor_cuelga_del_estado(tmp_path: Path) -> None:
    """P-027: perfiles, ajustes y caché de skills del vendor no van a ~/.openhands."""
    entorno: dict[str, str] = {}
    ruta = cli._persistencia_vendor(tmp_path / "estado", entorno)
    assert ruta == (tmp_path / "estado" / "agente").resolve()
    assert entorno["OH_PERSISTENCE_DIR"] == str(ruta)


def test_persistencia_vendor_fija_la_clave_de_los_secretos(tmp_path: Path) -> None:
    """P-030: sin `OH_SECRET_KEY` el vendor guarda sus secretos en claro y
    `GET /api/settings` responde 503 (medido el 2026-10-05)."""
    from multiagentg.infrastructure.clave_secretos import clave_de_secretos

    entorno: dict[str, str] = {}
    cli._persistencia_vendor(tmp_path / "estado", entorno)
    assert entorno["OH_SECRET_KEY"] == clave_de_secretos(tmp_path / "estado")


def test_persistencia_vendor_respeta_la_clave_elegida(tmp_path: Path) -> None:
    entorno = {"OH_SECRET_KEY": "la-del-operador"}
    cli._persistencia_vendor(tmp_path / "estado", entorno)
    assert entorno["OH_SECRET_KEY"] == "la-del-operador"
    assert not (tmp_path / "estado" / "secretos").exists()


def test_persistencia_vendor_respeta_la_elegida(tmp_path: Path) -> None:
    entorno = {"OH_PERSISTENCE_DIR": str(tmp_path / "mia")}
    assert cli._persistencia_vendor(tmp_path / "estado", entorno) == tmp_path / "mia"
    assert entorno["OH_PERSISTENCE_DIR"] == str(tmp_path / "mia")


def test_persistencia_vendor_carga_las_claves_de_los_proveedores(
    tmp_path: Path,
) -> None:
    """P-030: la clave del instalador ya no va a `setx`; el servidor la carga de
    su almacén protegido antes de resolver los cerebros."""
    from multiagentg.infrastructure import clave_secretos

    estado = tmp_path / "estado"
    clave_secretos.guardar_clave(estado, "MAG_BRAIN_OPENROUTER_API_KEY", "sk-prueba")
    entorno: dict[str, str] = {}
    cli._persistencia_vendor(estado, entorno)
    assert entorno["MAG_BRAIN_OPENROUTER_API_KEY"] == "sk-prueba"


def test_mag_secreto_guarda_por_la_entrada_estandar_y_no_enseña_el_valor(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import io

    from multiagentg.infrastructure import clave_secretos

    monkeypatch.setattr(sys, "stdin", io.StringIO("sk-secreta-de-prueba\r\n"))
    codigo = cli.main(
        ["secreto", "--state-dir", str(tmp_path), "guardar", "MAG_BRAIN_X_API_KEY"]
    )
    salida = capsys.readouterr()
    assert codigo == 0
    assert "MAG_BRAIN_X_API_KEY" in salida.out
    assert "sk-secreta-de-prueba" not in salida.out + salida.err
    entorno: dict[str, str] = {}
    clave_secretos.cargar_claves(tmp_path, entorno)
    assert entorno["MAG_BRAIN_X_API_KEY"] == "sk-secreta-de-prueba"


def test_mag_secreto_lista_y_quita(tmp_path: Path, monkeypatch, capsys) -> None:
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO("valor"))
    cli.main(
        ["secreto", "--state-dir", str(tmp_path), "guardar", "MAG_BRAIN_X_API_KEY"]
    )
    capsys.readouterr()
    assert cli.main(["secreto", "--state-dir", str(tmp_path), "lista"]) == 0
    assert capsys.readouterr().out.split() == ["MAG_BRAIN_X_API_KEY"]
    assert (
        cli.main(
            ["secreto", "--state-dir", str(tmp_path), "quitar", "MAG_BRAIN_X_API_KEY"]
        )
        == 0
    )
    capsys.readouterr()
    assert cli.main(["secreto", "--state-dir", str(tmp_path), "lista"]) == 0
    assert capsys.readouterr().out.strip() == ""
    assert (
        cli.main(
            ["secreto", "--state-dir", str(tmp_path), "quitar", "MAG_BRAIN_X_API_KEY"]
        )
        == 1
    )


def test_mag_secreto_rechaza_un_nombre_no_valido_y_una_entrada_vacia(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO("valor"))
    assert (
        cli.main(["secreto", "--state-dir", str(tmp_path), "guardar", "minuscula"]) == 1
    )
    assert "nombre de clave no válido" in capsys.readouterr().out
    monkeypatch.setattr(sys, "stdin", io.StringIO("  \n"))
    assert (
        cli.main(
            ["secreto", "--state-dir", str(tmp_path), "guardar", "MAG_BRAIN_X_API_KEY"]
        )
        == 1
    )
    assert "vacía" in capsys.readouterr().out


CLAVE_DE_PRUEBA = "sk-ABCDEFGHIJKLMNOPQRSTUV"


def _bitacora_de_prueba(tmp_path, *, viejo=False):
    """A state dir with a bitácora run; with `viejo`, an older run too."""
    from multiagentg.infrastructure.logs import bitacora

    if viejo:
        primero = bitacora.iniciar(tmp_path)
        bitacora.escribir(primero, "server", "arranque-viejo")
        primero.rename(tmp_path / "logs" / "20000101T000000")
    nuevo = bitacora.iniciar(tmp_path)
    bitacora.escribir(nuevo, "server", "arranque-nuevo", {"port": 8314})
    bitacora.escribir(nuevo, "ui", "pantalla-lista")
    return nuevo


def test_mag_logs_muestra_el_ultimo_arranque_con_su_retencion(tmp_path, capsys) -> None:
    _bitacora_de_prueba(tmp_path, viejo=True)
    assert cli.main(["logs", "--state-dir", str(tmp_path)]) == 0
    salida = capsys.readouterr().out
    assert "arranque-nuevo" in salida
    assert "pantalla-lista" in salida
    assert "arranque-viejo" not in salida
    assert "retención: 5 MiB por fichero, 7 días por arranque" in salida


def test_mag_logs_filtra_por_arranque(tmp_path, capsys) -> None:
    _bitacora_de_prueba(tmp_path, viejo=True)
    codigo = cli.main(
        ["logs", "--state-dir", str(tmp_path), "--run", "20000101T000000"]
    )
    assert codigo == 0
    salida = capsys.readouterr().out
    assert "arranque-viejo" in salida
    assert "arranque-nuevo" not in salida


def test_mag_logs_filtra_por_ambito(tmp_path, capsys) -> None:
    _bitacora_de_prueba(tmp_path)
    assert cli.main(["logs", "--state-dir", str(tmp_path), "--ambito", "ui"]) == 0
    salida = capsys.readouterr().out
    assert "pantalla-lista" in salida
    assert "arranque-nuevo" not in salida
    assert "1 registros" in salida


def test_mag_logs_run_desconocido_lista_los_arranques(tmp_path, capsys) -> None:
    _bitacora_de_prueba(tmp_path, viejo=True)
    codigo = cli.main(["logs", "--state-dir", str(tmp_path), "--run", "no-existe"])
    assert codigo == 1
    salida = capsys.readouterr().out
    assert "arranque no-existe no existe" in salida
    assert "20000101T000000" in salida


def test_mag_logs_ambito_desconocido_lista_los_ambitos(tmp_path, capsys) -> None:
    _bitacora_de_prueba(tmp_path)
    codigo = cli.main(["logs", "--state-dir", str(tmp_path), "--ambito", "fantasma"])
    assert codigo == 1
    salida = capsys.readouterr().out
    assert "sin registros" in salida
    assert "server, ui" in salida


def test_mag_logs_sin_arranques_no_inventa_ninguno(tmp_path, capsys) -> None:
    assert cli.main(["logs", "--state-dir", str(tmp_path)]) == 1
    assert "sin arranques" in capsys.readouterr().out


def test_mag_logs_export_nunca_lleva_una_clave(tmp_path, capsys) -> None:
    """The planted key is in the log file; the zip the CLI writes must not
    carry it, in any line, and the manifest counts the masked ones."""
    import json
    import zipfile

    from multiagentg.domain import secretos
    from multiagentg.infrastructure.logs import bitacora

    nuevo = _bitacora_de_prueba(tmp_path)
    bitacora.escribir(nuevo, "server", f"token {CLAVE_DE_PRUEBA}")
    (nuevo / "server.log").write_text(
        (nuevo / "server.log").read_text(encoding="utf-8")
        + f'{{"ts": "2026-11-27T07:00:00+00:00", "mensaje": "{CLAVE_DE_PRUEBA}"\n',
        encoding="utf-8",
    )  # a line rotation cut in half, with the key inside
    destino = tmp_path / "diag.zip"
    codigo = cli.main(["logs", "--state-dir", str(tmp_path), "export", str(destino)])
    assert codigo == 0
    salida = capsys.readouterr().out
    assert "2 líneas enmascaradas" in salida
    with zipfile.ZipFile(destino) as zip:
        assert json.loads(zip.read("manifest.json"))["lineas_enmascaradas"] == 2
        for nombre in zip.namelist():
            if not nombre.endswith(".log"):
                continue
            contenido = zip.read(nombre).decode("utf-8")
            assert CLAVE_DE_PRUEBA not in contenido
            for linea in contenido.splitlines():
                assert secretos.hallazgos(linea) == ()


def test_mag_logs_export_con_run_limita_el_zip(tmp_path, capsys) -> None:
    import zipfile

    _bitacora_de_prueba(tmp_path, viejo=True)
    destino = tmp_path / "solo-viejo.zip"
    codigo = cli.main(
        [
            "logs",
            "--state-dir",
            str(tmp_path),
            "--run",
            "20000101T000000",
            "export",
            str(destino),
        ]
    )
    assert codigo == 0
    with zipfile.ZipFile(destino) as zip:
        nombres = zip.namelist()
    assert "logs/20000101T000000/server.log" in nombres
    assert len([n for n in nombres if n.endswith(".log")]) == 1


def test_mag_logs_export_a_ruta_inexistente_lo_dice(tmp_path, capsys) -> None:
    _bitacora_de_prueba(tmp_path)
    destino = tmp_path / "no-existe" / "diag.zip"
    codigo = cli.main(["logs", "--state-dir", str(tmp_path), "export", str(destino)])
    assert codigo == 1
    assert "Error:" in capsys.readouterr().out
