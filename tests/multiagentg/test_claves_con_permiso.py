"""The permissioned keys: scope, budget, expiry, revocation, silence (B-35).

What the parity row asks for, and what is checked here, key by key, with
FALSE keys that say they are false:

- a read-only key accepts what reads and refuses what writes;
- a restricted key does what its restriction says, and nothing outside it;
- the money of a key is bounded by the ONE accounting (`UsoV1`), not by a
  counter of this feature;
- a key with a date dies at that date;
- a revoked key is refused on the NEXT REQUEST, without restarting anything;
- no key value appears in argv, in a log line or in the state file.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from multiagentg.domain.budget import Budget, Scope
from multiagentg.domain.clave_api import (
    METODOS_DE_LECTURA,
    PREFIJO,
    RESTRINGIDO,
    SOLO_LECTURA,
    ClaveApi,
    ClaveApiError,
    acunar,
    es_de_esta_casa,
    huella_de,
)
from multiagentg.infrastructure.cerebros import claves_api

#: A false key that says it is false: the mark is public, the value is not a
#: secret of any machine.
FALSA = PREFIJO + "clave-falsa-de-prueba"
OTRA_FALSA = PREFIJO + "otra-clave-falsa-de-prueba"


# --- The model -----------------------------------------------------------------


def test_toda_clave_lleva_la_marca_y_la_marca_no_es_el_valor():
    assert FALSA.startswith(PREFIJO)
    assert es_de_esta_casa(FALSA)
    assert not es_de_esta_casa("token-de-sesion")
    assert not es_de_esta_casa(None)
    valor = acunar()
    assert valor.startswith(PREFIJO)
    assert valor != acunar()


def test_la_huella_no_es_el_valor_y_no_se_puede_volver():
    huella = huella_de(FALSA)
    assert huella != FALSA
    assert len(huella) == 64
    assert huella == huella_de(FALSA)
    assert huella != huella_de(OTRA_FALSA)


def _clave(
    *,
    nombre: str = "lector",
    huella: str = "",
    scope: str = SOLO_LECTURA,
    rutas: tuple[str, ...] = (),
    metodos: frozenset[str] = METODOS_DE_LECTURA,
    monthly_usd: float | None = None,
    caduca_en: datetime | None = None,
    revocada: bool = False,
) -> ClaveApi:
    return ClaveApi(
        nombre=nombre,
        huella=huella or huella_de(FALSA),
        scope=scope,
        rutas=rutas,
        metodos=metodos,
        monthly_usd=monthly_usd,
        caduca_en=caduca_en,
        revocada=revocada,
    )


def test_solo_lectura_lee_y_no_escribe():
    clave = _clave(scope=SOLO_LECTURA)
    for metodo in METODOS_DE_LECTURA:
        assert clave.permite("/v1/models", metodo)
    for metodo in ("POST", "PUT", "PATCH", "DELETE"):
        assert not clave.permite("/v1/chat/completions", metodo)
        assert not clave.permite("/api/modos", metodo)


def test_restringido_hace_lo_que_dice_su_restriccion():
    clave = _clave(
        nombre="escritor",
        scope=RESTRINGIDO,
        rutas=("/v1/chat/completions",),
        metodos=frozenset({"POST"}),
    )
    assert clave.permite("/v1/chat/completions", "POST")
    # ni aunque el método sea el mismo en otra ruta
    assert not clave.permite("/v1/models", "POST")
    assert not clave.permite("/api/modos", "POST")
    # ni otro método en su propia ruta
    assert not clave.permite("/v1/chat/completions", "GET")


def test_restringido_sin_rutas_no_se_puede_crear():
    with pytest.raises(ClaveApiError):
        _clave(scope=RESTRINGIDO)


def test_solo_lectura_ignora_los_metodos_que_declare():
    # La regla manda sobre la configuración: una clave de solo lectura que
    # declara POST sigue siendo de solo lectura.
    clave = _clave(scope=SOLO_LECTURA, metodos=frozenset({"POST"}))
    assert not clave.permite("/v1/chat/completions", "POST")
    assert clave.permite("/v1/models", "GET")


def test_una_ruta_cubre_sus_hijos_y_no_sus_hermanas():
    clave = _clave(scope=RESTRINGIDO, rutas=("/v1",), metodos=frozenset({"GET"}))
    assert clave.permite("/v1/models", "GET")
    assert clave.permite("/v1/chat/completions", "GET")
    assert not clave.permite("/api/uso/v1", "GET")


def test_la_caducidad_por_fecha_se_respeta():
    ahora = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    viva = _clave(caduca_en=ahora + timedelta(hours=1))
    muerta = _clave(nombre="muerta", caduca_en=ahora - timedelta(seconds=1))
    sin_fecha = _clave(nombre="eterna")
    assert viva.vigente(ahora)
    assert not muerta.vigente(ahora)
    assert sin_fecha.vigente(ahora)
    # una fecha naive se lee como UTC, no como la hora local del taller
    naive = _clave(nombre="naive", caduca_en=datetime(2026, 11, 30, 13, 0))
    assert naive.vigente(ahora)


def test_la_revocacion_mata_la_clave():
    clave = _clave()
    assert clave.vigente()
    assert not clave.revocada
    revocada = replace(clave, revocada=True)
    assert not revocada.vigente()


def test_nombre_y_ambito_invalidos_no_existen():
    with pytest.raises(ClaveApiError):
        _clave(nombre="Con Mayusculas")
    with pytest.raises(ClaveApiError):
        _clave(scope="total")
    with pytest.raises(ClaveApiError):
        _clave(huella="no-es-una-huella")
    with pytest.raises(ClaveApiError):
        _clave(monthly_usd=-1.0)
    with pytest.raises(ClaveApiError):
        _clave(rutas=("v1",))


# --- The registry --------------------------------------------------------------


def test_crear_guarda_la_huella_y_nunca_el_valor(tmp_path):
    valor = claves_api.crear(tmp_path, "lector", SOLO_LECTURA)
    assert valor.startswith(PREFIJO)
    texto = (tmp_path / claves_api.CLAVES_FILENAME).read_text(encoding="utf-8")
    assert valor not in texto
    assert huella_de(valor) in texto
    claves = claves_api.listar(tmp_path)
    assert [c.nombre for c in claves] == ["lector"]
    assert claves[0].huella == huella_de(valor)


def test_resolver_encuentra_la_clave_por_su_valor(tmp_path):
    valor = claves_api.crear(tmp_path, "lector", SOLO_LECTURA)
    clave = claves_api.resolver(tmp_path, valor)
    assert clave is not None
    assert clave.nombre == "lector"
    assert claves_api.resolver(tmp_path, OTRA_FALSA) is None
    assert claves_api.resolver(tmp_path, "") is None


def test_un_nombre_repetido_no_sustituye_en_silencio(tmp_path):
    claves_api.crear(tmp_path, "lector")
    with pytest.raises(ClaveApiError):
        claves_api.crear(tmp_path, "lector")
    assert len(claves_api.listar(tmp_path)) == 1


def test_la_revocacion_surte_en_la_siguiente_lectura(tmp_path):
    """Sin reiniciar nada: el registro se lee en cada petición."""
    valor = claves_api.crear(tmp_path, "lector")
    viva = claves_api.resolver(tmp_path, valor)
    assert viva is not None
    assert viva.vigente()
    assert claves_api.revocar(tmp_path, "lector") is True
    clave = claves_api.resolver(tmp_path, valor)
    assert clave is not None
    assert not clave.vigente()
    assert claves_api.revocar(tmp_path, "no-existe") is False


def test_el_registro_corrupto_no_impide_arrancar(tmp_path):
    (tmp_path / claves_api.CLAVES_FILENAME).write_text("[[claves]]", encoding="utf-8")
    assert claves_api.listar(tmp_path) == []
    assert claves_api.resolver(tmp_path, FALSA) is None


def test_una_entrada_mala_se_ignora_y_las_buenas_siguen(tmp_path):
    bueno = claves_api.crear(tmp_path, "bueno")
    (tmp_path / claves_api.CLAVES_FILENAME).write_text(
        '[claves.malo]\nscope = "total"\n\n[claves.bueno]\nhuella = "'
        + huella_de(bueno)
        + '"\n',
        encoding="utf-8",
    )
    nombres = [c.nombre for c in claves_api.listar(tmp_path)]
    assert "malo" not in nombres
    assert "bueno" in nombres


def test_la_caducidad_se_lee_de_la_fecha_escrita(tmp_path):
    manana = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    claves_api.crear(tmp_path, "temporal", caduca_en=manana)
    clave = claves_api.listar(tmp_path)[0]
    assert clave.caduca_en is not None
    assert clave.caduca_en.tzinfo is not None
    assert clave.vigente()


# --- The gate: the routes a key is admitted on --------------------------------


HEADERS = {"host": "127.0.0.1"}
#: What the fake provider reports: the money of one call, with the price below.
USO = {"prompt_tokens": 1200, "completion_tokens": 300, "total_tokens": 1500}
PRECIO = "[profiles.price]\ninput_per_million = 0.5\noutput_per_million = 1.0\n"
DINERO_DE_UNA_LLAMADA = 1200 * 0.5 / 1_000_000 + 300 * 1.0 / 1_000_000
_TURNO = {"messages": [{"role": "user", "content": "hola"}]}
#: A fixed instant, so the month of the budget is decided and not waited for.
ENERO = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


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


def _cliente(app):
    # TestClient pretends to be 127.0.0.1: without this, `scope["client"]` is
    # "testclient" and our own loopback rule refuses every request.
    from fastapi.testclient import TestClient

    return TestClient(app, client=("127.0.0.1", 50000))


def _cerebro(tmp_path, monkeypatch, url: str, precio: str = PRECIO) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.delenv("MAG_V1_MAX_LLAMADAS", raising=False)
    (tmp_path / "brains.toml").write_text(
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        f'base_url = "{url}"\nmodel = "m-local"\n'
        'band = "A"\napi_key_env = ""\n' + precio,
        encoding="utf-8",
    )


def _app(tmp_path, monkeypatch, url: str):
    from multiagentg.infrastructure.agent_server.agent_server import create_app

    _cerebro(tmp_path, monkeypatch, url)
    return create_app(auth_token="secreto-de-sesion", workspace_path=tmp_path / "ws")


def _crear(tmp_path, nombre: str, scope: str = SOLO_LECTURA, **kwargs) -> str:
    return claves_api.crear(tmp_path, nombre, scope, **kwargs)


def _escritor(tmp_path, nombre: str, **kwargs) -> str:
    """A key that may write: a restricted one, on the route it names."""
    return claves_api.crear(
        tmp_path,
        nombre,
        RESTRINGIDO,
        rutas=("/v1/chat/completions",),
        metodos=("POST",),
        **kwargs,
    )


def _con(valor: str) -> dict:
    return {**HEADERS, "Authorization": f"Bearer {valor}"}


def _sesion() -> dict:
    return _con("secreto-de-sesion")


def _fake(tmp_path, monkeypatch):
    from tests.multiagentg.servidor_falso import Respuesta, ServidorFalso

    servidor = ServidorFalso(
        responder=lambda prompt: Respuesta(texto="hola", uso=dict(USO))
    )
    servidor.__enter__()
    return servidor


def _cerrar(servidor) -> None:
    servidor.__exit__(None, None, None)


def test_una_clave_de_solo_lectura_lee_y_no_escribe(tmp_path, monkeypatch):
    servidor = _fake(tmp_path, monkeypatch)
    valor = _crear(tmp_path, "lector", SOLO_LECTURA)
    cliente = _cliente(_app(tmp_path, monkeypatch, servidor.url))
    leido = cliente.get("/v1/models", headers=_con(valor))
    escrito = cliente.post("/v1/chat/completions", headers=_con(valor), json=_TURNO)
    assert leido.status_code == 200
    assert escrito.status_code == 403
    assert "scope" in escrito.json()["detail"].lower()
    # El cerebro no oyó nada: el rechazo por ámbito es anterior a la llamada.
    assert servidor.chats() == []
    _cerrar(servidor)


def test_un_ambito_restringido_hace_lo_que_dice_su_restriccion(tmp_path, monkeypatch):
    servidor = _fake(tmp_path, monkeypatch)
    valor = _crear(
        tmp_path,
        "escritor",
        RESTRINGIDO,
        rutas=("/v1/chat/completions", "/v1/models"),
        metodos=("GET",),
    )
    cliente = _cliente(_app(tmp_path, monkeypatch, servidor.url))
    # una de sus rutas, con uno de sus métodos: pasa
    lee = cliente.get("/v1/models", headers=_con(valor))
    # una ruta que su restricción no nombra: 403 por ámbito
    fuera_de_ruta = cliente.get("/api/uso/v1", headers=_con(valor))
    # una de sus rutas con un método que no declaró: 403, antes del cuerpo
    escribe = cliente.post("/v1/chat/completions", headers=_con(valor), json=_TURNO)
    assert lee.status_code == 200
    assert fuera_de_ruta.status_code == 403
    assert escribe.status_code == 403
    assert "scope" in escribe.json()["detail"].lower()
    # El cerebro no oyó nada: el rechazo por ámbito es anterior a la llamada.
    assert servidor.chats() == []
    _cerrar(servidor)


def test_el_token_de_sesion_sigue_pudiendo_todo(tmp_path, monkeypatch):
    """Una clave con permiso no sustituye al token general: es una credencial
    más, no una sustitución."""
    servidor = _fake(tmp_path, monkeypatch)
    _crear(tmp_path, "lector", SOLO_LECTURA)
    cliente = _cliente(_app(tmp_path, monkeypatch, servidor.url))
    assert (
        cliente.post("/v1/chat/completions", headers=_sesion(), json=_TURNO).status_code
        == 200
    )
    _cerrar(servidor)


def test_una_clave_revocada_no_entra_en_la_siguiente_peticion(tmp_path, monkeypatch):
    """Sin rearrancar nada: el registro se lee en cada petición."""
    servidor = _fake(tmp_path, monkeypatch)
    valor = _crear(tmp_path, "lector", SOLO_LECTURA)
    app = _app(tmp_path, monkeypatch, servidor.url)
    cliente = _cliente(app)
    primera = cliente.get("/v1/models", headers=_con(valor))
    assert primera.status_code == 200
    assert claves_api.revocar(tmp_path, "lector") is True
    segunda = cliente.get("/v1/models", headers=_con(valor))
    assert segunda.status_code == 401
    # Y con el mismo servidor, sin volver a montar nada (misma app, mismo uso).
    tercera = cliente.get("/v1/models", headers=_con(valor))
    assert tercera.status_code == 401
    _cerrar(servidor)


def test_una_clave_caducada_no_entra(tmp_path, monkeypatch):
    servidor = _fake(tmp_path, monkeypatch)
    ayer = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    valor = _crear(tmp_path, "temporal", SOLO_LECTURA, caduca_en=ayer)
    cliente = _cliente(_app(tmp_path, monkeypatch, servidor.url))
    assert cliente.get("/v1/models", headers=_con(valor)).status_code == 401
    _cerrar(servidor)


def test_una_credencial_con_la_marca_y_desconocida_es_401(tmp_path, monkeypatch):
    """No se puede distinguir una clave revocada de una que no existe."""
    servidor = _fake(tmp_path, monkeypatch)
    cliente = _cliente(_app(tmp_path, monkeypatch, servidor.url))
    assert cliente.get("/v1/models", headers=_con(FALSA)).status_code == 401
    assert cliente.get("/v1/models", headers={"host": "127.0.0.1"}).status_code == 401
    assert (
        cliente.get("/v1/models", headers=_con("token-equivocado")).status_code == 401
    )
    _cerrar(servidor)


def test_un_host_ajeno_no_entra_con_una_clave_valida(tmp_path, monkeypatch):
    """P-059: una clave con permiso no es un pase libre para un origen ajeno."""
    servidor = _fake(tmp_path, monkeypatch)
    valor = _crear(tmp_path, "lector", SOLO_LECTURA)
    from fastapi.testclient import TestClient

    cliente = TestClient(
        _app(tmp_path, monkeypatch, servidor.url), client=("10.0.0.8", 50000)
    )
    assert cliente.get("/v1/models", headers=_con(valor)).status_code == 403
    _cerrar(servidor)


def test_sin_credencial_la_ruta_es_401_no_404(tmp_path, monkeypatch):
    """P-114: lo que cuelga de la puerta propia responde 401 sin credencial."""
    servidor = _fake(tmp_path, monkeypatch)
    _crear(tmp_path, "lector", SOLO_LECTURA)
    cliente = _cliente(_app(tmp_path, monkeypatch, servidor.url))
    respuesta = cliente.post(
        "/v1/chat/completions", headers={"host": "127.0.0.1"}, json=_TURNO
    )
    assert respuesta.status_code == 401
    _cerrar(servidor)


# --- The budget of a key: the one accounting ----------------------------------


def test_el_presupuesto_de_la_clave_esta_en_la_unica_contabilidad(
    tmp_path, monkeypatch
):
    """Un tope de exactamente el dinero de una llamada: la segunda es 429 y el
    cerebro no la oye. La cubita es la de `UsoV1`, no un contador de este
    módulo."""
    from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1

    uso = UsoV1()
    clave = ClaveApi(
        nombre="lector",
        huella=huella_de(FALSA),
        monthly_usd=DINERO_DE_UNA_LLAMADA,
    )
    ambitos = Scope(workspace="/ws", user=clave.nombre, agent="no-agent")
    presupuesto = Budget.from_dict({"monthly_user": clave.monthly_usd})
    uso.exigir_presupuesto(ambitos, presupuesto, ENERO)
    uso.contar(
        "local",
        "m-local",
        _uso(),
        _precio(),
        ambitos=ambitos,
        ahora=ENERO,
    )
    with pytest.raises(HTTPException) as corte:
        uso.exigir_presupuesto(ambitos, presupuesto, ENERO)
    assert corte.value.status_code == 429
    assert "lector" in corte.value.detail


def test_el_gasto_de_una_clave_no_vacia_la_cubeta_del_token_de_sesion(
    tmp_path, monkeypatch
):
    servidor = _fake(tmp_path, monkeypatch)
    tope = f"[presupuesto]\nmonthly_user = {DINERO_DE_UNA_LLAMADA}\n"
    (tmp_path / "prefs.toml").write_text(tope, encoding="utf-8")
    valor = _escritor(tmp_path, "escritor")
    app = _app(tmp_path, monkeypatch, servidor.url)
    cliente = _cliente(app)
    # Cada identidad gasta en SU cubeta: la llamada de la clave llena la de la
    # clave y deja la del token de sesión donde estaba.
    clave_uno = cliente.post("/v1/chat/completions", headers=_con(valor), json=_TURNO)
    sesion_uno = cliente.post("/v1/chat/completions", headers=_sesion(), json=_TURNO)
    clave_dos = cliente.post("/v1/chat/completions", headers=_con(valor), json=_TURNO)
    sesion_dos = cliente.post("/v1/chat/completions", headers=_sesion(), json=_TURNO)
    assert clave_uno.status_code == 200
    assert sesion_uno.status_code == 200
    assert clave_dos.status_code == 429
    assert sesion_dos.status_code == 429
    assert "escritor" in clave_dos.json()["detail"]
    assert "user" in sesion_dos.json()["detail"]
    _cerrar(servidor)


def test_el_presupuesto_de_la_clave_se_declara_en_la_clave(tmp_path, monkeypatch):
    servidor = _fake(tmp_path, monkeypatch)
    valor = _escritor(tmp_path, "escritor", monthly_usd=DINERO_DE_UNA_LLAMADA)
    clave = claves_api.resolver(tmp_path, valor)
    assert clave is not None
    assert clave.monthly_usd == DINERO_DE_UNA_LLAMADA
    cliente = _cliente(_app(tmp_path, monkeypatch, servidor.url))
    primera = cliente.post("/v1/chat/completions", headers=_con(valor), json=_TURNO)
    segunda = cliente.post("/v1/chat/completions", headers=_con(valor), json=_TURNO)
    assert primera.status_code == 200
    assert segunda.status_code == 429
    assert "escritor" in segunda.json()["detail"]
    _cerrar(servidor)


# --- The silence --------------------------------------------------------------


def test_el_valor_no_aparece_en_el_registro_ni_en_los_registros(tmp_path, caplog):
    """Ni en el fichero de estado ni en una línea de log: lo que existe es la
    huella."""
    import logging

    valor = claves_api.crear(tmp_path, "lector", SOLO_LECTURA)
    with caplog.at_level(logging.DEBUG):
        claves_api.resolver(tmp_path, valor)
        claves_api.listar(tmp_path)
        claves_api.resolver(tmp_path, FALSA)
        claves_api.revocar(tmp_path, "lector")
        claves_api.resolver(tmp_path, valor)
    assert valor not in (tmp_path / claves_api.CLAVES_FILENAME).read_text(
        encoding="utf-8"
    )
    for registro in caplog.records:
        assert valor not in registro.getMessage()


def test_ningun_camino_deja_el_valor_en_argv(tmp_path):
    """El valor no viaja a ningún subproceso ni a ninguna variable de entorno:
    se comprueba el código, no la intención."""
    from pathlib import Path as Ruta

    raiz = Ruta(__file__).resolve().parents[2]
    modulos = [
        raiz / "src/multiagentg/domain/clave_api.py",
        raiz / "src/multiagentg/infrastructure/cerebros/claves_api.py",
        raiz / "src/multiagentg/infrastructure/agent_server/puerta_de_claves.py",
    ]
    for modulo in modulos:
        texto = modulo.read_text(encoding="utf-8")
        for prohibido in ("subprocess", "os.environ", "sys.argv", "environ["):
            assert prohibido not in texto, f"{modulo.name} no debe usar {prohibido}"


def test_el_filtro_de_logs_tapa_el_valor_de_una_clave_con_permiso(tmp_path):
    """La marca de una clave nuestra es pública, y eso es justo lo que permite
    tapar su valor en un log sin que nadie guarde el valor para reconocerlo."""
    import logging

    from multiagentg.infrastructure.agent_server.guardia import (
        TAPADO,
        RedactaClaveDeSesion,
    )

    valor = acunar()
    filtro = RedactaClaveDeSesion()
    linea = f"Bearer {valor} en /sockets/events?session_api_key=otra-cosa"
    registro = logging.LogRecord(
        "uvicorn.access", logging.INFO, "x", 1, linea, (), None
    )
    assert filtro.filter(registro) is True
    assert valor not in registro.getMessage()
    assert PREFIJO not in registro.msg
    assert TAPADO in registro.msg


def test_el_filtro_no_se_lleva_por_delante_el_resto_del_texto():
    """Tapar el valor no tapa la línea: el motivo del rechazo sigue entero."""
    import logging

    from multiagentg.infrastructure.agent_server.guardia import (
        TAPADO,
        RedactaClaveDeSesion,
    )

    filtro = RedactaClaveDeSesion()
    registro = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "x",
        1,
        "rechazado: %s (%s)",
        (f"{PREFIJO}un-valor-falso", "403"),
        None,
    )
    filtro.filter(registro)
    assert "rechazado:" in registro.msg
    argumentos = registro.args
    assert isinstance(argumentos, tuple)
    assert "403" in argumentos
    primero = argumentos[0]
    assert isinstance(primero, str)
    assert TAPADO in primero


# --- The command line: creating is the only moment the value exists ----------


def _cli(argv: list[str]) -> int:
    from multiagentg.presentation.cli import main

    return main(argv)


def test_el_comando_crea_y_muestra_el_valor_una_vez(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    estado = ["--state-dir", str(tmp_path)]
    assert _cli(["claves", *estado, "crear", "lector"]) == 0
    texto = capsys.readouterr().out
    assert "magpk_" in texto
    valor = next(line for line in texto.splitlines() if line.startswith("magpk_"))
    # Y no se vuelve a mostrar: el registro no lo tiene, así que nadie puede.
    assert valor not in (tmp_path / claves_api.CLAVES_FILENAME).read_text(
        encoding="utf-8"
    )
    clave = claves_api.resolver(tmp_path, valor)
    assert clave is not None
    assert clave.nombre == "lector"
    # Listar no muestra valores: solo lo que hay en disco, que es la huella.
    assert _cli(["claves", *estado, "list"]) == 0
    listado = capsys.readouterr().out
    assert valor not in listado
    assert "lector" in listado
    assert "read-only" in listado


def test_el_comando_restringido_exige_sus_rutas(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    estado = ["--state-dir", str(tmp_path)]
    # Un ámbito restringido sin rutas no cubre nada: no se crea.
    assert _cli(["claves", *estado, "crear", "solo", "--scope", "restricted"]) == 1
    assert "Error:" in capsys.readouterr().out
    assert claves_api.listar(tmp_path) == []
    assert (
        _cli(
            [
                "claves",
                *estado,
                "crear",
                "escritor",
                "--scope",
                "restricted",
                "--ruta",
                "/v1/chat/completions",
                "--metodo",
                "POST",
                "--presupuesto",
                "5",
                "--caduca",
                "2027-01-31",
            ]
        )
        == 0
    )
    clave = claves_api.listar(tmp_path)[0]
    assert clave.scope == RESTRINGIDO
    assert clave.rutas == ("/v1/chat/completions",)
    assert clave.metodos == frozenset({"POST"})
    assert clave.monthly_usd == 5.0
    assert clave.caduca_en is not None
    assert clave.permite("/v1/chat/completions", "POST")
    assert not clave.permite("/v1/models", "GET")


def test_el_comando_revoca_y_lo_dice(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    estado = ["--state-dir", str(tmp_path)]
    _cli(["claves", *estado, "crear", "lector"])
    capsys.readouterr()
    assert _cli(["claves", *estado, "revocar", "lector"]) == 0
    assert "401" in capsys.readouterr().out
    assert not claves_api.listar(tmp_path)[0].vigente()
    assert _cli(["claves", *estado, "revocar", "nadie"]) == 1


def test_el_comando_no_admite_el_valor_por_argv(tmp_path, monkeypatch):
    """La marca de una clave nuestra como argumento sería material de clave en
    la lista de procesos: `mag claves` no acepta ningún valor."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    with pytest.raises(SystemExit):
        _cli(["claves", "crear", "lector", f"{PREFIJO}valor-ajeno"])
    assert claves_api.listar(tmp_path) == []
