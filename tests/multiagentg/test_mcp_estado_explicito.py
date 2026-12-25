"""The state directory a command names is the store it writes and reads (P-126).

The persistence directory of the vendored store is an environment variable
(`OH_PERSISTENCE_DIR`) that travels with the process: a shell where
`mag server` ran, a test that left it set, a CI runner with it exported.
The CLI used to pin it with `setdefault`, so the value the process already
carried won and `mag mcp --state-dir B add` answered 0, printed «servidor X
configurado» and wrote the entry into the OTHER store, leaving B empty —a
success that lied, found by CI run 47111938221 on two tests of
`test_vendor_mcp_superficies.py` that waited 600 s for a file the command
never wrote.

What is checked here is the rule that replaces it: the named state directory
wins, whatever the environment inherited, for `add`, `list` and `remove`;
with no state directory named the inherited value is still honoured, which
is what keeps `mag mcp` agreeing with `mag server` about which store is the
user's. The secret that enters by the standard input never reaches the
settings file in clear text nor the command's own output.

The commands run as real subprocesses with a copy of this environment, the
same way `_run_mcp` launches them, so what is measured is the whole CLI.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]
URL = "http://127.0.0.1:9/mcp"
SECRETO = "tok-secreto-de-la-prueba-estado"
CLAVE_DE_PRUEBA = "test-only-encryption-key"


def _entorno(**cambios: str) -> dict[str, str]:
    """A CLI's environment launched from here: the vendor on the path.

    The ambient variables are inherited on purpose —that is what a shell
    carries—, so each test decides which of them the child holds. The
    product's own default state directory is pointed at the test's folder
    so nothing here reads the user's real one.
    """
    entorno = dict(os.environ)
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ / "src"), str(RAIZ / "vendor"), entorno.get("PYTHONPATH", "")]
    )
    # The ambient store and key never decide a test: each one names what it
    # wants (R7 of spec 016), and no test reads the user's real state.
    entorno.pop("OH_PERSISTENCE_DIR", None)
    entorno.pop("OH_SECRET_KEY", None)
    # These tests cover state routing, not the OS key store. Encryption stays
    # on, using an explicit non-secret key instead of the user's DPAPI profile.
    entorno["OH_SECRET_KEY"] = CLAVE_DE_PRUEBA
    entorno.update(cambios)
    return entorno


def _mag(*argumentos: str, entorno: dict[str, str], secreto: str | None = None):
    """`mag mcp <argumentos>` as a subprocess, with the environment given."""
    return subprocess.run(
        [sys.executable, "-m", "multiagentg.presentation.cli", "mcp", *argumentos],
        input=f"{secreto}\n" if secreto is not None else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=entorno,
        timeout=PLAZO_PROCESO_S,
    )


def _esperar(ruta: Path, aguja: str) -> str:
    """The text of a settings file, once it holds `aguja`.

    The vendored store answers before it flushes its file, so a read right
    after the CLI subprocess returns finds a file that does not exist yet
    whenever the machine is loaded (P-129). The wait is for the CONTENT the
    test asserts, never for a fixed time.
    """
    limite = time.monotonic() + PLAZO_PROCESO_S
    while time.monotonic() < limite:
        try:
            texto = ruta.read_text(encoding="utf-8")
        except OSError:
            texto = ""
        if aguja in texto:
            return texto
        time.sleep(0.1)
    raise AssertionError(f"{ruta} no llegó a tener {aguja!r} en {PLAZO_PROCESO_S} s")


def test_el_estado_que_se_nombra_gana_sobre_el_entorno_heredado(tmp_path):
    """`mag mcp --state-dir B add` writes in B, never in the inherited store."""
    propio = tmp_path / "propio"
    heredado = tmp_path / "heredado"
    propio.mkdir()
    heredado.mkdir()
    alta = _mag(
        "--state-dir",
        str(propio),
        "add",
        "nombrado",
        "--url",
        URL,
        "--autorizacion",
        "bearer",
        entorno=_entorno(
            MULTIAGENTG_HOME=str(tmp_path / "defecto"),
            OH_PERSISTENCE_DIR=str((heredado / "agente").resolve()),
        ),
        secreto=SECRETO,
    )
    assert alta.returncode == 0, alta.stdout + alta.stderr
    assert "nombrado" in alta.stdout
    # The entry lands where the command was told to, and the secret of the
    # standard input is not in the file in clear text nor in the answer.
    ajustes = _esperar(propio / "agente" / "settings.json", '"nombrado"')
    assert '"nombrado"' in ajustes
    assert SECRETO not in ajustes
    assert SECRETO not in alta.stdout + alta.stderr
    assert not (heredado / "agente" / "settings.json").exists()


def test_listar_y_quitar_leen_el_estado_nombrado(tmp_path):
    """With the environment pointing elsewhere, `list` and `remove` read the
    state directory the command names."""
    propio = tmp_path / "propio"
    heredado = tmp_path / "heredado"
    limpio = _entorno(MULTIAGENTG_HOME=str(tmp_path / "defecto"))
    assert (
        _mag(
            "--state-dir",
            str(propio),
            "add",
            "del-propio",
            "--url",
            URL,
            entorno=limpio,
        ).returncode
        == 0
    )
    assert (
        _mag(
            "--state-dir",
            str(heredado),
            "add",
            "del-heredado",
            "--url",
            URL,
            entorno=limpio,
        ).returncode
        == 0
    )
    _esperar(propio / "agente" / "settings.json", '"del-propio"')
    _esperar(heredado / "agente" / "settings.json", '"del-heredado"')
    entorno = _entorno(
        MULTIAGENTG_HOME=str(tmp_path / "defecto"),
        OH_PERSISTENCE_DIR=str((heredado / "agente").resolve()),
    )
    lista = _mag("--state-dir", str(propio), "list", entorno=entorno)
    assert lista.returncode == 0, lista.stdout + lista.stderr
    assert "del-propio" in lista.stdout
    assert "del-heredado" not in lista.stdout
    baja = _mag("--state-dir", str(propio), "remove", "del-propio", entorno=entorno)
    assert baja.returncode == 0, baja.stdout + baja.stderr
    assert '"del-propio"' not in (propio / "agente" / "settings.json").read_text(
        encoding="utf-8"
    )
    # The other store, the one the environment named, keeps its own entry.
    heredado_texto = (heredado / "agente" / "settings.json").read_text(encoding="utf-8")
    assert '"del-heredado"' in heredado_texto


def test_sin_estado_nombrado_se_honra_el_entorno_heredado(tmp_path):
    """With no state directory named, the inherited value is still the one.

    That is the agreement with `mag server`, which honours the variable the
    environment already carries (`_persistencia_vendor`); the change that
    makes a named directory win must not take it away from this case.
    """
    defecto = tmp_path / "defecto"
    heredado = tmp_path / "heredado"
    alta = _mag(
        "add",
        "sin-nombrar",
        "--url",
        URL,
        entorno=_entorno(
            MULTIAGENTG_HOME=str(defecto),
            OH_PERSISTENCE_DIR=str((heredado / "agente").resolve()),
        ),
    )
    assert alta.returncode == 0, alta.stdout + alta.stderr
    assert "sin-nombrar" in alta.stdout
    ajustes = _esperar(heredado / "agente" / "settings.json", '"sin-nombrar"')
    assert '"sin-nombrar"' in ajustes
    assert not (defecto / "agente" / "settings.json").exists()


def test_el_estado_por_defecto_nombrado_gana_sobre_el_heredado(tmp_path):
    """Naming the default directory is still naming it (R7 of spec 016).

    The old rule compared paths: a named directory equal to the default was
    «the default», so an inherited store and key won. Only the flag decides.
    """
    defecto = tmp_path / "defecto"
    heredado = tmp_path / "heredado"
    limpio = _entorno(MULTIAGENTG_HOME=str(defecto))
    assert (
        _mag(
            "--state-dir",
            str(defecto),
            "add",
            "del-defecto",
            "--url",
            URL,
            entorno=limpio,
        ).returncode
        == 0
    )
    _esperar(defecto / "agente" / "settings.json", '"del-defecto"')
    # Another store and another key in the environment: the named default
    # directory still wins, with its own key.
    ajeno = _entorno(
        MULTIAGENTG_HOME=str(defecto),
        OH_PERSISTENCE_DIR=str((heredado / "agente").resolve()),
        OH_SECRET_KEY="clave-ajena-al-estado-por-defecto",
    )
    alta = _mag("--state-dir", str(defecto), "add", "otro", "--url", URL, entorno=ajeno)
    assert alta.returncode == 0, alta.stdout + alta.stderr
    ajustes = _esperar(defecto / "agente" / "settings.json", '"otro"')
    assert '"del-defecto"' in ajustes
    assert not (heredado / "agente" / "settings.json").exists()


def test_logout_y_lista_leen_el_estado_nombrado(tmp_path):
    """`logout` and `list` follow the named store, never the inherited one."""
    propio = tmp_path / "propio"
    heredado = tmp_path / "heredado"
    limpio = _entorno(MULTIAGENTG_HOME=str(tmp_path / "defecto"))
    for estado, nombre in ((propio, "oauth-propio"), (heredado, "oauth-heredado")):
        alta = _mag(
            "--state-dir",
            str(estado),
            "add",
            nombre,
            "--url",
            URL,
            "--autorizacion",
            "oauth2",
            "--client-id",
            "app-de-prueba",
            entorno=limpio,
            secreto="secreto-estatico-de-la-prueba",
        )
        assert alta.returncode == 0, alta.stdout + alta.stderr
    _esperar(propio / "agente" / "settings.json", '"oauth-propio"')
    _esperar(heredado / "agente" / "settings.json", '"oauth-heredado"')
    entorno = _entorno(
        MULTIAGENTG_HOME=str(tmp_path / "defecto"),
        OH_PERSISTENCE_DIR=str((heredado / "agente").resolve()),
    )
    lista = _mag("--state-dir", str(propio), "list", entorno=entorno)
    assert lista.returncode == 0, lista.stdout + lista.stderr
    assert "oauth-propio" in lista.stdout
    assert "oauth-heredado" not in lista.stdout
    assert "oauth=pending" in lista.stdout
    # A logout that reads the right store finds its server (no state yet: 0).
    baja = _mag("--state-dir", str(propio), "logout", "oauth-propio", entorno=entorno)
    assert baja.returncode == 0, baja.stdout + baja.stderr
    assert "oauth-propio:" in baja.stdout
    assert "estado de OAuth guardado" in baja.stdout
    # And the inherited store keeps its own server untouched.
    otra = _mag("--state-dir", str(heredado), "list", entorno=entorno)
    assert "oauth-heredado" in otra.stdout
    assert "oauth-propio" not in otra.stdout
