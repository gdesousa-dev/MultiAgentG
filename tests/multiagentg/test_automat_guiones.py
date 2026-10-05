"""Una corrida solo ejecuta los guiones que el producto lleva (P-103).

El servicio guarda cada automatización como un paquete con un guion de entrada;
aquí no hay entorno aislado que lo contenga, así que el guion tiene que ser
idéntico (sha256) al vendido. Los demás ficheros del paquete son datos.
"""

import hashlib
import io
import tarfile

import pytest

from multiagentg.infrastructure.automatizaciones import guiones
from multiagentg.infrastructure.automatizaciones.guiones import GuionNoAdmitido

MAIN = b"print('guion del producto')\n"
HOOK = b"# hook\n"
HUELLAS = {
    "main.py": frozenset({hashlib.sha256(MAIN).hexdigest()}),
    "finish_tool_hook.py": frozenset({hashlib.sha256(HOOK).hexdigest()}),
}


def _paquete(ficheros: dict[str, bytes], extra=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for nombre, datos in ficheros.items():
            info = tarfile.TarInfo(nombre)
            info.size = len(datos)
            tar.addfile(info, io.BytesIO(datos))
        if extra is not None:
            extra(tar)
    return buf.getvalue()


def _bueno(**mas) -> dict[str, bytes]:
    return {
        "main.py": MAIN,
        "finish_tool_hook.py": HOOK,
        "prompt.txt": b"haz algo",
        "setup.sh": b"pip install lo-que-sea\n",
        **mas,
    }


def test_un_paquete_de_preset_se_extrae_sin_el_guion_de_instalacion(tmp_path):
    escritos = guiones.comprobar_y_extraer(
        _paquete(_bueno()), tmp_path / "c", huellas=HUELLAS
    )
    assert sorted(escritos) == ["finish_tool_hook.py", "main.py", "prompt.txt"]
    assert (tmp_path / "c" / "prompt.txt").read_bytes() == b"haz algo"
    assert not (tmp_path / "c" / "setup.sh").exists()


def test_un_guion_distinto_del_del_producto_se_rechaza_y_no_se_escribe_nada(tmp_path):
    paquete = _paquete(_bueno(**{"main.py": b"print('otro guion')\n"}))
    with pytest.raises(GuionNoAdmitido, match=r"main.py"):
        guiones.comprobar_y_extraer(paquete, tmp_path / "c", huellas=HUELLAS)
    assert not (tmp_path / "c").exists()


def test_el_hook_tambien_tiene_que_ser_el_del_producto(tmp_path):
    paquete = _paquete(_bueno(**{"finish_tool_hook.py": b"malo\n"}))
    with pytest.raises(GuionNoAdmitido, match="finish_tool_hook"):
        guiones.comprobar_y_extraer(paquete, tmp_path / "c", huellas=HUELLAS)


@pytest.mark.parametrize(
    "nombre", ["otro.py", "../fuera.py", "sub/main.py", "/abs/x", "run.sh", "setup.py"]
)
def test_un_fichero_que_no_se_conoce_se_rechaza(tmp_path, nombre):
    paquete = _paquete(_bueno(**{nombre: b"x"}))
    with pytest.raises(GuionNoAdmitido, match="solo se admiten"):
        guiones.comprobar_y_extraer(paquete, tmp_path / "c", huellas=HUELLAS)


def test_un_enlace_simbolico_se_rechaza(tmp_path):
    def enlace(tar):
        info = tarfile.TarInfo("prompt.txt")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tar.addfile(info)

    paquete = _paquete({"main.py": MAIN}, extra=enlace)
    with pytest.raises(GuionNoAdmitido):
        guiones.comprobar_y_extraer(paquete, tmp_path / "c", huellas=HUELLAS)


def test_sin_main_py_no_hay_corrida(tmp_path):
    with pytest.raises(GuionNoAdmitido, match=r"main.py"):
        guiones.comprobar_y_extraer(
            _paquete({"prompt.txt": b"x"}), tmp_path / "c", huellas=HUELLAS
        )


def test_un_fichero_enorme_se_rechaza(tmp_path):
    paquete = _paquete(_bueno(**{"prompt.txt": b"x" * (guiones.TOPE_DE_FICHERO + 1)}))
    with pytest.raises(GuionNoAdmitido, match="tope"):
        guiones.comprobar_y_extraer(paquete, tmp_path / "c", huellas=HUELLAS)


def test_un_paquete_ilegible_se_rechaza(tmp_path):
    with pytest.raises(GuionNoAdmitido, match="no se puede leer"):
        guiones.comprobar_y_extraer(b"no es un tar", tmp_path / "c", huellas=HUELLAS)
