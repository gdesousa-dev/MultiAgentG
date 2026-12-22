"""Warming: transient keep-alive requests before cache expiry (B-16).

The acceptance criterion, literally: "transient keep-alive requests before
cache expiry, off by default, cost recorded". What is fake is marked as such: a
transport that records every request it receives, a clock that moves when the
test says so --no real minutes are waited-- and a single profile pointed at an
address that never answers, so a stray request could not reach a real provider
anyway. The accounting is the real one (`UsoV1`), because the criterion is that
the cost of the warming lands in it, and the profile store is the real
`BrainProfileStore` too.
"""

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI

from multiagentg.application.brain_routing.transport import (
    Completion,
    TextChunk,
    TransportFailure,
    Usage,
)
from multiagentg.domain.brain import BrainProfile, Price
from multiagentg.domain.failures import FailureKind
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from multiagentg.infrastructure.automatizaciones.config import (
    ConfiguracionInvalida,
    WarmingConfig,
)
from multiagentg.infrastructure.automatizaciones.warming import Warmer, del_estado
from multiagentg.infrastructure.brain_profiles.profiles import BrainProfileStore
from tests.multiagentg.plazos import PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

#: The service starting with the vendored server on the path, as the suite does
#: it: one process that arms the real loops and says which ones came up. The
#: warmer injected into it is fake (marked), and the scenarios differ only in
#: how the service is given one.
PROBE = """
import asyncio, json, sys
from pathlib import Path

from fastapi import FastAPI

from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from multiagentg.infrastructure.automatizaciones.config import ConfigAutomatizaciones
from multiagentg.infrastructure.automatizaciones.servicio import ServicioAutomatizaciones


class WarmerDeJuguete:
    # Falso (marcado): solo anota que su bucle entró y espera la parada.
    def __init__(self):
        self.entrado = asyncio.Event()

    async def vigilar(self, parada):
        self.entrado.set()
        await parada.wait()


async def main(carpeta, escenario):
    app = FastAPI()
    app.state.uso_v1 = UsoV1()
    app.state.resolver_clave_de_perfil = lambda perfil: None
    config = ConfigAutomatizaciones(
        carpeta=Path(carpeta), puerto=58999, token="t" * 32
    )
    warmer = WarmerDeJuguete() if escenario == "dado" else None
    servicio = ServicioAutomatizaciones(
        config, autenticar=lambda request: None, calentador=warmer
    )
    resultado = {}
    tareas, parada = [], None
    try:
        tareas, parada = await servicio._arrancar(app)
        resultado["bucles"] = sorted(t.get_name() for t in tareas)
        if warmer is not None:
            await warmer.entrado.wait()
            resultado["calentador_entro"] = True
    finally:
        if parada is not None:
            try:
                await servicio._parar(app, tareas, parada=parada)
            except Exception as e:
                resultado["fallo_al_parar"] = f"{type(e).__name__}: {e}"
    print("RESULTADO " + json.dumps(resultado))


asyncio.run(main(sys.argv[1], sys.argv[2]))
"""

#: What a provider that counts answers with: 1000 input tokens, 2 output.
USO = Usage(prompt_tokens=1000, completion_tokens=2, total_tokens=1002)
#: A declared price: 1000 input at 0.5 per million = 0.0005, 2 output at 1.0.
PRECIO = Price(input_per_million=0.5, output_per_million=1.0)
#: The money of one such call, counted exactly as `uso_v1.dinero_de` does.
DINERO = 0.000502


class FakeClock:
    """A clock that only moves when the test moves it (marked fake)."""

    def __init__(self, ahora: float = 1000.0) -> None:
        self.ahora = ahora

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, segundos: float) -> None:
        self.ahora += segundos


class FakeTransport:
    """A transport that records the requests it receives and answers (marked fake).

    It speaks the `LLMTransport` port, so what arrives here is what the real
    transport would receive: same profile, same messages, same key position.
    """

    def __init__(self, falla: bool = False) -> None:
        self.llamadas: list[dict[str, object]] = []
        self._falla = falla

    def complete(self, profile, messages, api_key, *, tools=None, options=None):
        self.llamadas.append(
            {
                "modelo": profile.model,
                "mensajes": messages,
                "clave": api_key,
                "max_tokens": profile.max_tokens,
            }
        )
        if self._falla:
            raise TransportFailure(FailureKind.OVERLOADED, "503 del falso")
        return Completion((TextChunk("pong"),), USO)


def _perfil(precio: Price | None = PRECIO, api_key_env: str = "") -> BrainProfile:
    """The warmed profile: one model, pointed at an address that never answers."""
    return BrainProfile(
        "local",
        "local",
        "http://127.0.0.1:9/v1",
        "m-local",
        "A",
        api_key_env,
        price=precio,
    )


def _warmer(
    reloj: FakeClock,
    transporte: FakeTransport,
    uso: UsoV1,
    config: WarmingConfig | None = None,
    perfiles: dict[str, BrainProfile] | None = None,
    clave=None,
) -> Warmer:
    return Warmer(
        config=config or WarmingConfig(enabled=True),
        transport=transporte,
        usage=uso,
        load_profiles=lambda: BrainProfileStore(
            profiles=perfiles or {"local": _perfil()}, default_profile="local"
        ),
        resolve_key=clave or (lambda perfil: None),
        clock=reloj,
    )


def test_apagado_por_defecto_no_sale_ninguna_peticion():
    """With the switch off, not even an armed-and-due profile is warmed."""
    reloj, transporte, uso = FakeClock(), FakeTransport(), UsoV1()
    warmer = _warmer(reloj, transporte, uso, config=WarmingConfig())
    uso.contar("local", "m-local", USO, PRECIO)  # a real call arms the profile
    reloj.avanzar(10_000)  # far past window, lead and duration alike
    asyncio.run(warmer.pasar())
    assert transporte.llamadas == []
    assert uso.resumen()["local"]["llamadas"] == 1
    assert WarmingConfig().enabled is False


def test_la_peticion_sale_antes_de_la_caducidad():
    """The keep-alive goes out `lead_s` before the window expires.

    The calls are learned from the real accounting counters, and each contact
    (real call or warming) moves the window: the requests arrive at the second
    they are due, not at every pass.
    """
    reloj, transporte, uso = FakeClock(), FakeTransport(), UsoV1()
    warmer = _warmer(reloj, transporte, uso)  # window 300 s, lead 30 s
    uso.contar("local", "m-local", USO, PRECIO)  # the real call, at t = 1000
    asyncio.run(warmer.pasar())  # it arms the profile; it does not warm it yet
    reloj.avanzar(269)  # t = 1269: one second before it is due
    asyncio.run(warmer.pasar())
    assert transporte.llamadas == []
    reloj.avanzar(1)  # t = 1270: 300 - 30 since the real call
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 1
    (peticion,) = transporte.llamadas
    assert peticion["mensajes"] == [{"role": "user", "content": "ping"}]
    # A warming is the call of always, with its output capped at one token.
    assert peticion["max_tokens"] == 1
    assert peticion["modelo"] == "m-local"
    reloj.avanzar(269)  # t = 1539: the window moved with the warming
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 1
    reloj.avanzar(1)  # t = 1540
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 2


def test_una_llamada_real_vuelve_a_anclar_la_ventana():
    """A new real call restarts the window: the cache is fresh from it."""
    reloj, transporte, uso = FakeClock(), FakeTransport(), UsoV1()
    warmer = _warmer(reloj, transporte, uso)
    uso.contar("local", "m-local", USO, PRECIO)  # t = 1000
    asyncio.run(warmer.pasar())
    reloj.avanzar(100)
    uso.contar("local", "m-local", USO, PRECIO)  # a new real call, t = 1100
    asyncio.run(warmer.pasar())
    reloj.avanzar(269)  # t = 1369: the old window would have expired already
    asyncio.run(warmer.pasar())
    assert transporte.llamadas == []
    reloj.avanzar(1)  # t = 1370: 300 - 30 since the new call
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 1


def test_el_coste_del_calentamiento_queda_en_la_contabilidad():
    """The warming is counted in `UsoV1` like any other call.

    One call of the profile --counted by hand, as `/v1` would-- plus the warming
    the loop sends: both land in the same accounting, with what the fake
    provider counted and the money of the declared price.
    """
    reloj, transporte, uso = FakeClock(), FakeTransport(), UsoV1()
    warmer = _warmer(reloj, transporte, uso)
    uso.contar("local", "m-local", USO, PRECIO)
    asyncio.run(warmer.pasar())
    reloj.avanzar(270)
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 1
    perfil = uso.resumen()["local"]
    assert perfil["llamadas"] == 2
    assert perfil["tokens"] == {
        "prompt_tokens": 2000,
        "completion_tokens": 4,
        "total_tokens": 2004,
    }
    assert perfil["dinero"] == pytest.approx(2 * DINERO)
    assert perfil["llamadas_con_precio"] == 2
    (real, calentamiento) = uso.llamadas()
    assert real["modelo"] == "m-local" and calentamiento["modelo"] == "m-local"
    assert calentamiento["dinero"] == pytest.approx(DINERO)
    assert uso.totales()["llamadas"] == 2


def test_un_perfil_que_nadie_usa_no_se_calienta():
    """Without a real call first, no keep-alive request goes out."""
    reloj, transporte, uso = FakeClock(), FakeTransport(), UsoV1()
    warmer = _warmer(reloj, transporte, uso)
    for _ in range(5):
        reloj.avanzar(900)  # more than window, lead and duration, five times
        asyncio.run(warmer.pasar())
    assert transporte.llamadas == []
    assert uso.resumen() == {}


def test_pasada_la_duracion_el_perfil_deja_de_calentarse():
    """Warming stops when the duration since the last real call runs out."""
    reloj, transporte, uso = FakeClock(), FakeTransport(), UsoV1()
    warmer = _warmer(reloj, transporte, uso)
    uso.contar("local", "m-local", USO, PRECIO)  # t = 1000: duration to 4600
    asyncio.run(warmer.pasar())
    reloj.avanzar(270)
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 1
    reloj.avanzar(3330)  # t = 4600: the duration is over
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 1
    reloj.avanzar(900)  # and it does not come back without a new real call
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 1


def test_un_fallo_no_se_cuenta_y_no_ensarta_el_bucle():
    """A failed warming is not counted, and the retry waits a whole window."""
    reloj, transporte, uso = FakeClock(), FakeTransport(falla=True), UsoV1()
    warmer = _warmer(reloj, transporte, uso)
    uso.contar("local", "m-local", USO, PRECIO)
    asyncio.run(warmer.pasar())
    reloj.avanzar(270)
    asyncio.run(warmer.pasar())  # due, and the fake provider fails
    assert len(transporte.llamadas) == 1
    assert uso.resumen()["local"]["llamadas"] == 1  # nothing was counted
    reloj.avanzar(100)  # still inside the backoff
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 1
    reloj.avanzar(200)  # t = 1570: a whole window after the failure
    asyncio.run(warmer.pasar())
    assert len(transporte.llamadas) == 2
    assert uso.resumen()["local"]["llamadas"] == 1


def test_sin_clave_no_hay_peticion_que_mandar():
    """A profile whose key does not resolve is skipped: none is invented."""
    reloj, transporte, uso = FakeClock(), FakeTransport(), UsoV1()
    warmer = _warmer(
        reloj,
        transporte,
        uso,
        perfiles={"nublado": _perfil(api_key_env="MAG_FAKE_KEY")},
    )
    uso.contar("nublado", "m-local", USO, PRECIO)
    asyncio.run(warmer.pasar())
    reloj.avanzar(900)
    asyncio.run(warmer.pasar())
    assert transporte.llamadas == []


def test_el_bucle_para_con_la_parada():
    """The loop returns with the stop set, and with the pass off it does nothing."""
    reloj, transporte, uso = FakeClock(), FakeTransport(), UsoV1()
    warmer = _warmer(reloj, transporte, uso, config=WarmingConfig())
    uso.contar("local", "m-local", USO, PRECIO)
    parada = asyncio.Event()
    parada.set()
    asyncio.run(warmer.vigilar(parada))
    assert transporte.llamadas == []


@pytest.mark.parametrize(
    ("valor", "encendido"),
    [
        ("1", True),
        ("true", True),
        ("on", True),
        ("si", True),
        ("0", False),
        ("false", False),
        ("", False),
        ("   ", False),
    ],
)
def test_el_interruptor_solo_se_enciende_con_un_si_explicito(valor, encendido):
    assert (
        WarmingConfig.desde_entorno(
            {"MAG_AUTOMATIZACIONES_CALENTAMIENTO": valor}
        ).enabled
        is encendido
    )


def test_un_valor_que_no_se_entiende_es_un_error_no_una_adivinanza():
    with pytest.raises(ConfiguracionInvalida):
        WarmingConfig.desde_entorno({"MAG_AUTOMATIZACIONES_CALENTAMIENTO": "quizas"})


def test_los_topes_estan_acotados():
    with pytest.raises(ConfiguracionInvalida):
        WarmingConfig(enabled=True, interval_s=29)  # window out of range
    with pytest.raises(ConfiguracionInvalida):
        WarmingConfig(enabled=True, lead_s=1, interval_s=1)  # lead = window
    with pytest.raises(ConfiguracionInvalida):
        WarmingConfig(enabled=True, duration_s=299)  # shorter than the window
    with pytest.raises(ConfiguracionInvalida):
        WarmingConfig(enabled=True, prompt="   ")


def test_la_configuracion_se_lee_del_entorno():
    assert WarmingConfig.desde_entorno({}) == WarmingConfig()
    entorno = {
        "MAG_AUTOMATIZACIONES_CALENTAMIENTO": "on",
        "MAG_AUTOMATIZACIONES_CALENTAMIENTO_INTERVALO_S": "600",
        "MAG_AUTOMATIZACIONES_CALENTAMIENTO_ANTICIPACION_S": "60",
        "MAG_AUTOMATIZACIONES_CALENTAMIENTO_DURACION_S": "7200",
        "MAG_AUTOMATIZACIONES_CALENTAMIENTO_PROMPT": "  mantén caliente  ",
    }
    assert WarmingConfig.desde_entorno(entorno) == WarmingConfig(
        enabled=True,
        interval_s=600.0,
        lead_s=60.0,
        duration_s=7200.0,
        prompt="mantén caliente",
    )


def test_del_estado_con_el_interruptor_apagado_no_hay_calentador(monkeypatch):
    monkeypatch.delenv("MAG_AUTOMATIZACIONES_CALENTAMIENTO", raising=False)
    assert del_estado(FastAPI()) is None


def test_del_estado_sin_contabilidad_no_hay_calentador(monkeypatch):
    """With the switch on but no `/v1` accounting: no warming (invisible money)."""
    monkeypatch.setenv("MAG_AUTOMATIZACIONES_CALENTAMIENTO", "1")
    assert del_estado(FastAPI()) is None


def _estado_con_un_perfil(tmp_path, monkeypatch, api_key_env: str) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
    (tmp_path / "brains.toml").write_text(
        'default_profile = "local"\n\n[[profiles]]\nname = "local"\n'
        f'kind = "local"\nbase_url = "http://127.0.0.1:9/v1"\n'
        f'model = "m-local"\nband = "A"\napi_key_env = "{api_key_env}"\n',
        encoding="utf-8",
    )


def test_del_estado_arma_el_calentador_con_contabilidad(monkeypatch, tmp_path):
    _estado_con_un_perfil(tmp_path, monkeypatch, "")
    monkeypatch.setenv("MAG_AUTOMATIZACIONES_CALENTAMIENTO", "1")
    app = FastAPI()
    app.state.uso_v1 = UsoV1()
    app.state.resolver_clave_de_perfil = lambda perfil: None
    warmer = del_estado(app)
    assert warmer is not None
    assert warmer.config.enabled is True
    # One pass against the real loader and the real accounting: nothing is
    # armed (no real call was counted), so no request is even attempted.
    asyncio.run(warmer.pasar())


def test_la_app_publica_la_contabilidad_y_el_resolvedor_de_claves(
    monkeypatch, tmp_path
):
    """`/v1` publishes both, so warming does not open a second path.

    The key resolver of the application state is the one `/v1` uses: environment
    first, vault behind, in one path. This test reads it from a real application.
    """
    from multiagentg.infrastructure.agent_server.agent_server import create_app
    from multiagentg.infrastructure.brain_profiles.profiles import (
        load_brain_profiles,
    )

    _estado_con_un_perfil(tmp_path, monkeypatch, "MAG_FAKE_KEY")
    monkeypatch.setenv("MAG_FAKE_KEY", "clave-falsa")
    app = create_app(auth_token="t")
    perfil = load_brain_profiles().profiles["local"]
    assert app.state.resolver_clave_de_perfil(perfil) == "clave-falsa"
    assert isinstance(app.state.uso_v1, UsoV1)


def _arrancar_servicio(tmp_path: Path, escenario: str) -> dict:
    """The real service starting with the vendored server, in its own process."""
    import json

    entorno = dict(os.environ)
    previo = entorno.get("PYTHONPATH")
    entorno["PYTHONPATH"] = os.pathsep.join(
        [str(RAIZ / "src"), str(RAIZ / "vendor")] + ([previo] if previo else [])
    )
    entorno["PYTHONUTF8"] = "1"
    entorno["NO_PROXY"] = "127.0.0.1,localhost,::1"
    # The switch says nothing: the scenario has to run with the default.
    entorno.pop("MAG_AUTOMATIZACIONES_CALENTAMIENTO", None)
    resultado = subprocess.run(
        [sys.executable, "-c", PROBE, str(tmp_path), escenario],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lineas = [
        linea
        for linea in resultado.stdout.splitlines()
        if linea.startswith("RESULTADO ")
    ]
    assert lineas, resultado.stdout[-3000:] + resultado.stderr[-3000:]
    return json.loads(lineas[-1].removeprefix("RESULTADO "))


def test_el_bucle_de_calentamiento_arranca_junto_al_planificador(tmp_path):
    """The warming loop runs beside the scheduler, and stops with the server."""
    observado = _arrancar_servicio(tmp_path, "dado")
    assert "automatizaciones-calentamiento" in observado["bucles"]
    assert observado["calentador_entro"] is True
    assert "automatizaciones-planificador" in observado["bucles"]
    assert "fallo_al_parar" not in observado


def test_sin_el_interruptor_no_se_levanta_el_bucle(tmp_path):
    """With the default configuration, the service mounts no warming loop."""
    observado = _arrancar_servicio(tmp_path, "apagado")
    assert "automatizaciones-calentamiento" not in observado["bucles"]
    assert "automatizaciones-planificador" in observado["bucles"]
    assert "fallo_al_parar" not in observado
