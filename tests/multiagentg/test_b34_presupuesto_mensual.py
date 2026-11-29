"""The monthly budget on the `/v1` path: caps, the zero that blocks, the 429 (B-34).

The audit asked for a local budget engine: monthly USD caps at workspace, user
and agent level, a `$0` cap that blocks, a 429 with `Retry-After` when a level
is spent, the reset on the 1st UTC, "what counts" written down, and the whole
thing off until somebody declares a cap. Each of those is one test here, against
the real path —endpoint, router, `LiteLLMTransport`, the ONE accounting— with a
fake brain that reports usage and a profile that declares its price, because
without a declared price there is no money to budget.

Two rules are checked as much as the numbers, because they are the point:

- a declared `0` is a closure, not a tolerance: the first call of the month is
  refused and the brain never hears of it;
- the money is the accounting's money: `UsoV1.gasto` is fed by `dinero_de`, the
  same function that fills `/api/uso/v1`, so a budget cannot disagree with what
  the accounting shows.
"""

from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from multiagentg.domain.budget import (
    AGENT_NONE,
    USER,
    WORKSPACE,
    Budget,
    BudgetError,
    Scope,
    month_key,
    seconds_until_reset,
)
from multiagentg.infrastructure.agent_server import presupuesto as budget_route
from multiagentg.infrastructure.agent_server.agent_server import create_app
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}
_TURNO = {"messages": [{"role": "user", "content": "hola"}]}
#: What the fake provider reports: 1.200 in and 300 out.
USO = {"prompt_tokens": 1200, "completion_tokens": 300, "total_tokens": 1500}
#: The declared price of the profile: 0.5 USD/M in, 1.0 USD/M out.
PRECIO = "[profiles.price]\ninput_per_million = 0.5\noutput_per_million = 1.0\n"
#: The money of one such call, counted exactly as `uso_v1.dinero_de` does.
DINERO_DE_UNA_LLAMADA = 1200 * 0.5 / 1_000_000 + 300 * 1.0 / 1_000_000

#: A fake clock for the month: a fixed instant, so the reset is decided and not
#: waited for.
ENERO = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)
FEBRERO = datetime(2026, 2, 1, 0, 0, 0, tzinfo=UTC)
AMBITOS = Scope(workspace="/ws", user=USER, agent="agente-a")


def _cliente(app):
    # TestClient pretends to be 127.0.0.1: without this `scope["client"]` is
    # "testclient" and our own auth (real loopback) answers 403 every time.
    return TestClient(app, client=("127.0.0.1", 50000))


def _cerebro(tmp_path, monkeypatch, url: str, precio: str = "") -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
    (tmp_path / "brains.toml").write_text(
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        f'base_url = "{url}"\nmodel = "m-local"\n'
        'band = "A"\napi_key_env = ""\n' + precio,
        encoding="utf-8",
    )


def _prefs(tmp_path, texto: str) -> None:
    (tmp_path / "prefs.toml").write_text(texto, encoding="utf-8")


def _chat(cliente, cuerpo=None):
    return cliente.post("/v1/chat/completions", headers=HEADERS, json=cuerpo or _TURNO)


# --- The model: absence is the off switch, zero is a closure -----------------


def test_sin_topes_no_hay_presupuesto() -> None:
    """Three absent keys are the product as shipped: nothing is ever refused."""
    presupuesto = Budget.from_dict(None)
    assert presupuesto.declared() == ()
    assert presupuesto.payload() == {
        "monthly_workspace": None,
        "monthly_user": None,
        "monthly_agent": None,
    }


def test_un_tope_de_cero_es_un_cierre_no_una_tolerancia() -> None:
    """A declared 0.0 is a cap of zero dollars: it is kept, not dropped."""
    presupuesto = Budget.from_dict({"monthly_workspace": 0})
    assert presupuesto.cap_of(WORKSPACE) == 0.0
    assert presupuesto.declared() == ((WORKSPACE, 0.0),)


@pytest.mark.parametrize(
    "valor",
    [-1, "-3", True, [2.0], {"m": 1}, "sk-abcdefghijklmnop"],
)
def test_un_tope_que_no_es_un_numero_se_rechaza_con_su_motivo(valor) -> None:
    with pytest.raises(BudgetError):
        Budget.from_dict({"monthly_user": valor})


def test_una_clave_desconocida_se_ignora() -> None:
    presupuesto = Budget.from_dict({"monthly_workspace": 5.0, "monthly_planet": 1.0})
    assert presupuesto.cap_of(WORKSPACE) == 5.0


# --- The month: UTC, and the reset on the 1st -------------------------------


def test_el_mes_es_utc_y_no_la_zona_del_reloj() -> None:
    """The bucket is the UTC month: a call at 23:30 UTC on the 31st is January."""
    assert month_key(datetime(2026, 1, 31, 23, 30, tzinfo=UTC)) == "2026-01"


def test_el_reinicio_llega_el_dia_1_utc() -> None:
    """The seconds until the reset, from the middle of a month."""
    assert seconds_until_reset(ENERO) == pytest.approx(
        (FEBRERO - ENERO).total_seconds()
    )


# --- The accounting: the check is the accounting's money ---------------------


def test_al_llegar_al_tope_la_siguiente_llamada_se_corta() -> None:
    """One priced call fills a cap of exactly its money; the next one is 429."""
    uso = UsoV1()
    presupuesto = Budget.from_dict({"monthly_workspace": DINERO_DE_UNA_LLAMADA})
    uso.exigir_presupuesto(AMBITOS, presupuesto, ENERO)
    uso.contar(
        "local",
        "m-local",
        _uso(),
        _precio(),
        ambitos=AMBITOS,
        ahora=ENERO,
    )
    with pytest.raises(HTTPException) as corte:
        uso.exigir_presupuesto(AMBITOS, presupuesto, ENERO)
    assert corte.value.status_code == 429


def test_el_429_lleva_el_retry_after_del_limite_que_ya_existe() -> None:
    """The 429 is the rate limiter's, with `Retry-After` to the 1st UTC."""
    uso = UsoV1()
    presupuesto = Budget.from_dict({"monthly_workspace": 0.0})
    with pytest.raises(HTTPException) as corte:
        uso.exigir_presupuesto(AMBITOS, presupuesto, ENERO)
    respuesta = corte.value
    assert respuesta.status_code == 429
    cabeceras = respuesta.headers or {}
    assert cabeceras.get("Retry-After") == str(int(seconds_until_reset(ENERO)))
    assert "workspace" in respuesta.detail


def test_un_tope_de_cero_corta_la_primera_llamada_del_mes() -> None:
    """Nothing spent yet and a cap of 0: zero is already at zero."""
    uso = UsoV1()
    with pytest.raises(HTTPException) as corte:
        uso.exigir_presupuesto(
            AMBITOS, Budget.from_dict({"monthly_workspace": 0.0}), ENERO
        )
    assert corte.value.status_code == 429


def test_lo_que_no_tiene_precio_no_suma_a_ningun_nivel() -> None:
    """A call with no declared price is counted but spends nothing: it cannot
    fill a cap, because there is no number to fill it with."""
    uso = UsoV1()
    presupuesto = Budget.from_dict({"monthly_workspace": 0.001})
    uso.contar("local", "m-local", _uso(), None, ambitos=AMBITOS, ahora=ENERO)
    uso.exigir_presupuesto(AMBITOS, presupuesto, ENERO)  # no se corta


def test_el_dinero_de_una_consulta_cuenta_igual() -> None:
    """A provider query with a declared price fills the cap of its levels."""
    uso = UsoV1()
    presupuesto = Budget.from_dict({"monthly_workspace": 0.004})
    uso.contar_consulta("websearch", "tavily", 0.004, ambitos=AMBITOS, ahora=ENERO)
    with pytest.raises(HTTPException) as corte:
        uso.exigir_presupuesto(AMBITOS, presupuesto, ENERO)
    assert corte.value.status_code == 429


def test_el_dia_1_utc_las_cubetas_empiezan_en_cero() -> None:
    """A month spent does not carry into the next: on the 1st it passes again."""
    uso = UsoV1()
    presupuesto = Budget.from_dict({"monthly_workspace": DINERO_DE_UNA_LLAMADA})
    uso.contar("local", "m-local", _uso(), _precio(), ambitos=AMBITOS, ahora=ENERO)
    with pytest.raises(HTTPException):
        uso.exigir_presupuesto(AMBITOS, presupuesto, ENERO)
    uso.exigir_presupuesto(AMBITOS, presupuesto, FEBRERO)  # reiniciado
    # Y el gasto de febrero es el suyo, no el arrastrado de enero.
    uso.contar("local", "m-local", _uso(), _precio(), ambitos=AMBITOS, ahora=FEBRERO)
    with pytest.raises(HTTPException):
        uso.exigir_presupuesto(AMBITOS, presupuesto, FEBRERO)


def test_sin_topes_nada_se_frena_ni_con_dinero_gastado() -> None:
    """Off is off: with money already spent, no cap declared stops a call."""
    uso = UsoV1()
    uso.contar("local", "m-local", _uso(), _precio(), ambitos=AMBITOS, ahora=ENERO)
    uso.exigir_presupuesto(AMBITOS, Budget.off(), ENERO)


def test_cada_nivel_tiene_su_cuenta() -> None:
    """The three levels are three buckets: one full does not stop the others."""
    uso = UsoV1()
    uso.contar("local", "m-local", _uso(), _precio(), ambitos=AMBITOS, ahora=ENERO)
    # El nivel "usuario", con el tope justo, está agotado y corta.
    with pytest.raises(HTTPException) as corte:
        uso.exigir_presupuesto(
            AMBITOS,
            Budget.from_dict({"monthly_user": DINERO_DE_UNA_LLAMADA}),
            ENERO,
        )
    assert "user" in corte.value.detail
    # Los otros dos, con topes que no se han alcanzado, dejan pasar.
    uso.exigir_presupuesto(AMBITOS, Budget.from_dict({"monthly_workspace": 0.1}), ENERO)
    uso.exigir_presupuesto(AMBITOS, Budget.from_dict({"monthly_agent": 1.0}), ENERO)


def test_un_ambito_vacio_deja_el_nivel_fuera() -> None:
    """A level with no identity is not attributed to anything, and is not cut."""
    uso = UsoV1()
    presupuesto = Budget.from_dict({"monthly_workspace": 0.0})
    uso.exigir_presupuesto(Scope(workspace="", user=USER, agent=""), presupuesto, ENERO)


def test_el_presupuesto_es_la_misma_contabilidad() -> None:
    """What the budget counts is what `/api/uso/v1` shows: the same money."""
    uso = UsoV1()
    uso.contar("local", "m-local", _uso(), _precio(), ambitos=AMBITOS, ahora=ENERO)
    assert uso.resumen()["local"]["dinero"] == pytest.approx(DINERO_DE_UNA_LLAMADA)


def _uso():
    from multiagentg.application.brain_routing.transport import Usage

    return Usage(
        prompt_tokens=USO["prompt_tokens"],
        completion_tokens=USO["completion_tokens"],
        total_tokens=USO["total_tokens"],
    )


def _precio():
    from multiagentg.domain.brain import Price

    return Price(input_per_million=0.5, output_per_million=1.0)


# --- Where it is declared: the product's own prefs, two layers ---------------


def test_la_politica_se_lee_de_prefs_del_estado(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _prefs(tmp_path, "[presupuesto]\nmonthly_workspace = 25.0\n")
    assert budget_route.budget_in_force().cap_of(WORKSPACE) == 25.0


def test_la_capa_del_proyecto_gana_en_sus_claves(tmp_path, monkeypatch) -> None:
    from multiagentg.infrastructure.agent_server.mag_api import CARPETA_MAG

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _prefs(tmp_path, "[presupuesto]\nmonthly_workspace = 25.0\n")
    proyecto = tmp_path / "proyecto"
    (proyecto / CARPETA_MAG).mkdir(parents=True)
    (proyecto / CARPETA_MAG / "prefs.toml").write_text(
        "[presupuesto]\nmonthly_workspace = 1.0\n", encoding="utf-8"
    )
    politica = budget_route.budget_in_force(str(proyecto))
    assert politica.cap_of(WORKSPACE) == 1.0
    # Y sin proyecto, la del estado.
    assert budget_route.budget_in_force().cap_of(WORKSPACE) == 25.0


def test_un_prefs_inservible_no_deja_nada_en_vigor(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _prefs(tmp_path, '[presupuesto]\nmonthly_workspace = "mucho"\n')
    assert budget_route.budget_in_force().declared() == ()


def test_un_tope_con_una_credencial_no_se_declara(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _prefs(tmp_path, '[presupuesto]\nmonthly_agent = "sk-abcdefghijklmnop"\n')
    assert budget_route.budget_in_force().declared() == ()


def test_los_ambitos_nombran_lo_que_el_producto_ya_conoce(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    ambitos = budget_route.scopes(workspace=tmp_path / "ws")
    assert ambitos.workspace == str(tmp_path / "ws")
    assert ambitos.user == USER
    assert ambitos.agent == AGENT_NONE
    # El agente declarado en prefs es el que está en vigor (P-125).
    _prefs(
        tmp_path,
        '[agent]\nmode = "build"\npermission = "preguntar"\ndefinition = "coder"\n',
    )
    assert budget_route.scopes().agent == "coder"


# --- The route: the gate where the owner decided all calls go through --------


def test_sin_topes_la_ruta_no_frena_nada(tmp_path, monkeypatch) -> None:
    """Off is off on the real path: two calls, two answers."""
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(USO))
    ) as servidor:
        _cerebro(tmp_path, monkeypatch, servidor.url, PRECIO)
        cliente = _cliente(create_app(auth_token="t", workspace_path=tmp_path / "ws"))
        primera = _chat(cliente)
        segunda = _chat(cliente)
        assert len(servidor.chats()) == 2
    assert primera.status_code == 200
    assert segunda.status_code == 200


def test_al_llegar_al_tope_el_cerebro_no_recibe_la_llamada(
    tmp_path, monkeypatch
) -> None:
    """A cap of exactly one call's money: the second is 429, and nothing goes out."""
    _prefs(
        tmp_path,
        f"[presupuesto]\nmonthly_workspace = {DINERO_DE_UNA_LLAMADA}\n",
    )
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(USO))
    ) as servidor:
        _cerebro(tmp_path, monkeypatch, servidor.url, PRECIO)
        cliente = _cliente(create_app(auth_token="t", workspace_path=tmp_path / "ws"))
        primera = _chat(cliente)
        segunda = _chat(cliente)
        chats = len(servidor.chats())
    assert primera.status_code == 200
    assert segunda.status_code == 429
    assert segunda.headers["Retry-After"].isdigit()
    assert int(segunda.headers["Retry-After"]) > 0
    assert chats == 1


def test_un_tope_de_cero_bloquea_todo(tmp_path, monkeypatch) -> None:
    """A workspace cap of zero: nothing is asked of anyone, at all."""
    _prefs(tmp_path, "[presupuesto]\nmonthly_workspace = 0.0\n")
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(USO))
    ) as servidor:
        _cerebro(tmp_path, monkeypatch, servidor.url, PRECIO)
        cliente = _cliente(create_app(auth_token="t", workspace_path=tmp_path / "ws"))
        respuesta = _chat(cliente)
        assert servidor.chats() == []
    assert respuesta.status_code == 429


def test_la_ruta_sigue_pidiendo_credencial(tmp_path, monkeypatch) -> None:
    """P-114: the budget hangs on the /v1 route; without a credential it is 401,
    never 404."""
    _prefs(tmp_path, "[presupuesto]\nmonthly_workspace = 0.0\n")
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(USO))
    ) as servidor:
        _cerebro(tmp_path, monkeypatch, servidor.url, PRECIO)
        cliente = _cliente(create_app(auth_token="t", workspace_path=tmp_path / "ws"))
        respuesta = cliente.post(
            "/v1/chat/completions", headers={"host": "127.0.0.1"}, json=_TURNO
        )
    assert respuesta.status_code == 401


def test_un_perfil_sin_precio_no_gasta_ningun_nivel(tmp_path, monkeypatch) -> None:
    """No declared price: the calls are counted but spend nothing, and a
    positive cap never fills —so nothing is refused."""
    _prefs(tmp_path, "[presupuesto]\nmonthly_workspace = 0.0000001\n")
    with ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(USO))
    ) as servidor:
        _cerebro(tmp_path, monkeypatch, servidor.url)
        cliente = _cliente(create_app(auth_token="t", workspace_path=tmp_path / "ws"))
        primera = _chat(cliente)
        segunda = _chat(cliente)
    assert primera.status_code == 200
    assert segunda.status_code == 200
