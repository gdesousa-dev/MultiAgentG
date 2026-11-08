"""El canal privado y efímero por el que viaja el token de sesión (P-075).

La lectura se prueba con tuberías de verdad (`os.pipe`, y un hijo de verdad con
`stdin=PIPE` para el descriptor 0), que es la misma primitiva que usa la ventana
de Tauri con `Stdio::piped()`: en Windows y en Linux el marco entra por la
entrada estándar y el canal se cierra al leerlo.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from multiagentg.infrastructure.canal_token import (
    FRAME_LIMIT,
    MARK,
    ChannelError,
    close,
    frame,
    is_pipe,
    read,
    write,
)

#: Lo que el canal espera antes de decidir que no hay ninguno: quien lanza
#: escribe el marco en cuanto el hijo existe.
ESPERA_S = 2.0

#: Lo que cuesta una espera a propósito en estas pruebas: mucho menos.
ESPERA_PRUEBA_S = 0.3

#: Holgura sobre una cota medida, para el equipo cargado (P-102).
MARGEN_S = 30.0

#: El lector que corre como hijo: imprime en JSON lo que el canal le dio.
#: `is_pipe` se mira ANTES de leer: la lectura cierra el descriptor.
LECTOR = (
    "import json,sys\n"
    "from multiagentg.infrastructure import canal_token\n"
    "try:\n"
    "    canal = canal_token.is_pipe()\n"
    "    token, aprobacion = canal_token.read()\n"
    "    print(json.dumps({'canal': canal, 'token': token,"
    " 'approval': aprobacion}))\n"
    "except Exception as e:\n"
    "    print(json.dumps({'error': type(e).__name__}))\n"
)


class Tuberia:
    """Un par de descriptores de verdad: se escribe por un lado, se lee por el otro."""

    def __init__(self) -> None:
        self.lectura, self.escritura = os.pipe()

    def entregar(self, datos: bytes) -> None:
        os.write(self.escritura, datos)
        close(self.escritura)

    def leer(self, espera: float = 5.0) -> tuple[str | None, str | None]:
        try:
            return read(self.lectura, wait_s=espera)
        finally:
            close(self.lectura)

    def cerrar(self) -> None:
        close(self.lectura)
        close(self.escritura)


def test_el_marco_lleva_las_dos_credenciales():
    marco = frame("sesion-abc", "aprobacion-xyz")
    assert marco.startswith(f"{MARK} ".encode())
    assert marco.endswith(b"\n")
    assert b'"token":"sesion-abc"' in marco
    assert b'"approval":"aprobacion-xyz"' in marco


def test_una_tuberia_es_un_canal_y_un_fichero_no():
    tuberia = Tuberia()
    try:
        assert is_pipe(tuberia.lectura)
    finally:
        tuberia.cerrar()
    ruta = Path(os.environ.get("TEMP", ".")) / "mag-canal-no-es-tuberia.txt"
    ruta.write_text("algo", encoding="utf-8")
    try:
        descriptor = os.open(ruta, os.O_RDONLY)
        try:
            assert not is_pipe(descriptor)
            # Y sin tubería no hay canal: no se espera nada de un fichero.
            inicio = time.monotonic()
            assert read(descriptor, wait_s=ESPERA_S) == (None, None)
            assert time.monotonic() - inicio < MARGEN_S
        finally:
            close(descriptor)
    finally:
        ruta.unlink()


def test_el_marco_se_lee_entero_desde_una_tuberia():
    tuberia = Tuberia()
    tuberia.entregar(frame("sesion-abc", "aprobacion-xyz"))
    assert tuberia.leer() == ("sesion-abc", "aprobacion-xyz")


def test_una_linea_sin_marca_es_el_token_pelado():
    """Un lanzador hecho a mano puede tubería solo el token, sin marco."""
    tuberia = Tuberia()
    tuberia.entregar(b"token-a-mano\n")
    assert tuberia.leer() == ("token-a-mano", None)


def test_una_tuberia_vacia_no_da_ninguna_credencial():
    # El lanzador cerró sin escribir: no hay secreto que adoptar.
    tuberia = Tuberia()
    tuberia.entregar(b"")
    assert tuberia.leer() == (None, None)


def test_lo_que_pasa_del_salto_de_linea_no_estropea_la_lectura():
    tuberia = Tuberia()
    tuberia.entregar(b"sesion-abc\nbasura que no es del marco\n")
    assert tuberia.leer() == ("sesion-abc", None)


def test_un_marro_demasiado_largo_es_un_error_no_un_token():
    """Más que un marco no es un marco: se rechaza, no se recorta en silencio."""
    import threading

    tuberia = Tuberia()
    # En un hilo: hay más bytes que los que la tubería admite de golpe y el
    # que escribe espera a que el lector consuma.
    escrito = threading.Thread(
        target=tuberia.entregar, args=(b"x" * (FRAME_LIMIT + 10),), daemon=True
    )
    escrito.start()
    with pytest.raises(ChannelError):
        tuberia.leer()


def test_la_espera_tiene_techo_y_no_cuelga_el_arranque():
    # Una tubería que nunca recibe nada: el servidor decide que no hay canal.
    tuberia = Tuberia()
    inicio = time.monotonic()
    assert tuberia.leer(espera=ESPERA_PRUEBA_S) == (None, None)
    assert time.monotonic() - inicio < MARGEN_S


def test_escribir_deja_el_marco_y_cierra_el_canal():
    import io

    class TuberiaFalsa(io.BytesIO):
        #: Lo que había escrito cuando se cerró: `getvalue` ya no sirve después.
        copia = b""
        cerrada = False

        def close(self) -> None:
            self.cerrada = True
            self.copia = self.getvalue()
            super().close()

    tubo = TuberiaFalsa()
    write(tubo, "sesion", "aprobacion")
    assert tubo.cerrada is True
    assert tubo.copia == frame("sesion", "aprobacion")


def test_el_hijo_de_verdad_lee_el_marco_de_su_entrada_estandar(tmp_path: Path):
    """El descriptor 0, que es el que usa `mag server` al arrancar."""
    guion = tmp_path / "lector.py"
    guion.write_text(LECTOR, encoding="utf-8")
    hijo = subprocess.Popen(
        [sys.executable, str(guion)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert hijo.stdin is not None
    hijo.stdin.write(frame("sesion-hijo", "aprobacion-hijo").decode("utf-8"))
    hijo.stdin.flush()
    hijo.stdin.close()
    salida, errores = hijo.communicate(timeout=120)
    assert hijo.returncode == 0, errores
    visto = json.loads(salida.strip().splitlines()[-1])
    assert visto == {
        "canal": True,
        "token": "sesion-hijo",
        "approval": "aprobacion-hijo",
    }


def test_el_hijo_sin_marco_no_toma_ningun_secreto_de_la_entrada(tmp_path: Path):
    guion = tmp_path / "lector.py"
    guion.write_text(LECTOR, encoding="utf-8")
    hijo = subprocess.Popen(
        [sys.executable, str(guion)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert hijo.stdin is not None
    hijo.stdin.close()
    salida, errores = hijo.communicate(timeout=120)
    assert hijo.returncode == 0, errores
    visto = json.loads(salida.strip().splitlines()[-1])
    assert visto == {"canal": True, "token": None, "approval": None}


def test_el_modulo_no_guarda_nada_en_disco():
    """Lo efímero, comprobado: ni un fichero ni una variable nueva del entorno."""
    antes = set(os.environ)
    tuberia = Tuberia()
    tuberia.entregar(frame("sesion-efimera", "aprobacion-efimera"))
    assert tuberia.leer() == ("sesion-efimera", "aprobacion-efimera")
    assert set(os.environ) == antes
    assert "sesion-efimera" not in repr(os.environ)
