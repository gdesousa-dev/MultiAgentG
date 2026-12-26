"""La sonda de cerebros: el veredicto (application) y el adaptador HTTP (infrastructure).

El veredicto se prueba con resultados de sonda fabricados a mano (es una tabla
pura). El adaptador se prueba por HTTP real contra el servidor falso de
127.0.0.1: es lo que garantiza que `mag health` no devuelve datos fijos.
"""

import contextlib
import threading
import time
from dataclasses import replace

import pytest

from multiagentg.application.brain_routing.sonda import (
    EstadoCerebro,
    Nivel,
    ResultadoSonda,
    comprobar_cerebros,
    evaluar,
)
from multiagentg.application.ladder.health import HealthState, ProviderHealth
from multiagentg.domain.brain import BrainProfile
from multiagentg.infrastructure.brain_health import SondaHttp, destinos
from multiagentg.infrastructure.brain_health.sonda import MAX_BYTES
from multiagentg.infrastructure.store.salud_sqlite import SaludSqlite
from tests.multiagentg.destinos_falsos import (
    PUBLICO,
    resolver_nombres,
    resolver_por_turnos,
    servidor_que_anota,
    sin_salida,
)
from tests.multiagentg.plazos import RETENCION_S
from tests.multiagentg.servidor_falso import ServidorFalso, puerto_libre

PERFIL = BrainProfile(
    "p", "openai_compatible", "http://x.example/v1", "m-1", "B", "MAG_VAR"
)
ABIERTO = BrainProfile("a", "local", "http://x.example/v1", "m-1", "A", "")


_VIVO = ResultadoSonda(
    alcanzable=True,
    latencia_ms=12,
    http_status=200,
    modelos=("m-1", "m-2"),
    lista_valida=True,
)


def _vivo(**cambios) -> ResultadoSonda:
    return replace(_VIVO, **cambios)


def test_un_cerebro_vivo_con_su_modelo_y_su_clave_esta_ok() -> None:
    estado = evaluar(PERFIL, _vivo(), clave_definida=True, es_defecto=True)
    assert estado.nivel is Nivel.OK and estado.es_defecto
    assert "12 ms" in estado.detalle and "2 modelos en vivo" in estado.detalle
    assert estado.modelo == "m-1" and estado.pista == ""


@pytest.mark.parametrize(
    ("sonda", "clave", "nivel", "texto"),
    [
        (ResultadoSonda(False, error="conexión rechazada"), True, Nivel.FALLO, "conexión rechazada"),
        (_vivo(http_status=401, modelos=()), True, Nivel.FALLO, "credencial rechazada"),
        (_vivo(http_status=403, modelos=()), False, Nivel.FALLO, "MAG_VAR no está definida"),
        (_vivo(http_status=302, modelos=()), True, Nivel.FALLO, "redirige"),
        (_vivo(http_status=404, modelos=()), True, Nivel.FALLO, "HTTP 404"),
        (_vivo(http_status=500, modelos=()), True, Nivel.FALLO, "HTTP 500"),
        (_vivo(lista_valida=False, modelos=()), True, Nivel.AVISO, "no es una lista de modelos"),
        (_vivo(modelos=()), True, Nivel.AVISO, "0 modelos en vivo"),
        (_vivo(modelos=("otro",)), True, Nivel.AVISO, "'m-1' no aparece en vivo"),
        (_vivo(), False, Nivel.AVISO, "MAG_VAR no está definida"),
    ],
)  # fmt: skip
def test_tabla_de_veredictos(sonda, clave, nivel, texto) -> None:
    estado = evaluar(PERFIL, sonda, clave_definida=clave)
    assert estado.nivel is nivel
    assert texto in estado.detalle
    assert estado.pista


def test_un_perfil_sin_clave_declarada_con_401_lo_dice() -> None:
    estado = evaluar(ABIERTO, _vivo(http_status=401), clave_definida=False)
    assert estado.nivel is Nivel.FALLO and "api_key_env" in estado.pista


def test_un_destino_bloqueado_es_un_fallo_con_su_motivo() -> None:
    bloqueado = ResultadoSonda(
        alcanzable=False,
        error="destino no permitido: 169.254.169.254 es una dirección de enlace local",
        destino_bloqueado=True,
    )
    estado = evaluar(PERFIL, bloqueado, clave_definida=True)
    assert estado.nivel is Nivel.FALLO
    assert estado.detalle.startswith("destino no permitido: 169.254.169.254")
    assert "inalcanzable" not in estado.detalle and "en marcha" not in estado.pista
    assert "base_url" in estado.pista


@pytest.mark.parametrize(
    ("sonda", "nivel", "texto"),
    [
        (_vivo(clave_retenida=True), Nivel.AVISO, "la clave no se envió"),
        (
            _vivo(modelos=("otro",), clave_retenida=True),
            Nivel.AVISO,
            "'m-1' no aparece en vivo",
        ),
        (
            _vivo(http_status=401, modelos=(), clave_retenida=True),
            Nivel.FALLO,
            "pide clave y no se envió",
        ),
        (
            _vivo(http_status=500, modelos=(), clave_retenida=True),
            Nivel.FALLO,
            "la clave no se envió",
        ),
    ],
)
def test_si_la_sonda_retuvo_la_clave_el_veredicto_lo_dice(sonda, nivel, texto) -> None:
    """Sin la clave lo que contestó el servidor es lo que contesta a un anónimo:
    nunca sale «ok» ni «credencial rechazada», y la pista manda a https."""
    estado = evaluar(PERFIL, sonda, clave_definida=True)
    assert estado.nivel is nivel
    assert texto in estado.detalle
    assert "rechazada" not in estado.detalle
    assert "https" in estado.pista


class SondaDeMentira:
    """Sonda de prueba: contesta por URL y anota con qué se la llamó."""

    def __init__(self, por_url) -> None:
        self.por_url = por_url
        self.llamadas: list[tuple[str, str | None, float]] = []

    def probar(self, base_url, api_key, timeout_s) -> ResultadoSonda:
        self.llamadas.append((base_url, api_key, timeout_s))
        return self.por_url[base_url]


def test_comprobar_cerebros_sondea_cada_perfil_con_su_clave_y_su_tiempo() -> None:
    perfiles = {
        "uno": BrainProfile("uno", "local", "http://uno/v1", "m-1", "A", ""),
        "dos": BrainProfile("dos", "local", "http://dos/v1", "m-1", "B", "K"),
        "tres": BrainProfile("tres", "local", "", "m-1", "C", ""),
    }
    sonda = SondaDeMentira(
        {"http://uno/v1": _vivo(), "http://dos/v1": ResultadoSonda(False, error="x")}
    )
    estados = comprobar_cerebros(
        perfiles, "dos", sonda, lambda p: "clave" if p.name == "dos" else None, 2.5
    )
    assert [(e.perfil, e.nivel) for e in estados] == [
        ("uno", Nivel.OK),
        ("dos", Nivel.FALLO),
        ("tres", Nivel.AVISO),
    ]
    assert [e.es_defecto for e in estados] == [False, True, False]
    assert sonda.llamadas == [
        ("http://uno/v1", None, 2.5),
        ("http://dos/v1", "clave", 2.5),
    ]
    assert (
        isinstance(estados[2], EstadoCerebro) and "sin base_url" in estados[2].detalle
    )


def test_la_sonda_http_lee_modelos_y_mide_la_latencia_de_verdad() -> None:
    with ServidorFalso(modelos=("b", "a", "b"), retraso_modelos_s=0.15) as srv:
        resultado = SondaHttp().probar(srv.url, None, 5.0)
    assert resultado.alcanzable and resultado.http_status == 200
    assert resultado.modelos == ("a", "b") and resultado.lista_valida
    assert resultado.latencia_ms is not None and resultado.latencia_ms >= 140
    assert resultado.error == ""


def test_la_sonda_http_no_tiene_datos_fijos() -> None:
    with (
        ServidorFalso(modelos=("uno",)) as a,
        ServidorFalso(modelos=("dos", "tres")) as b,
    ):
        assert SondaHttp().probar(a.url, None, 5.0).modelos == ("uno",)
        assert SondaHttp().probar(b.url, None, 5.0).modelos == ("dos", "tres")


def test_la_sonda_http_distingue_caido_de_sin_modelos() -> None:
    with ServidorFalso(modelos=()) as srv:
        vacio = SondaHttp().probar(srv.url, None, 5.0)
    caido = SondaHttp().probar(f"http://127.0.0.1:{puerto_libre()}/v1", None, 5.0)
    assert vacio.alcanzable and vacio.lista_valida and vacio.modelos == ()
    assert not caido.alcanzable and caido.error == "conexión rechazada"
    assert caido.latencia_ms is None and caido.http_status is None


def test_la_sonda_http_conserva_el_codigo_http_de_un_error() -> None:
    with ServidorFalso(estado_modelos=500) as srv:
        resultado = SondaHttp().probar(srv.url, None, 5.0)
    assert resultado.alcanzable and resultado.http_status == 500
    assert resultado.latencia_ms is not None and not resultado.lista_valida


def test_la_sonda_http_agota_el_tiempo_sin_esperar_al_servidor() -> None:
    with ServidorFalso(retraso_modelos_s=RETENCION_S) as srv:
        inicio = time.monotonic()
        resultado = SondaHttp().probar(srv.url, None, 0.3)
        assert time.monotonic() - inicio < RETENCION_S
    assert not resultado.alcanzable and resultado.error == "tiempo agotado"


def test_la_sonda_http_no_lee_respuestas_enormes() -> None:
    with ServidorFalso(cuerpo_modelos=b"x" * (MAX_BYTES + 10)) as srv:
        resultado = SondaHttp().probar(srv.url, None, 5.0)
    assert resultado.alcanzable and not resultado.lista_valida
    assert f"pasa de {MAX_BYTES // (1024 * 1024)} MiB" in resultado.error


@pytest.mark.parametrize("url", ["file:///etc/hostname", "ftp://x/y", "x.example/v1"])
def test_la_sonda_http_solo_abre_http_y_https(url) -> None:
    resultado = SondaHttp().probar(url, None, 1.0)
    assert not resultado.alcanzable and "esquema" in resultado.error


def test_la_sonda_http_manda_la_clave_como_bearer() -> None:
    with ServidorFalso(clave="k-1") as srv:
        bien = SondaHttp().probar(srv.url, "k-1", 5.0)
        mal = SondaHttp().probar(srv.url, "k-2", 5.0)
        sin = SondaHttp().probar(srv.url, None, 5.0)
    assert bien.http_status == 200 and mal.http_status == 401 and sin.http_status == 401
    assert [p.autorizacion for p in srv.peticiones] == ["Bearer k-1", "Bearer k-2", ""]


# --- Las protecciones de destino son de la sonda, no de quien la llama (P-083) ---


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/v1",
        "https://169.254.169.254/v1",
        "http://[fe80::1]:11434/v1",
        "http://[::ffff:169.254.169.254]/v1",
    ],
)
def test_la_sonda_no_sale_a_enlace_local(url, monkeypatch) -> None:
    conexiones = sin_salida(monkeypatch)
    resultado = SondaHttp().probar(url, "clave-secreta", 2.0)
    assert conexiones == []
    assert not resultado.alcanzable and resultado.destino_bloqueado
    assert "destino no permitido" in resultado.error
    assert "enlace local" in resultado.error
    assert "clave-secreta" not in resultado.error


def test_la_sonda_no_sale_a_un_nombre_que_resuelve_a_enlace_local(monkeypatch) -> None:
    conexiones = sin_salida(monkeypatch)
    resolver_nombres(monkeypatch, {"doble.test": [PUBLICO, "169.254.169.254"]})
    resultado = SondaHttp().probar("http://doble.test/v1", None, 2.0)
    assert conexiones == [] and resultado.destino_bloqueado


@pytest.mark.parametrize(
    ("esquema", "puerto", "respuestas"),
    [
        ("http", 80, ([PUBLICO], ["169.254.169.254"])),
        ("https", 443, ([PUBLICO], ["169.254.169.254"])),
        ("http", 80, ([PUBLICO], ["64:ff9b::a9fe:a9fe"])),
        # A name of the own network that turns public: the key would go in clear.
        ("http", 80, (["192.168.1.50"], [PUBLICO])),
    ],
    ids=["metadata-http", "metadata-https", "metadata-nat64", "lan-to-public"],
)
def test_the_probe_connects_to_the_address_it_judged(
    esquema, puerto, respuestas, monkeypatch
) -> None:
    """A name that answers differently the second time (DNS rebinding) reaches
    nothing: the connection goes to what was judged."""
    monkeypatch.setenv("NO_PROXY", "*")
    conexiones = sin_salida(monkeypatch)
    resolver_por_turnos(monkeypatch, *respuestas)
    SondaHttp().probar(f"{esquema}://cambiante.test/v1", "secreta", 2.0)
    assert conexiones == [(respuestas[0][0], puerto)]


def test_a_name_that_did_not_resolve_is_not_looked_up_again(monkeypatch) -> None:
    """Nothing was judged, so there is nowhere to go."""
    monkeypatch.setenv("NO_PROXY", "*")
    conexiones = sin_salida(monkeypatch)
    resolver_por_turnos(monkeypatch, None, ["169.254.169.254"])
    resultado = SondaHttp().probar("http://cambiante.test/v1", "secreta", 2.0)
    assert conexiones == []
    assert not resultado.alcanzable
    assert resultado.error == "el nombre no resuelve"


def test_la_sonda_retiene_la_clave_por_http_a_un_host_publico(monkeypatch) -> None:
    resolver_nombres(monkeypatch, {"publico.test": [PUBLICO]})
    with servidor_que_anota(monkeypatch) as (recibidas, _):
        resultado = SondaHttp().probar("http://publico.test/v1", "secreta", 5.0)
    assert recibidas == [None]
    assert resultado.alcanzable and resultado.modelos == ("m-x",)
    assert resultado.clave_retenida and not resultado.destino_bloqueado


def test_la_sonda_retiene_la_clave_tambien_si_el_servidor_contesta_con_error(
    monkeypatch,
) -> None:
    with servidor_que_anota(monkeypatch, exigir_clave=True) as (recibidas, _):
        resultado = SondaHttp().probar(f"http://{PUBLICO}/v1", "secreta", 5.0)
    assert recibidas == [None]
    assert resultado.http_status == 401 and resultado.clave_retenida


@pytest.mark.parametrize("clave", [None, ""])
def test_sin_clave_no_hay_nada_que_retener(clave, monkeypatch) -> None:
    with servidor_que_anota(monkeypatch) as (recibidas, _):
        resultado = SondaHttp().probar(f"http://{PUBLICO}/v1", clave, 5.0)
    assert recibidas == [None] and not resultado.clave_retenida


def test_la_sonda_envia_la_clave_al_loopback_y_a_la_red_propia(monkeypatch) -> None:
    with ServidorFalso(clave="k-1") as srv:
        resultado = SondaHttp().probar(srv.url, "k-1", 5.0)
    assert resultado.http_status == 200 and not resultado.clave_retenida
    assert [p.autorizacion for p in srv.peticiones] == ["Bearer k-1"]
    with servidor_que_anota(monkeypatch) as (recibidas, _):
        lan = SondaHttp().probar("http://192.168.1.50:11434/v1", "k-2", 5.0)
    assert recibidas == ["Bearer k-2"] and not lan.clave_retenida


def test_el_plazo_de_la_sonda_cubre_la_resolucion_del_nombre(monkeypatch) -> None:
    """Un DNS que no contesta no alarga la sonda más allá de su plazo."""
    liberar = threading.Event()

    def dns_que_no_contesta(host, puerto):
        liberar.wait(RETENCION_S)
        return [PUBLICO]

    monkeypatch.setattr(destinos, "_resolver", dns_que_no_contesta)
    conexiones = sin_salida(monkeypatch)
    try:
        inicio = time.monotonic()
        resultado = SondaHttp().probar("http://lento.test/v1", None, 0.5)
        espera = time.monotonic() - inicio
    finally:
        liberar.set()
    assert espera < RETENCION_S
    assert not resultado.alcanzable and resultado.error == "tiempo agotado"
    assert conexiones == []


def test_salud_sqlite_purga_solo_lo_vencido(tmp_path) -> None:
    salud = SaludSqlite(tmp_path / "mag.db")
    salud.guardar(ProviderHealth("a", "m", HealthState.COOLING, reset_at=100))
    salud.guardar(ProviderHealth("b", "m", HealthState.EXHAUSTED, reset_at=100))
    salud.guardar(ProviderHealth("c", "m", HealthState.COOLING, reset_at=10_000))
    salud.guardar(ProviderHealth("d", "m", HealthState.AUTH_DEAD))
    assert len(salud.todas()) == 4
    assert salud.purgar_expirados(ahora_ms=5_000).persistidas == 2
    estados = {h.provider_id: h.state for h in salud.todas()}
    assert estados == {
        "a": HealthState.OK,
        "b": HealthState.OK,
        "c": HealthState.COOLING,
        "d": HealthState.AUTH_DEAD,
    }
    assert salud.purgar_expirados(ahora_ms=5_000).persistidas == 0


def _hilos_de_sonda() -> set[threading.Thread]:
    return {h for h in threading.enumerate() if h.name == "sonda-cerebro"}


@pytest.mark.parametrize("esquema", ["https", "http"])
def test_varias_direcciones_mudas_no_alargan_la_sonda(esquema, monkeypatch) -> None:
    """P-088: cada dirección de un nombre recibía el timeout entero al conectar, así
    que con N direcciones que no contestan el hilo seguía vivo N plazos. Aquí la
    cola del servidor está llena y no acepta: cada `connect` se queda esperando.

    Se distingue «un plazo» de «un plazo por dirección» con seis direcciones y un
    plazo de 2 s: el fallo daría 12 s y la cota queda en 6, así que aguanta cuatro
    segundos de retraso del equipo sin dar por buena la sonda rota (P-102)."""
    import socket

    plazo_s, direcciones = 2.0, 6
    lleno = socket.socket()
    lleno.bind(("127.0.0.1", 0))
    lleno.listen(0)
    puerto = lleno.getsockname()[1]
    colgados = []
    for _ in range(4):
        cliente = socket.socket()
        cliente.setblocking(False)
        with contextlib.suppress(BlockingIOError):
            cliente.connect(("127.0.0.1", puerto))
        colgados.append(cliente)
    direccion = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", puerto))
    real = socket.getaddrinfo

    def dns(host, *args, **kwargs):
        # Solo el nombre tiene varias direcciones; la IP se resuelve de verdad.
        if host == "mudo.test":
            return [direccion] * direcciones
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", dns)
    for variable in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(variable, "*")
    antes = _hilos_de_sonda()
    try:
        inicio = time.monotonic()
        resultado = SondaHttp().probar(
            f"{esquema}://mudo.test:{puerto}/v1", None, plazo_s
        )
        assert time.monotonic() - inicio < plazo_s * direcciones / 2
        assert not resultado.alcanzable and resultado.error == "tiempo agotado"
        nuevos = _hilos_de_sonda() - antes
        for hilo in nuevos:
            hilo.join(plazo_s)
        assert [h for h in nuevos if h.is_alive()] == []
    finally:
        lleno.close()
        for cliente in colgados:
            cliente.close()
