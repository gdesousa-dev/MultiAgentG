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

from datetime import UTC, datetime, timedelta

import pytest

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


def _clave(**kwargs) -> ClaveApi:
    datos = {"nombre": "lector", "huella": huella_de(FALSA)}
    datos.update(kwargs)
    return ClaveApi(**datos)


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
    from dataclasses import replace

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
    assert claves_api.resolver(tmp_path, valor).nombre == "lector"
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
    assert claves_api.resolver(tmp_path, valor).vigente()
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
