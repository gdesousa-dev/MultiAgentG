"""Las claves de sesión del servidor vendido: `in` en tiempo constante (P-020).

Son piezas puras (sin importar el vendor): entran en la suite normal. Que el
vendor las use de verdad se prueba en `test_vendor_auth.py`, en un proceso aparte.
"""

import secrets

import pytest

from multiagentg.infrastructure.agent_server.guardia import ClavesDeSesion


@pytest.mark.parametrize("claves", [[], [""], ["buena", ""], [None], [b"bytes"]])
def test_claves_de_sesion_rechaza_una_lista_vacia_o_con_huecos(claves):
    # Fail-closed al arrancar: una lista vacía abriría la auth del vendor
    # (`if not config.session_api_keys: return`).
    with pytest.raises(ValueError, match="clave"):
        ClavesDeSesion(claves)


def test_claves_de_sesion_reconoce_solo_su_clave():
    claves = ClavesDeSesion(["secreto-uno", "secreto-dos"])
    assert "secreto-uno" in claves
    assert "secreto-dos" in claves
    assert "secreto-tres" not in claves
    assert "secreto" not in claves
    assert "secreto-uno-y-mas" not in claves
    assert "" not in claves
    assert None not in claves
    assert 42 not in claves
    assert b"secreto-uno" not in claves


def test_claves_de_sesion_es_una_lista_normal_para_el_resto_del_vendor():
    claves = ClavesDeSesion(["a", "b"])
    assert isinstance(claves, list)
    assert claves and claves[0] == "a" and len(claves) == 2
    assert list(claves) == ["a", "b"]


@pytest.mark.parametrize("intento", ["ñandú", "\udc80", "clave\x00", "🔑" * 40])
def test_claves_de_sesion_no_revienta_con_texto_raro(intento):
    # secrets.compare_digest con str no ASCII lanza TypeError (500 en vez de 401).
    assert intento not in ClavesDeSesion(["secreto"])
    assert intento in ClavesDeSesion(["secreto", intento])


def test_claves_de_sesion_compara_en_tiempo_constante(monkeypatch):
    llamadas: list[tuple[bytes, bytes]] = []
    real = secrets.compare_digest

    def espia(a, b):
        llamadas.append((a, b))
        return real(a, b)

    monkeypatch.setattr(secrets, "compare_digest", espia)
    claves = ClavesDeSesion(["uno", "dos", "tres"])
    assert "uno" in claves
    # Sin cortocircuito: aunque acierte la primera, mira todas.
    assert len(llamadas) == 3
    llamadas.clear()
    assert "otra" not in claves
    assert len(llamadas) == 3
