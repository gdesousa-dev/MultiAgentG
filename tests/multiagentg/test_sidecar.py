"""Sidecar: hijo gestionado (start, ready, stop). Patrón de ExternalAgent, motor propio.

El padre manda start; el hijo avisa ready; al cerrar, stop lo mata.
Sin ventanas: CREATE_NO_WINDOW en Windows. Sin red salvo loopback.
"""

from multiagentg.infrastructure.sidecar.manager import Sidecar


class FalsoProceso:
    def __init__(self):
        self.terminado = False
        self.matado = False

    def terminate(self):
        self.terminado = True

    def kill(self):
        self.matado = True

    def wait(self, timeout=None):
        return 0


def test_start_avisa_ready_y_stop_mata():
    lanzados = []

    def finge_lanzar(comando, env):
        lanzados.append((comando, env))
        return FalsoProceso()

    sonda_ok = []
    sidecar = Sidecar(
        comando=["mag", "server"],
        env={"MAG_AUTH_TOKEN": "t"},
        lanzar=finge_lanzar,
        sondear=lambda url: sonda_ok.append(url) or True,
    )
    handle = sidecar.start("127.0.0.1", 8099, espera_seg=5)
    assert handle.escuchando_en == ("127.0.0.1", 8099)
    assert sonda_ok == ["http://127.0.0.1:8099/api/server_info"]
    sidecar.stop()
    assert lanzados[0][0] == ["mag", "server"]
    assert lanzados[0][1]["MAG_AUTH_TOKEN"] == "t"


def test_sin_ready_no_hay_handle():
    import pytest

    sidecar = Sidecar(
        comando=["mag", "server"],
        env={},
        lanzar=lambda c, e: FalsoProceso(),
        sondear=lambda url: False,
    )
    with pytest.raises(TimeoutError):
        sidecar.start("127.0.0.1", 8099, espera_seg=1)
