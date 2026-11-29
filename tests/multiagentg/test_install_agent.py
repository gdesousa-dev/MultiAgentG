"""`mag install-agent`: instala de verdad, pregunta antes y verifica que responde.

Los gestores (`npm`, `uv`) son ejecutables falsos en una carpeta temporal que es
todo el PATH del test (`gestor_falso.py`): se lanzan como procesos reales, así
que un instalador que devolviera instrucciones, o que no ejecutara nada, falla.
"""

import io
import json
import os
import shutil
import sys

import pytest

from multiagentg.application.agent_install import Salida
from multiagentg.domain import agents
from multiagentg.infrastructure.installer import (
    EntornoLocal,
    detect_agents,
    install_agent,
    uninstall_agent,
)
from multiagentg.presentation import cli
from tests.multiagentg import gestor_falso
from tests.multiagentg.plazos import PLAZO_PROCESO_S


def _espec(nombre: str) -> str:
    """El paquete con la versión fijada, tal como lo pide el gestor (P-063)."""
    agente = agents.buscar(nombre)
    assert agente is not None
    return agents.especificacion(agente)


def _si(plan):
    return True


# ---- El hash fijado por agente (P-063) --------------------------------------
# El instalador compara el hash del catálogo con el que el registro publica para
# la versión fijada y rechaza la instalación si no coincide: sin gestor ejecutado
# no queda nada instalado.


def _hash_falso(nombre: str) -> str:
    agente = agents.buscar(nombre)
    assert agente is not None
    if agente.gestor == agents.NPM:
        return "sha512-" + "A" * 86
    return "f" * 64


def _json_pypi(digest: str, version: str = "0.86.2") -> str:
    """Lo que PyPI publica para la versión, con su sha256 por archivo."""
    return json.dumps(
        {
            "urls": [
                {
                    "filename": f"aider_chat-{version}-py3-none-any.whl",
                    "digests": {"sha256": digest},
                },
                {
                    "filename": f"aider_chat-{version}.tar.gz",
                    "digests": {"sha256": "e" * 64},
                },
            ]
        }
    )


class _EntornoConPyPI:
    """`EntornoLocal`, pero PyPI contesta lo que el test decide.

    `uv tool install` no admite hash, así que el digest se lee antes de instalar:
    quien presenta el entorno es también quien puede responder por el registro.
    """

    def __init__(self, codigo: int = 0, digest: str = "") -> None:
        self._real = EntornoLocal()
        self._codigo = codigo
        self._digest = digest

    def localizar(self, ejecutable: str) -> str | None:
        return self._real.localizar(ejecutable)

    def ejecutar(self, comando, timeout_seg: int) -> Salida:
        return self._real.ejecutar(comando, timeout_seg)

    def integridad_publicada(self, paquete: str, version: str) -> Salida:
        if self._codigo != 0:
            return Salida(self._codigo, "no se pudo leer el registro de " + paquete)
        return Salida(0, _json_pypi(self._digest, version))


def test_con_el_hash_fijado_instala_y_pregunta_al_registro(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is True, resultado
    assert [(c["gestor"], c["argv"]) for c in falsos.consultadas()] == [
        ("npm", ["view", _espec("claude"), "dist.integrad"])
    ]
    assert falsos.presentes() == ["claude"]


def test_si_el_hash_publicado_no_coincide_no_se_instala_nada(tmp_path, monkeypatch):
    agente = agents.buscar("claude")
    assert agente is not None
    falsos = gestor_falso.montar(
        tmp_path, monkeypatch, registro={_espec("claude"): _hash_falso("claude")}
    )
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert "integridad" in resultado.message.lower()
    assert _espec("claude") in resultado.message
    assert agente.hash[:16] in resultado.hint
    assert falsos.presentes() == [], "el gestor llegó a instalar"
    assert falsos.llamadas() == []


def test_si_el_registro_no_publica_el_hash_no_se_instala_nada(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch, registro={_espec("claude"): ""})
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert falsos.presentes() == []
    assert falsos.llamadas() == []


def test_si_el_registro_no_responde_no_se_instala_nada(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_REGISTRO", json.dumps({}))
    resultado = install_agent("codex", confirmar=_si)
    assert resultado.success is False
    assert "no se pudo comprobar" in resultado.message.lower()
    assert falsos.presentes() == []
    assert falsos.llamadas() == []


def test_uv_instala_cuando_el_digest_de_pypi_coincide(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    agente = agents.buscar("aider")
    assert agente is not None
    entorno = _EntornoConPyPI(digest=agente.hash)
    resultado = install_agent("aider", confirmar=_si, entorno=entorno)
    assert resultado.success is True, resultado
    assert falsos.presentes() == ["aider"]
    assert [(c["gestor"], c["argv"]) for c in falsos.llamadas()] == [
        ("uv", ["tool", "install", "--python", "3.12", _espec("aider")])
    ]


def test_uv_no_instala_si_el_digest_de_pypi_no_coincide(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    entorno = _EntornoConPyPI(digest=_hash_falso("aider"))
    resultado = install_agent("aider", confirmar=_si, entorno=entorno)
    assert resultado.success is False
    assert "integridad" in resultado.message.lower()
    assert _espec("aider") in resultado.message
    assert falsos.presentes() == [], "uv llegó a instalar"
    assert falsos.llamadas() == []


def test_uv_no_instala_si_no_se_puede_leer_el_digest(tmp_path, monkeypatch):
    """Un pin que no se comprueba no es un pin: sin respuesta, no se instala."""
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    entorno = _EntornoConPyPI(codigo=1)
    resultado = install_agent("aider", confirmar=_si, entorno=entorno)
    assert resultado.success is False
    assert "no se pudo comprobar" in resultado.message.lower()
    assert falsos.presentes() == []
    assert falsos.llamadas() == []


def test_ya_instalado_no_consulta_el_registro(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is True
    assert "ya está instalado" in resultado.message
    assert falsos.consultadas() == []
    assert falsos.llamadas() == []


def test_dry_run_no_consulta_el_registro(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    resultado = install_agent("claude", dry_run=True, confirmar=_si)
    assert resultado.success is True
    assert falsos.consultadas() == []
    assert falsos.llamadas() == []


def test_instala_de_verdad_y_verifica_que_responde(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    assert shutil.which("claude") is None

    resultado = install_agent("claude", confirmar=_si)

    assert resultado.success is True, resultado
    ruta = shutil.which("claude")
    assert ruta is not None and os.path.dirname(ruta) == str(falsos.bin)
    assert ruta in resultado.message
    assert "fake-agent 1.2.3" in resultado.message
    llamadas = falsos.llamadas()
    assert [(c["gestor"], c["argv"]) for c in llamadas] == [
        ("npm", ["install", "--global", _espec("claude")])
    ]
    assert detect_agents()["claude"] == ruta


def test_un_agente_de_uv_lleva_el_python_que_admite(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    resultado = install_agent("aider", confirmar=_si)
    assert resultado.success is True, resultado
    assert [(c["gestor"], c["argv"]) for c in falsos.llamadas()] == [
        ("uv", ["tool", "install", "--python", "3.12", _espec("aider")])
    ]


def test_la_confirmacion_recibe_el_comando_exacto_que_se_ejecuta(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    planes = []

    def confirmar(plan):
        planes.append(plan)
        assert falsos.llamadas() == [], "se ejecutó antes de confirmar"
        return True

    install_agent("codex", confirmar=confirmar)

    assert len(planes) == 1
    plan = planes[0]
    assert plan.agente.nombre == "codex"
    assert plan.accion == "instalar"
    assert os.path.basename(plan.comando[0]).split(".")[0] == "npm"
    assert list(plan.comando[1:]) == falsos.llamadas()[0]["argv"]


@pytest.mark.parametrize("respuesta", [lambda plan: False, None])
def test_sin_confirmacion_no_se_ejecuta_nada(tmp_path, monkeypatch, respuesta):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    resultado = install_agent("claude", confirmar=respuesta)
    assert resultado.success is False
    assert "confirm" in resultado.message.lower()
    assert falsos.llamadas() == []
    assert falsos.presentes() == []


def test_dry_run_enseña_el_comando_y_no_ejecuta(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    pedidos = []
    resultado = install_agent(
        "claude", dry_run=True, confirmar=lambda plan: pedidos.append(plan) or True
    )
    assert resultado.success is True
    assert "dry-run" in resultado.message.lower()
    assert f"install --global {_espec('claude')}" in resultado.message
    assert falsos.llamadas() == [] and pedidos == []
    assert falsos.presentes() == []


def test_si_ya_esta_instalado_no_toca_nada(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is True
    assert "ya está instalado" in resultado.message
    assert falsos.llamadas() == []


def test_sin_el_gestor_dice_cual_falta(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert "npm" in resultado.message


def test_si_el_gestor_falla_lo_dice_con_su_salida(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_GESTOR_FALLA", "1")
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert "falló" in resultado.message
    assert "fallo simulado del gestor" in resultado.hint
    assert falsos.presentes() == []


def test_si_no_queda_en_el_path_no_da_la_instalacion_por_buena(tmp_path, monkeypatch):
    gestor_falso.montar(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_GESTOR_SIN_BIN", "1")
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert "PATH" in resultado.message


def test_si_el_ejecutable_no_responde_no_da_la_instalacion_por_buena(
    tmp_path, monkeypatch
):
    gestor_falso.montar(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_AGENTE_ROTO", "1")
    resultado = install_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert "--version" in resultado.message
    assert "el agente no arranca" in resultado.hint


def test_agente_desconocido_no_ejecuta_nada(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    # Un nombre que nadie ha pedido: hermes, dsh y grok ya dicen por qué no se
    # ofrecen (P-062, test de abajo).
    resultado = install_agent("inexistente", confirmar=_si)
    assert resultado.success is False
    assert "desconocido" in resultado.message.lower()
    assert falsos.llamadas() == []


@pytest.mark.parametrize("nombre", ["hermes", "dsh", "grok"])
def test_un_agente_que_no_se_ofrece_dice_por_que_y_no_ejecuta_nada(
    nombre, tmp_path, monkeypatch
):
    """P-062: salieron del catálogo por no tener paquete verificable."""
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    for accion in (install_agent, uninstall_agent):
        resultado = accion(nombre, confirmar=_si)
        assert resultado.success is False
        assert "no se ofrece" in resultado.message.lower()
        assert agents.NO_OFRECIDOS[nombre] in resultado.hint
    assert falsos.llamadas() == []
    assert not set(agents.NO_OFRECIDOS) & set(agents.KNOWN_AGENTS)


def test_el_nombre_inventado_sigue_siendo_desconocido(tmp_path, monkeypatch):
    gestor_falso.montar(tmp_path, monkeypatch)
    resultado = install_agent("inventado", confirmar=_si)
    assert "desconocido" in resultado.message.lower()
    assert "no se ofrece" not in resultado.message.lower()


def test_los_secretos_de_mag_no_llegan_al_gestor(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    monkeypatch.setenv("MAG_AUTH_TOKEN", "token-de-mag-muy-secreto")
    monkeypatch.setenv("FAKE_SECRETO_VISIBLE", "esto-si-pasa")
    install_agent("claude", confirmar=_si)
    (llamada,) = falsos.llamadas()
    assert llamada["mag_token"] is None
    assert llamada["secreto"] == "esto-si-pasa"


def test_el_entorno_no_pasa_por_un_shell():
    # Con shell, `;` separaría dos órdenes y `$HOME` se expandiría.
    salida = EntornoLocal().ejecutar(
        [
            sys.executable,
            "-c",
            "import sys; print(sys.argv[1])",
            "a b; echo hola $HOME",
        ],
        int(PLAZO_PROCESO_S),
    )
    assert salida.codigo == 0
    assert salida.texto.strip() == "a b; echo hola $HOME"


def test_el_entorno_redacta_los_secretos_de_la_salida(monkeypatch):
    monkeypatch.setenv("MI_API_KEY", "clave-larga-de-verdad-123")
    salida = EntornoLocal().ejecutar(
        [
            sys.executable,
            "-c",
            "import os; print(os.environ['MI_API_KEY'])",
        ],
        int(PLAZO_PROCESO_S),
    )
    assert salida.codigo == 0
    assert "clave-larga-de-verdad-123" not in salida.texto


def test_un_ejecutable_inexistente_es_un_fallo_no_una_excepcion():
    salida = EntornoLocal().ejecutar(["/no/existe/de/verdad"], 5)
    assert salida.codigo != 0
    assert "/no/existe/de/verdad" in salida.texto


# ---- El CLI: pregunta antes de cada agente y dice qué va a ejecutar ----------


def _mag(monkeypatch, entrada, *argv):
    monkeypatch.setattr(sys, "stdin", io.StringIO(entrada))
    return cli.main(["install-agent", *argv])


def test_cli_con_yes_instala_y_muestra_el_comando(tmp_path, monkeypatch, capsys):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    rc = _mag(monkeypatch, "", "claude", "--yes")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert f"install --global {_espec('claude')}" in salida
    assert "fake-agent 1.2.3" in salida
    assert falsos.presentes() == ["claude"]


def test_cli_pregunta_y_solo_instala_si_se_responde_que_si(
    tmp_path, monkeypatch, capsys
):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    rc = _mag(monkeypatch, "n\n", "claude")
    salida = capsys.readouterr().out
    assert rc == 1
    assert f"install --global {_espec('claude')}" in salida
    assert falsos.presentes() == []
    rc = _mag(monkeypatch, "s\n", "claude")
    assert rc == 0, capsys.readouterr().out
    assert falsos.presentes() == ["claude"]


def test_cli_sin_terminal_y_sin_yes_cancela_y_dice_como_seguir(
    tmp_path, monkeypatch, capsys
):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    rc = _mag(monkeypatch, "", "claude")
    salida = capsys.readouterr().out
    assert rc == 1
    assert "--yes" in salida
    assert falsos.presentes() == []


def test_cli_dry_run_no_ejecuta(tmp_path, monkeypatch, capsys):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    rc = _mag(monkeypatch, "", "claude", "--dry-run")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert f"install --global {_espec('claude')}" in salida
    assert falsos.llamadas() == []


def test_cli_agente_desconocido_sale_con_error(tmp_path, monkeypatch, capsys):
    gestor_falso.montar(tmp_path, monkeypatch)
    rc = _mag(monkeypatch, "", "inexistente", "--yes")
    salida = capsys.readouterr().out
    assert rc == 1
    assert "desconocido" in salida.lower()
    assert "claude" in salida


def test_la_ayuda_lista_los_agentes_del_catalogo(capsys):
    with pytest.raises(SystemExit) as salida:
        cli.main(["install-agent", "--help"])
    assert salida.value.code == 0
    texto = capsys.readouterr().out
    for agente in agents.KNOWN_AGENTS:
        assert agente in texto
    assert "--yes" in texto
