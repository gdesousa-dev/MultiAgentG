"""The commands a conversation has: model, agent, subagent and MCP prompts (B-30).

The templates already carry `agent` and `model` in their frontmatter
(`application/comandos.parsear_frontal` returns all four fields) and the CLI threw
two of the three away, so a command could not say which model, which agent or which
subagent it runs with. This is the declaration of what is already written, with one
field more (`subagent`), and the third source a command may come from: the prompts
of an MCP server.

The refusals are the real ones —`domain.secretos.hallazgos` for a credential and
`domain.comando_def.nombre_valido` for a name— so a change in either shows here.
"""

import os
import sys
from types import SimpleNamespace

import pytest

from multiagentg.domain.comando_def import (
    ARCHIVO,
    MCP,
    PLUGIN,
    ComandoInvalido,
    comando,
    deducir,
    fondo,
    nombre_valido,
)
from multiagentg.infrastructure.agent_server.comandos import (
    ComandosError,
    catalogo,
    desde_frontal,
    leer_de_ficheros,
)

PLANTILLA = """---
description: despliega el proyecto
agent: build
model: opus
subagent: auditor
---
Despliega $ARGUMENTS.
"""


# --- The three things a command declares --------------------------------------


def test_un_comando_declara_modelo_agente_y_subagente():
    uno = desde_frontal(PLANTILLA, ARCHIVO, nombre="desplegar")
    assert uno.modelo == "opus"
    assert uno.agente == "build"
    assert uno.subagente == "auditor"
    assert uno.nombre == "desplegar"
    assert uno.cuerpo == "Despliega $ARGUMENTS.\n"


def test_sin_frontal_no_hay_nada_que_declarar():
    uno = desde_frontal("solo texto", ARCHIVO, nombre="sencillo")
    assert (uno.modelo, uno.agente, uno.subagente) == (None, None, None)


def test_un_valor_declarado_que_no_es_nombre_se_niega():
    with pytest.raises(ComandoInvalido):
        comando(nombre="x", origen=ARCHIVO, modelo="no es un nombre de modelo")
    with pytest.raises(ComandoInvalido):
        comando(nombre="x", origen=ARCHIVO, subagente="a/b")


@pytest.mark.parametrize(
    "nombre",
    ["", "   ", "con:dos-puntos", "ruta/o", 12, None],
)
def test_un_nombre_que_no_es_de_comando_no_se_admite(nombre):
    with pytest.raises(ComandoInvalido):
        nombre_valido(nombre)


def test_dos_comandos_con_el_mismo_nombre_se_distingue():
    primero = comando(nombre="test", origen=ARCHIVO)
    comando(nombre="test", origen=PLUGIN)
    vistos = (primero,)
    assert deducir("test", vistos) == "test-2"
    assert deducir("otro", vistos) == "otro"


def test_el_catalogo_tiene_tope():
    muchos = tuple(comando(nombre=f"c{i}", origen=ARCHIVO) for i in range(250))
    assert len(fondo(muchos)) < 250


# --- A file command is read from the project layer -----------------------------


def test_las_plantillas_del_proyecto_son_comandos(tmp_path):
    (tmp_path / ".mag" / "comandos").mkdir(parents=True)
    (tmp_path / ".mag" / "comandos" / "desplegar.md").write_text(
        PLANTILLA, encoding="utf-8"
    )
    comandos = leer_de_ficheros(tmp_path)
    assert [c.nombre for c in comandos] == ["desplegar"]
    assert comandos[0].modelo == "opus"


def test_una_plantilla_enorme_no_se_lee(tmp_path):
    (tmp_path / ".mag" / "comandos").mkdir(parents=True)
    (tmp_path / ".mag" / "comandos" / "enorme.md").write_text(
        "x" * (256 * 1024 + 1), encoding="utf-8"
    )
    with pytest.raises(ComandosError):
        leer_de_ficheros(tmp_path)


def test_sin_carpeta_no_hay_comandos(tmp_path):
    assert leer_de_ficheros(tmp_path) == ()
    assert catalogo(tmp_path) == ()


def test_el_catalogo_junta_las_plantillas_y_los_plugins(tmp_path):
    (tmp_path / ".mag" / "comandos").mkdir(parents=True)
    (tmp_path / ".mag" / "comandos" / "del-proyecto.md").write_text(
        "---\nmodel: sonnet\n---\nhola\n", encoding="utf-8"
    )
    plugin = tmp_path / "plugin"
    (plugin / "commands").mkdir(parents=True)
    (plugin / "commands" / "del-plugin.md").write_text(
        "---\nagent: auditor\n---\nrevisa\n", encoding="utf-8"
    )
    catalogo_ = catalogo(tmp_path, (SimpleNamespace(path=str(plugin)),))
    nombres = {c.nombre: c for c in catalogo_}
    assert set(nombres) == {"del-proyecto", "del-plugin"}
    assert nombres["del-proyecto"].modelo == "sonnet"
    assert nombres["del-plugin"].agente == "auditor"


# --- The prompts of an MCP server are commands --------------------------------


def _prompt(nombre, descripcion="revisa la rama", argumentos=()):
    return SimpleNamespace(
        name=nombre,
        description=descripcion,
        arguments=[SimpleNamespace(name=a, required=True) for a in argumentos],
    )


def test_un_prompt_de_un_servidor_es_un_comando():
    from multiagentg.infrastructure.agent_server.mcp_prompts import prompt_como_comando

    uno = prompt_como_comando(
        _prompt("revisar", argumentos=("rama", "cwd")), "proyecto"
    )
    assert uno.nombre == "revisar"
    assert uno.origen == MCP
    assert uno.servidor == "proyecto"
    assert uno.argumentos == ("rama", "cwd")
    assert uno.cuerpo == "revisa la rama"


def test_los_prompts_de_un_servidor_se_convierten_todos():
    from multiagentg.infrastructure.agent_server.mcp_prompts import comandos_de_prompts

    comandos = comandos_de_prompts([_prompt("uno"), _prompt("dos")], "srv")
    assert [c.nombre for c in comandos] == ["uno", "dos"]


def test_el_mismo_prompt_en_dos_servidores_se_distingue(monkeypatch):
    """Two servers may declare the same prompt name: the second is told apart."""
    from multiagentg.infrastructure.agent_server import mcp_prompts

    monkeypatch.setattr(
        mcp_prompts,
        "leer_prompts",
        lambda servidor, nombre="": mcp_prompts.comandos_de_prompts(
            [_prompt("revisar")], nombre
        ),
    )
    servidores = [
        SimpleNamespace(name="uno", command="python"),
        SimpleNamespace(name="dos", command="python"),
    ]
    comandos = mcp_prompts.leer_de_servidores(servidores)
    assert [c.nombre for c in comandos] == ["revisar", "revisar-2"]
    assert [c.servidor for c in comandos] == ["uno", "dos"]


def test_un_prompt_con_credencial_no_es_un_comando():
    from multiagentg.infrastructure.agent_server.mcp_prompts import (
        prompt_como_comando,
    )

    with pytest.raises(ValueError):
        prompt_como_comando(
            _prompt("tok", descripcion="token: sk-abcdefghijklmnop"), "srv"
        )


def test_un_prompt_con_nombre_que_no_es_de_comando_se_salta():
    from multiagentg.infrastructure.agent_server.mcp_prompts import comandos_de_prompts

    comandos = comandos_de_prompts([_prompt("no:es-nombre"), _prompt("bueno")], "srv")
    assert [c.nombre for c in comandos] == ["bueno"]


def test_un_servidor_que_no_responde_no_rompe_el_menu():
    from multiagentg.infrastructure.agent_server.mcp_prompts import leer_prompts

    assert leer_prompts(SimpleNamespace(command="no-existe-este-comando")) == ()


def test_un_servidor_apagado_no_se_lee():
    from multiagentg.infrastructure.agent_server.mcp_prompts import leer_prompts

    apagado = SimpleNamespace(command="python", enabled=False)
    assert leer_prompts(apagado, "apagado") == ()


# --- A controlled fake MCP server, through the transport the vendor configures ---

#: A fake MCP server, marked as such: a `FastMCP` of one prompt, in a child process.
#: It is the seat that matters —the prompts are read through
#: `openhands.sdk.mcp.config.to_fastmcp_mcp_config` and the fastmcp client the
#: vendored SDK configures, and not through a path invented for them.
SERVIDOR_FALSO = (
    "from fastmcp import FastMCP\n"
    "mcp = FastMCP('falso-de-la-prueba-b30')\n"
    "@mcp.prompt\n"
    "def revisar(rama: str) -> str:\n"
    "    return 'revisa la rama ' + rama\n"
    "mcp.run()\n"
)


def _servidor_real(nombre: str = "falso"):
    """The vendor's own `MCPServer` for the fake one, so the transport is the real one.

    `headless._vendor_on_path` is what puts `vendor/` on `sys.path`, the same one
    `agent_server` measures at import time: without it the vendored SDK is not
    importable and there is no real transport to speak of.
    """
    from multiagentg.infrastructure.agent_server.headless import _vendor_on_path

    _vendor_on_path()
    from openhands.sdk.mcp.config import MCPServer

    return MCPServer(
        command=sys.executable,
        args=["-c", SERVIDOR_FALSO],
        transport="stdio",
        description="fake of the B-30 tests",
    )


def test_los_prompts_de_un_servidor_real_se_leen_por_el_transporte_del_vendor():
    from multiagentg.infrastructure.agent_server.mcp_prompts import leer_prompts

    comandos = leer_prompts(_servidor_real(), "falso")
    assert [c.nombre for c in comandos] == ["revisar"]
    assert comandos[0].origen == MCP
    assert comandos[0].servidor == "falso"
    assert comandos[0].argumentos == ("rama",)


def test_la_configuracion_de_un_servidor_se_le_en_el_formato_que_habla_el_cliente():
    """`to_fastmcp_mcp_config` is the published boundary: the transport and the
    arguments are the vendor's, and a secret never leaks into the config."""
    from multiagentg.infrastructure.agent_server.mcp_prompts import _config_del_servidor

    config = _config_del_servidor(_servidor_real(), "falso")
    assert config is not None
    assert "mcpServers" in config and "falso" in config["mcpServers"]


def test_un_servidor_sin_transporte_no_se_lee():
    from multiagentg.infrastructure.agent_server.mcp_prompts import (
        _config_del_servidor,
    )

    vacio = SimpleNamespace(name="vacio")
    assert _config_del_servidor(vacio, "vacio") is None


def test_los_servidores_declarados_salen_de_la_configuracion_del_producto():
    """The menu's seat: the servers are the product's own MCP configuration.

    What is read is the same store `configuracion.listar` reads —the vendor's own
    settings store, its `mcp_config`, sorted by name— so there is one configuration
    of servers and not two. With none declared the answer is no servers and not a
    failure, which is what a state directory that never configured one is.
    """
    from multiagentg.infrastructure.agent_server import mcp_prompts

    servidores = mcp_prompts.servidores_declara()
    assert isinstance(servidores, list)
    for servidor in servidores:
        # A real `MCPServer`: the transport and the auth the server was configured
        # with, which is what a prompt needs and a `Vista` does not carry.
        assert getattr(servidor, "command", None) or getattr(servidor, "url", None)


def test_leer_los_servidores_no_adopta_el_directorio_de_estado(monkeypatch):
    """Reading the servers leaves the environment exactly as it was.

    `configuracion.listar` starts with `_preparar_estado`, which writes
    `OH_PERSISTENCE_DIR` into the environment of whoever asks
    (`configuracion.py:322-334`, a `setdefault` that stays). A reader of the menu is
    not `mag server` nor `mag mcp add`: it reads, it does not adopt a state
    directory. This is the regression that decided not to go through `listar`:
    inheriting that variable redefines where the NEXT write in the same process
    lands, and the failure is a file missing in a directory nobody meant —a CLI
    that was given `--state-dir` and wrote to the default one.
    """
    from multiagentg.infrastructure.agent_server import mcp_prompts

    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)
    antes = dict(os.environ)
    mcp_prompts.servidores_declara()
    assert dict(os.environ) == antes
    assert "OH_PERSISTENCE_DIR" not in os.environ
