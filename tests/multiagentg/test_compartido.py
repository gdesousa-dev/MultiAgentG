"""El cálculo compartido entre workers se hace una vez y su fallo llega a todos."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.multiagentg.compartido import una_vez_por_ejecucion
from tests.multiagentg.plazos import MARGEN_S


def test_dos_que_llegan_a_la_vez_calculan_una_sola_vez(tmp_path) -> None:
    llamadas = []
    dentro = threading.Event()

    def calcular():
        llamadas.append(1)
        dentro.set()
        # El segundo llega mientras el primero aún calcula.
        threading.Event().wait(0.5)
        return {"valor": 7}

    carpeta = tmp_path / "compartida"
    with ThreadPoolExecutor(2) as hilos:
        primero = hilos.submit(una_vez_por_ejecucion, carpeta, calcular, MARGEN_S)
        dentro.wait(MARGEN_S)
        segundo = hilos.submit(una_vez_por_ejecucion, carpeta, calcular, MARGEN_S)
        assert primero.result() == segundo.result() == {"valor": 7}
    assert llamadas == [1]


def test_el_fallo_del_primero_llega_al_segundo(tmp_path) -> None:
    def calcular():
        raise RuntimeError("git se colgó")

    carpeta = tmp_path / "compartida"
    with pytest.raises(RuntimeError, match="git se colgó"):
        una_vez_por_ejecucion(carpeta, calcular, MARGEN_S)
    with pytest.raises(pytest.fail.Exception, match="git se colgó"):
        una_vez_por_ejecucion(carpeta, lambda: {}, MARGEN_S)


def test_si_nadie_acaba_el_que_espera_se_rinde_con_su_plazo(tmp_path) -> None:
    carpeta = tmp_path / "compartida"
    carpeta.mkdir()  # alguien empezó y no ha escrito nada
    with pytest.raises(pytest.fail.Exception, match=r"no acabó en 0\.2 s"):
        una_vez_por_ejecucion(carpeta, lambda: {}, 0.2)
