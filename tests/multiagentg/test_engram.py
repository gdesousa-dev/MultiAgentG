"""Engram behind the configuration: the door, the refusal, the degradation (P-121).

The pure half (where Engram is, what the door does without a server) runs here
without the vendor. The half that talks to a real MCP server —saving a decision,
recalling it in a later session, seeding the agent's settings— runs in
`test_engram_sonda.py`, in a process with `vendor/` on the path and against a
controlled fake server. The rule about credentials is in `test_secretos.py` and
what the gate does with a memory write, in `test_gate_mcp.py`.
"""

import sys
from types import SimpleNamespace

import pytest

from multiagentg.infrastructure.brain_health import destinos
from multiagentg.infrastructure.engram import (
    NO_DISPONIBLE,
    RECHAZADA,
    ConfigEngram,
    ConfigEngramInvalida,
    MemoriaEngram,
    sembrar,
)

# Where Engram is


def test_nothing_configured_is_the_normal_case_not_an_error():
    assert ConfigEngram().configurada is False
    assert ConfigEngram.desde_entorno({}).configurada is False


@pytest.mark.parametrize("valor", ["0", "false", "No", "OFF"])
def test_the_switch_turns_engram_off(valor):
    ajuste = ConfigEngram.desde_entorno(
        {"MAG_ENGRAM": valor, "MAG_ENGRAM_COMANDO": "engram-mcp"}
    )
    assert ajuste.configurada is False
    assert MemoriaEngram(ajuste).motivo.startswith("Engram is switched off")


def test_a_stdio_command_and_its_arguments_come_from_the_environment():
    ajuste = ConfigEngram.desde_entorno(
        {
            "MAG_ENGRAM_COMANDO": "engram-mcp",
            "MAG_ENGRAM_ARGUMENTOS": "--store D:/memoria",
        }
    )
    assert ajuste.comando == "engram-mcp"
    assert ajuste.argumentos == ("--store", "D:/memoria")
    assert ajuste.configurada is True


def test_the_arguments_can_be_a_json_list_so_a_path_with_spaces_survives():
    ajuste = ConfigEngram.desde_entorno(
        {
            "MAG_ENGRAM_COMANDO": "python",
            "MAG_ENGRAM_ARGUMENTOS": '["-m", "engram", "D:/mi memoria/store"]',
        }
    )
    assert ajuste.argumentos == ("-m", "engram", "D:/mi memoria/store")


def test_a_remote_server_is_a_url_and_its_transport():
    ajuste = ConfigEngram.desde_entorno(
        {"MAG_ENGRAM_URL": "http://127.0.0.1:8765/mcp", "MAG_ENGRAM_TRANSPORTE": "http"}
    )
    assert ajuste.url == "http://127.0.0.1:8765/mcp"
    assert ajuste.transporte == "http"


def test_both_destinations_at_once_is_a_configuration_error():
    with pytest.raises(ConfigEngramInvalida):
        ConfigEngram(comando="engram-mcp", url="http://127.0.0.1:8765/mcp")


def test_a_transport_without_a_url_names_nothing():
    with pytest.raises(ConfigEngramInvalida):
        ConfigEngram.desde_entorno({"MAG_ENGRAM_TRANSPORTE": "sse"})


@pytest.mark.parametrize("espera", ["4", "301", "mucho"])
def test_a_wait_out_of_range_or_not_a_number_is_an_error(espera):
    with pytest.raises(ConfigEngramInvalida):
        ConfigEngram.desde_entorno(
            {"MAG_ENGRAM_COMANDO": "engram-mcp", "MAG_ENGRAM_ESPERA_S": espera}
        )


def test_broken_json_arguments_are_an_error_not_a_guess():
    with pytest.raises(ConfigEngramInvalida):
        ConfigEngram.desde_entorno(
            {"MAG_ENGRAM_COMANDO": "x", "MAG_ENGRAM_ARGUMENTOS": '["sin cerrar'}
        )


def test_the_token_never_appears_in_the_repr():
    ajuste = ConfigEngram(url="https://engram.mi-red/mcp", token="secreto-que-no-se-ve")
    assert "secreto-que-no-se-ve" not in repr(ajuste)


def test_a_token_in_clear_text_to_a_public_host_is_refused(monkeypatch):
    monkeypatch.setattr(destinos, "_resolver", lambda host, puerto: ["93.184.216.34"])
    with pytest.raises(ConfigEngramInvalida):
        ConfigEngram(url="http://engram.example.com/mcp", token="tok-secreto")


def test_the_same_token_over_https_or_on_this_machine_is_fine(monkeypatch):
    def resolver(host, puerto):
        return ["127.0.0.1"] if host == "127.0.0.1" else ["93.184.216.34"]

    monkeypatch.setattr(destinos, "_resolver", resolver)
    ConfigEngram(url="https://engram.example.com/mcp", token="tok-secreto")
    ConfigEngram(url="http://127.0.0.1:8765/mcp", token="tok-secreto")


# The door: refusal and degradation, without any server


def test_with_nothing_configured_the_product_answers_and_does_not_raise():
    memoria = MemoriaEngram(ConfigEngram())
    assert memoria.guardar("titulo", "contenido").estado == NO_DISPONIBLE
    assert memoria.recordar("algo").estado == NO_DISPONIBLE
    assert "not configured" in memoria.motivo


def test_a_memory_with_a_credential_is_refused_before_anything_is_sent():
    from multiagentg.domain.secretos import ASIGNACION_DE_SECRETO

    memoria = MemoriaEngram(ConfigEngram(comando="un-servidor-que-no-arranca"))
    resultado = memoria.guardar("la clave", "usar MAG_AUTH_TOKEN=abcdefgh12345678")
    assert resultado.estado == RECHAZADA
    assert resultado.ok is False
    assert ASIGNACION_DE_SECRETO in resultado.mensaje


def test_seeding_with_nothing_configured_writes_nothing():
    assert sembrar(None, entorno={}) == "sin configurar"


def test_a_wrong_configuration_is_said_and_does_not_raise(monkeypatch):
    # With a destination set and no vendor on the path, the seeding says why it
    # could not be done instead of stopping the server from starting.
    #
    # The settings store of the vendored tree is a global singleton, so what a
    # previous test left built is the one this seeding writes into: on a machine
    # that already has one (this repo's own CI runner), the answer is
    # "sembrado" and this test then measures nothing. The vendor's own contract
    # is that a store which cannot be built RAISES, and that is the case this
    # test is about, so the store is made unavailable where the seeding
    # RESOLVES it: a stand-in for the module it imports the function from,
    # whose get_settings_store raises. The answer is then the reason, whatever
    # the rest of the process has built, and nothing else is touched, because
    # monkeypatch restores the entry on teardown.

    def sin_almacen(*args, **kwargs):
        raise OSError("el almacen de ajustes no esta construido")

    monkeypatch.setitem(
        sys.modules,
        "openhands.agent_server.persistence",
        SimpleNamespace(get_settings_store=sin_almacen),
    )
    assert sembrar(None, entorno={"MAG_ENGRAM_COMANDO": "engram-mcp"}).startswith(
        "sin sembrar"
    )
    assert sembrar(
        None,
        entorno={"MAG_ENGRAM_COMANDO": "x", "MAG_ENGRAM_ESPERA_S": "mucho"},
    ).startswith("sin sembrar")
