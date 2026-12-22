import json

import pytest

from multiagentg.application.brain_routing.router import (
    BrainRouter,
    HookDenegado,
    HookPideConfirmacion,
    UnknownProfileError,
)
from multiagentg.application.brain_routing.transport import (
    Completion,
    TextChunk,
    ToolCall,
    TransportFailure,
)
from multiagentg.application.ladder.ranking import Band
from multiagentg.domain.brain import BrainProfile, ModelVariant
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore

#: Una herramienta real, en el esquema de la API OpenAI, y la respuesta nativa
#: que le corresponde (P-066).
_HERRAMIENTA_HORA = {
    "type": "function",
    "function": {
        "name": "get_time",
        "description": "Current time of a timezone (an IANA name).",
        "parameters": {
            "type": "object",
            "properties": {"timezone": {"type": "string"}},
            "required": ["timezone"],
        },
    },
}
_LLAMADA_HORA: dict[str, object] = {
    "id": "call-1",
    "type": "function",
    "function": {
        "name": "get_time",
        "arguments": json.dumps({"timezone": "Europe/Paris"}),
    },
}


@pytest.fixture
def store_two_profiles():
    profiles = {
        "local": BrainProfile(
            "local",
            "local",
            "http://127.0.0.1:11434/v1",
            "qwen3:8b",
            "A",
            "",
        ),
        "local2": BrainProfile(
            "local2",
            "local",
            "http://127.0.0.1:11434/v1",
            "qwen3:8b",
            "A",
            "",
        ),
    }
    return BrainProfileStore(profiles=profiles, default_profile="local")


class FakeTransport:
    def __init__(self, script):
        self.script = script
        self.calls = []

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        self.calls.append(profile.name)
        kind, payload = self.script[profile.name]
        if kind == "ok":
            return Completion((TextChunk(payload),))
        raise TransportFailure(payload)


def test_resolve_unknown_model_is_404_not_a_guess(store_two_profiles):
    router = BrainRouter(store_two_profiles, FakeTransport({}))
    with pytest.raises(UnknownProfileError):
        router.resolve("no-existe")


def _perfil_apagado():
    from multiagentg.domain.brain import BrainModel

    return BrainProfile(
        "apagado",
        "openai_compatible",
        "https://x.example/v1",
        "m-off",
        "A",
        "",
        (BrainModel("m-off", False, "active", "manual"),),
    )


def test_resolve_disabled_profile_is_unknown(store_two_profiles):
    from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore

    perfiles = dict(store_two_profiles.profiles)
    perfiles["apagado"] = _perfil_apagado()
    tienda = BrainProfileStore(profiles=perfiles, default_profile="local")
    with pytest.raises(UnknownProfileError):
        BrainRouter(tienda, FakeTransport({})).resolve("apagado")


def test_failover_skips_fully_disabled_profile(store_two_profiles):
    from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore

    perfiles = dict(store_two_profiles.profiles)
    perfiles["apagado"] = _perfil_apagado()
    tienda = BrainProfileStore(profiles=perfiles, default_profile="local")
    router = BrainRouter(
        tienda,
        FakeTransport(
            {
                "local": ("fail", FailureKind.UPSTREAM),
                "local2": ("fail", FailureKind.UPSTREAM),
            }
        ),
    )
    with pytest.raises(TransportFailure):
        router.chat([{"role": "user", "content": "hi"}], model="local")
    assert "apagado" not in router.transport.calls


def test_hook_deny_bloquea_turno_sin_llamar_transporte(store_two_profiles):
    class PuertaDeny:
        def modo(self, nombre):
            assert nombre == "pre_message"
            return "deny"

    router = BrainRouter(
        store_two_profiles,
        FakeTransport({"local": ("ok", "hola")}),
        hook_gate=PuertaDeny(),
    )
    with pytest.raises(TransportFailure) as exc:
        router.chat([{"role": "user", "content": "hi"}])
    assert exc.value.kind == FailureKind.PERMISSION
    assert router.transport.calls == []
    # Distinguible de un 403 del proveedor: quien llama puede decir «lo frenó
    # el hook» en vez de «el perfil no respondió».
    assert isinstance(exc.value, HookDenegado)


def test_hook_allow_deja_pasar(store_two_profiles):
    class PuertaAllow:
        def modo(self, nombre):
            return "allow"

    router = BrainRouter(
        store_two_profiles,
        FakeTransport({"local": ("ok", "hola")}),
        hook_gate=PuertaAllow(),
    )
    assert router.chat([{"role": "user", "content": "hi"}]).text == "hola"


def test_hook_ask_en_pre_message_es_un_freno_sin_interfaz(store_two_profiles):
    """P-043: sin nadie que confirme (la CLI, una corrida), `ask` frena de verdad.

    No es un pase: el mensaje no llega a ningún cerebro y quien llama recibe un
    fallo de transporte de clase PERMISSION, como con `deny`.
    """

    class PuertaAsk:
        def modo(self, nombre):
            assert nombre == "pre_message"
            return "ask"

    router = BrainRouter(
        store_two_profiles,
        FakeTransport({"local": ("ok", "hola")}),
        hook_gate=PuertaAsk(),
    )
    with pytest.raises(TransportFailure) as exc:
        router.chat([{"role": "user", "content": "hi"}])
    assert exc.value.kind == FailureKind.PERMISSION
    assert router.transport.calls == []
    assert isinstance(exc.value, HookPideConfirmacion)


def test_hook_ask_con_aprobacion_de_la_misma_operacion_deja_pasar(
    store_two_profiles,
):
    """La aprobación es de la operación que se aprobó, y de una sola vez."""
    from multiagentg.infrastructure.agent_server.gate_ejecucion import Confirmaciones

    class PuertaAsk:
        def modo(self, nombre):
            return "ask"

    confirmaciones = Confirmaciones()
    router = BrainRouter(
        store_two_profiles,
        FakeTransport({"local": ("ok", "hola")}),
        hook_gate=PuertaAsk(),
        confirmaciones=confirmaciones,
    )
    with pytest.raises(HookPideConfirmacion) as exc:
        router.chat([{"role": "user", "content": "hi"}])
    assert router.transport.calls == []
    confirmaciones.aprobar(confirmaciones.pedir_operacion(exc.value.operacion))
    assert router.chat([{"role": "user", "content": "hi"}]).text == "hola"
    assert router.transport.calls == ["local"]
    with pytest.raises(HookPideConfirmacion):
        router.chat([{"role": "user", "content": "hi"}])
    assert router.transport.calls == ["local"]


def test_hook_ask_con_otros_argumentos_no_gasta_la_aprobacion(store_two_profiles):
    """Cambiar los argumentos cambia la operación: la aprobación no les vale."""
    from multiagentg.infrastructure.agent_server.gate_ejecucion import Confirmaciones

    class PuertaAsk:
        def modo(self, nombre):
            return "ask"

    confirmaciones = Confirmaciones()
    router = BrainRouter(
        store_two_profiles,
        FakeTransport({"local": ("ok", "hola")}),
        hook_gate=PuertaAsk(),
        confirmaciones=confirmaciones,
    )
    with pytest.raises(HookPideConfirmacion) as exc:
        router.chat([{"role": "user", "content": "hi"}])
    confirmaciones.aprobar(confirmaciones.pedir_operacion(exc.value.operacion))
    otros = [{"role": "user", "content": "otra cosa"}]
    with pytest.raises(HookPideConfirmacion) as segundo:
        router.chat(otros)
    assert segundo.value.operacion != exc.value.operacion
    assert router.transport.calls == []


def test_fallo_queda_anotado_con_retry_after(store_two_profiles):
    from multiagentg.application.ladder.health import HealthState

    class Falla429:
        def complete(self, profile, messages, api_key, *, tools=None, options=None):
            raise TransportFailure(
                FailureKind.RATE_LIMIT, "limite", retry_after_ms=90_000
            )

    router = BrainRouter(store_two_profiles, Falla429())
    with pytest.raises(TransportFailure):
        router.chat([{"role": "user", "content": "hi"}], model="local")
    anotado = router.ladder.health["local"]
    assert anotado.state == HealthState.COOLING
    assert anotado.last_error == "limite"


def test_la_banda_en_vigor_sale_de_la_medicion_p065(store_two_profiles):
    """P-065: el ladder del router se construye con la banda que está en vigor, no
    con la que declara brains.toml. Aquí los dos perfiles declaran A y la medición
    de uno de ellos lo baja a C: es la que ordena el failover."""
    import time

    from multiagentg.application.ladder.ranking import Band
    from multiagentg.application.ladder.vigencia import fila_de_bench

    class Rankings:
        def __init__(self, filas):
            self.filas = filas

        def cargar(self):
            return list(self.filas)

        def guardar(self, ranking):
            self.filas.append(ranking)
            return True

    router = BrainRouter(
        store_two_profiles,
        FakeTransport({}),
        rankings=Rankings(
            [
                fila_de_bench(
                    "local/qwen3:8b",
                    band=Band.C,
                    score=10.0,
                    measured_at=int(time.time() * 1000),
                )
            ]
        ),
    )
    assert {r.model_ref: r.band for r in router.ladder.rankings} == {
        "local": Band.C,
        "local2": Band.A,
    }
    # Sin almacén de rankings, la banda manual es la de siempre.
    sin_rankings = BrainRouter(store_two_profiles, FakeTransport({}))
    assert {r.model_ref: r.band for r in sin_rankings.ladder.rankings} == {
        "local": Band.A,
        "local2": Band.A,
    }
    assert {r.source for r in sin_rankings.ladder.rankings} == {"manual"}


def test_una_medicion_de_otro_modelo_no_cambia_la_banda_p065(store_two_profiles):
    """Compatible es el mismo modelo: una fila de `local/otro` no aplica a `local`,
    cuyo modelo configurado es `qwen3:8b`."""
    import time

    from multiagentg.application.ladder.ranking import Band
    from multiagentg.application.ladder.vigencia import fila_de_bench

    class Rankings:
        def cargar(self):
            return [
                fila_de_bench(
                    "local/otro",
                    band=Band.S,
                    score=99.0,
                    measured_at=int(time.time() * 1000),
                )
            ]

        def guardar(self, ranking):
            return True

    router = BrainRouter(store_two_profiles, FakeTransport({}), rankings=Rankings())
    assert [r.band for r in router.ladder.rankings] == [Band.A, Band.A]
    assert {r.source for r in router.ladder.rankings} == {"manual"}


def test_default_profile_used_without_model(store_two_profiles):
    router = BrainRouter(store_two_profiles, FakeTransport({"local": ("ok", "hola")}))
    result = router.chat([{"role": "user", "content": "hi"}])
    assert result.text == "hola"
    assert result.profile_name == "local"
    assert result.responded_model == "qwen3:8b"
    assert result.hopped is False


def test_failover_stays_in_band(store_two_profiles):
    router = BrainRouter(
        store_two_profiles,
        FakeTransport(
            {"local": ("fail", FailureKind.UPSTREAM), "local2": ("ok", "segundo")}
        ),
    )
    result = router.chat([{"role": "user", "content": "hi"}], model="local")
    assert result.profile_name == "local2"
    assert result.hopped is True
    assert router.transport.calls == ["local", "local2"]


def test_failover_chains_and_exhausts(store_two_profiles):
    router = BrainRouter(
        store_two_profiles,
        FakeTransport(
            {
                "local": ("fail", FailureKind.UPSTREAM),
                "local2": ("fail", FailureKind.UPSTREAM),
            }
        ),
    )
    with pytest.raises(TransportFailure):
        router.chat([{"role": "user", "content": "hi"}], model="local")
    assert router.transport.calls == ["local", "local2", "local", "local2"]


def test_api_key_resolved_per_attempt_including_hops(monkeypatch):
    """La clave resuelta llega al transporte en el intento inicial y en el hop.

    Dos perfiles con distinta var: valores distintos prueban resolución por
    intento, no una sola vez al principio.
    """
    from multiagentg.infrastructure.brain_profiles.profiles import resolve_api_key

    monkeypatch.setenv("MAG_BRAIN_A_KEY", "secreto-a")
    monkeypatch.setenv("MAG_BRAIN_B_KEY", "secreto-b")
    profiles = {
        "a": BrainProfile(
            "a",
            "openai_compatible",
            "https://a.example/v1",
            "m-a",
            "A",
            "MAG_BRAIN_A_KEY",
        ),
        "b": BrainProfile(
            "b",
            "openai_compatible",
            "https://b.example/v1",
            "m-b",
            "A",
            "MAG_BRAIN_B_KEY",
        ),
    }
    store = BrainProfileStore(profiles=profiles, default_profile="a")
    seen = []

    class RecordingTransport:
        def complete(self, profile, messages, api_key, *, tools=None, options=None):
            seen.append((profile.name, api_key))
            if profile.name == "a":
                raise TransportFailure(FailureKind.UPSTREAM, "cae a")
            return Completion((TextChunk("ok-b"),))

    router = BrainRouter(store, RecordingTransport(), key_resolver=resolve_api_key)
    result = router.chat([{"role": "user", "content": "hi"}], model="a")
    assert result.profile_name == "b"
    assert result.hopped is True
    assert seen == [("a", "secreto-a"), ("b", "secreto-b")]
    assert router.last_profile is not None
    assert router.last_profile.name == "b"


def test_no_key_resolver_preserves_none_api_key(store_two_profiles):
    """Sin resolver, el router sigue pasando None (comportamiento actual)."""
    seen = []

    class RecordingTransport:
        def complete(self, profile, messages, api_key, *, tools=None, options=None):
            seen.append(api_key)
            return Completion((TextChunk("hola"),))

    router = BrainRouter(store_two_profiles, RecordingTransport())
    router.chat([{"role": "user", "content": "hi"}])
    assert seen == [None]


def test_fallo_de_conexion_de_litellm_salta_de_cerebro(store_two_profiles):
    """P-067: APIConnectionError cae al siguiente cerebro, no sube como 500.

    Transporte LiteLLM real; solo la llamada a litellm.completion levanta el
    error que el primer perfil daría con el servidor caído.
    """
    import litellm

    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )

    llamadas = []

    def completion(**kwargs):
        llamadas.append(kwargs["model"])
        if len(llamadas) == 1:
            raise litellm.APIConnectionError("sin conexión", "openai", "m")
        return {"choices": [{"message": {"content": "desde el segundo"}}]}

    router = BrainRouter(store_two_profiles, LiteLLMTransport(complete_fn=completion))
    resultado = router.chat([{"role": "user", "content": "hi"}], model="local")
    assert resultado.profile_name == "local2"
    assert resultado.hopped is True
    assert resultado.text == "desde el segundo"
    assert len(llamadas) == 2


def test_servidor_que_responde_503_salta_de_cerebro_por_socket_real():
    """P-067: con litellm real y dos servidores por socket, el 503 del primero
    (ServiceUnavailableError) salta al segundo en vez de escapar del router."""
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )
    from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso, ok

    with (
        ServidorFalso(responder=lambda prompt: Respuesta(estado=503)) as caido,
        ServidorFalso(responder=lambda prompt: ok("respuesta del vivo")) as vivo,
    ):
        perfiles = {
            "caido": BrainProfile("caido", "local", caido.url, "m1", "A", ""),
            "vivo": BrainProfile("vivo", "local", vivo.url, "m2", "A", ""),
        }
        tienda = BrainProfileStore(profiles=perfiles, default_profile="caido")
        resultado = BrainRouter(tienda, LiteLLMTransport()).chat(
            [{"role": "user", "content": "hi"}]
        )
        assert caido.chats()
        assert len(vivo.chats()) == 1
    assert resultado.profile_name == "vivo"
    assert resultado.hopped is True
    assert resultado.text == "respuesta del vivo"


def test_transport_pasa_las_herramientas_y_devuelve_tool_calls(store_two_profiles):
    """P-066: el puerto lleva `tools` y la respuesta nativa llega como tool_calls."""
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )

    vistos = {}

    def completion(**kwargs):
        vistos.update(kwargs)
        return {
            "choices": [{"message": {"content": "", "tool_calls": [_LLAMADA_HORA]}}]
        }

    transporte = LiteLLMTransport(complete_fn=completion)
    trozos = transporte.complete(
        store_two_profiles.profiles["local"],
        [{"role": "user", "content": "hora en Paris"}],
        None,
        tools=[_HERRAMIENTA_HORA],
    ).chunks
    assert vistos["tools"] == [_HERRAMIENTA_HORA]
    (llamada,) = trozos[0].tool_calls
    assert llamada.id == "call-1"
    assert llamada.name == "get_time"
    assert json.loads(llamada.arguments) == {"timezone": "Europe/Paris"}


def test_sin_herramientas_el_transporte_no_inventa_el_campo(store_two_profiles):
    """Sin herramientas la petición es la de siempre: el campo no aparece."""
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )

    vistos = {}

    def completion(**kwargs):
        vistos.update(kwargs)
        return {"choices": [{"message": {"content": "hola"}}]}

    trozos = (
        LiteLLMTransport(complete_fn=completion)
        .complete(
            store_two_profiles.profiles["local"],
            [{"role": "user", "content": "hi"}],
            None,
        )
        .chunks
    )
    assert "tools" not in vistos
    assert "".join(c.text for c in trozos) == "hola"


def test_router_lleva_las_herramientas_y_devuelve_las_llamadas(store_two_profiles):
    """P-066: `chat(tools=...)` llega al transporte y las llamadas al resultado."""
    vistas = []

    class Transporte:
        def complete(self, profile, messages, api_key, *, tools=None, options=None):
            vistas.append(tools)
            return Completion(
                (TextChunk("", (ToolCall("call-1", "get_time", '{"timezone": "x"}'),)),)
            )

    resultado = BrainRouter(store_two_profiles, Transporte()).chat(
        [{"role": "user", "content": "hora"}], tools=[_HERRAMIENTA_HORA]
    )
    assert vistas == [[_HERRAMIENTA_HORA]]
    (llamada,) = resultado.tool_calls
    assert (llamada.id, llamada.name) == ("call-1", "get_time")
    assert resultado.text == ""


def test_router_sin_herramientas_no_manda_ninguna(store_two_profiles):
    vistas = []

    class Transporte:
        def complete(self, profile, messages, api_key, *, tools=None, options=None):
            vistas.append(tools)
            return Completion((TextChunk("hola"),))

    resultado = BrainRouter(store_two_profiles, Transporte()).chat(
        [{"role": "user", "content": "hi"}]
    )
    assert vistas == [None]
    assert resultado.tool_calls == ()
    assert resultado.text == "hola"


def test_servidor_falso_que_contesta_tool_calls_las_entrega():
    """P-066, su verificación: un servidor por socket que contesta `tool_calls`.

    El transporte real (LiteLLM) contra el servidor falso: las herramientas
    viajan en la petición y la llamada nativa vuelve en el chunk.
    """
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )
    from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso

    with ServidorFalso(
        responder=lambda prompt: Respuesta(tool_calls=(_LLAMADA_HORA,))
    ) as servidor:
        perfil = BrainProfile("vivo", "local", servidor.url, "m", "A", "")
        trozos = (
            LiteLLMTransport()
            .complete(
                perfil,
                [{"role": "user", "content": "hora en Paris"}],
                None,
                tools=[_HERRAMIENTA_HORA],
            )
            .chunks
        )
        (chat,) = servidor.chats()
    assert chat.cuerpo["tools"] == [_HERRAMIENTA_HORA]
    (llamada,) = trozos[0].tool_calls
    assert llamada.name == "get_time"
    assert json.loads(llamada.arguments) == {"timezone": "Europe/Paris"}


# --- B-40: las declaraciones nuevas no cambian la escalera -------------------


def _tienda_b40(*, con_b40: bool) -> BrainProfileStore:
    """Dos perfiles, uno en banda A y otro en B, con y sin lo de B-40."""
    primero = BrainProfile(
        "uno", "openai_compatible", "https://x.example/v1", "m-uno", "A", ""
    )
    segundo = BrainProfile(
        "dos", "openai_compatible", "https://y.example/v1", "m-dos", "B", ""
    )
    if con_b40:
        primero = BrainProfile(
            "uno",
            "openai_compatible",
            "https://x.example/v1",
            "m-uno",
            "A",
            "",
            variants=(ModelVariant(name="high", suffix="-high"),),
            transport="websocket",
            cache_ttl_s=900.0,
        )
        segundo = BrainProfile(
            "dos",
            "openai_compatible",
            "https://y.example/v1",
            "m-dos",
            "B",
            "",
            variants=(ModelVariant(name="low", suffix="-low"),),
            transport="http",
            cache_ttl_s=120.0,
        )
    return BrainProfileStore(
        profiles={"uno": primero, "dos": segundo}, default_profile="uno"
    )


def _transporte_de_guion(guion: dict[str, object]) -> tuple:
    """(`LiteLLMTransport`, lo visto por cada camino).

    Lo falso está marcado: no hay ningún proveedor. La gracia es que las dos
    mitades del transporte real se ejecutan --el despacho por perfil y la
    resolución de la variante-- y solo la conexión se sustituye.
    """
    from multiagentg.infrastructure.brain_profiles.litellm_transport import (
        LiteLLMTransport,
    )

    vistos: list[tuple[str, str]] = []

    def por_http(**kwargs):
        vistos.append(("http", kwargs["model"]))
        if kwargs["model"].endswith("/m-uno"):
            raise TransportFailure(FailureKind.UPSTREAM, "el primero falla")
        return {"choices": [{"message": {"content": "desde el segundo"}}]}

    class PorWebsocket:
        def complete(self, profile, messages, api_key, *, tools=None, options=None):
            vistos.append(("websocket", profile.model))
            if profile.name == "uno":
                raise TransportFailure(FailureKind.UPSTREAM, "el primero falla")
            return Completion((TextChunk("desde el segundo"),))

    return (
        LiteLLMTransport(complete_fn=por_http, transporte_websocket=PorWebsocket()),
        vistos,
    )


@pytest.mark.parametrize("con_b40", [False, True])
def test_las_declaraciones_de_b40_no_mueven_la_escalera(con_b40):
    """El mismo guion con y sin B-40: mismo salto, mismas bandas, mismo texto.

    `uno` (banda A) falla con UPSTREAM y `dos` (banda B) contesta. La
    escalera tiene que saltar de A a B igual en las dos tiendas: ni la
    variante, ni el transporte websocket, ni el `cache.ttl` reordenan nada.
    """
    tienda = _tienda_b40(con_b40=con_b40)
    transporte, vistos = _transporte_de_guion({"uno": "falla", "dos": "ok"})
    router = BrainRouter(tienda, transporte)
    resultado = router.chat([{"role": "user", "content": "hi"}], model="uno")
    assert resultado.text == "desde el segundo"
    assert resultado.profile_name == "dos"
    assert resultado.hopped is True
    assert resultado.band_drop is True
    assert (resultado.from_band, resultado.to_band) == (Band.A, Band.B)
    assert [camino for camino, _ in vistos] == [
        "websocket" if con_b40 else "http",
        "http",
    ]


def test_la_variante_salta_igual_y_se_resuelve_en_el_transporte():
    """Pedir `m-uno#high` no cambia el failover: mismo salto a `dos`.

    Y se ve que la resolución es del transporte, no del router: el camino HTTP
    recibe `openai/m-uno-high` (base + sufijo declarado) mientras el router
    sigue informando del modelo que se pidió.
    """
    tienda = _tienda_b40(con_b40=True)
    transporte, vistos = _transporte_de_guion({"uno": "falla", "dos": "ok"})
    router = BrainRouter(tienda, transporte)
    resultado = router.chat([{"role": "user", "content": "hi"}], model="uno/m-uno#high")
    assert resultado.text == "desde el segundo"
    assert resultado.profile_name == "dos"
    assert resultado.hopped is True
    assert (resultado.from_band, resultado.to_band) == (Band.A, Band.B)
    # Lo que vio el transporte: el id resuelto, sin la marca.
    assert vistos == [("websocket", "m-uno-high"), ("http", "openai/m-dos")]
    # Lo que informa el router: el modelo con el que contestó `dos`, que es de
    # quien es la respuesta; el pedido con variante no cambió esa cuenta.
    assert resultado.responded_model == "m-dos"
