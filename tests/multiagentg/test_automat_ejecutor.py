"""El ejecutor de corridas: proceso del producto, entorno mínimo y topes (P-103, P-053).

Se prueba con un lanzador de juguete (un guion que escribe su entorno o se duerme)
en lugar del lanzador real, que necesita el SDK: aquí importa lo que hace el
ejecutor con el proceso, no lo que el proceso hace.
"""

import asyncio
import hashlib
import io
import json
import os
import sys
import tarfile
import time
from pathlib import Path

import pytest

from multiagentg.infrastructure.automatizaciones import ejecutor as ejecutor_mod
from multiagentg.infrastructure.automatizaciones.config import (
    ConfigAutomatizaciones,
    Topes,
)
from multiagentg.infrastructure.automatizaciones.ejecutor import (
    EjecutorDeCorridas,
    HuecoAgotado,
)
from multiagentg.infrastructure.automatizaciones.guiones import GuionNoAdmitido

MAIN = b"# guion\n"
HUELLAS = {"main.py": frozenset({hashlib.sha256(MAIN).hexdigest()})}

JUGUETE = """
import json, os, sys, time
carpeta = sys.argv[1]
modo = os.environ.get("TEST_MODO", "ok")
if modo == "ok":
    with open(os.path.join(carpeta, "entorno.json"), "w") as f:
        json.dump({"env": dict(os.environ), "cwd": os.getcwd(), "ruta": sys.path[0]}, f)
    print("salida de la corrida")
elif modo == "fallar":
    print("algo salio mal", file=sys.stderr)
    sys.exit(3)
elif modo == "dormir":
    time.sleep(120)
"""

ID1 = "11111111-1111-4111-8111-111111111111"
ID2 = "22222222-2222-4222-8222-222222222222"
ID3 = "33333333-3333-4333-8333-333333333333"


def _paquete() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("main.py")
        info.size = len(MAIN)
        tar.addfile(info, io.BytesIO(MAIN))
    return buf.getvalue()


def _config(tmp_path, **topes):
    return ConfigAutomatizaciones(
        carpeta=tmp_path / "a",
        puerto=51000,
        token="tok-" + "x" * 28,
        topes=Topes(**topes),
    )


def _ejecutor(tmp_path, **topes):
    lanzador = tmp_path / "juguete.py"
    lanzador.write_text(JUGUETE, encoding="utf-8")
    return EjecutorDeCorridas(
        _config(tmp_path, **topes),
        lanzador=lanzador,
        vendor=tmp_path / "vendor",
        huellas=HUELLAS,
    )


async def _esperar_fin(ejecutor, run_id, plazo=30):
    corrida = ejecutor._corridas[run_id]
    await asyncio.wait_for(corrida.hecha.wait(), timeout=plazo)
    return ejecutor.estado(run_id)


def test_la_corrida_corre_en_su_carpeta_con_un_entorno_minimo(tmp_path, monkeypatch):
    monkeypatch.setenv("MAG_BRAIN_OLLAMA_API_KEY", "clave-del-proveedor")
    monkeypatch.setenv("OPENAI_API_KEY", "otra-clave")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.del.usuario:3128")

    async def caso():
        ejecutor = _ejecutor(tmp_path)
        pid = await ejecutor.lanzar(
            run_id=ID1,
            paquete=_paquete(),
            entorno={"TEST_MODO": "ok", "AGENT_SERVER_URL": "http://127.0.0.1:51000"},
            duracion_s=60,
        )
        estado = await _esperar_fin(ejecutor, ID1)
        return pid, estado

    pid, estado = asyncio.run(caso())
    assert pid > 0
    assert (estado.viva, estado.codigo) == (False, 0)
    assert "salida de la corrida" in estado.cola
    carpeta = tmp_path / "a" / "espacio" / "automation-runs" / ID1
    datos = json.loads((carpeta / "entorno.json").read_text())
    entorno = datos["env"]
    assert datos["cwd"].lower() == str(carpeta).lower()
    assert entorno["AGENT_SERVER_URL"] == "http://127.0.0.1:51000"
    # El `vendor` va delante; desde un checkout de fuentes el `src` del producto
    # va detrás, porque el lanzador marca el proceso como no volcable en Linux y
    # para eso necesita `multiagentg` (P-075). Nada más entra: ni rutas del
    # usuario ni nada que no sea del producto.
    src = Path(ejecutor_mod.__file__).resolve().parents[3]
    esperadas = [str(tmp_path / "vendor")]
    if (src / "multiagentg").is_dir():
        esperadas.append(str(src))
    assert entorno["PYTHONPATH"].split(os.pathsep) == esperadas
    # Nada de las claves de los proveedores ni de los proxies del usuario.
    assert "MAG_BRAIN_OLLAMA_API_KEY" not in entorno
    assert "OPENAI_API_KEY" not in entorno
    assert "HTTPS_PROXY" not in entorno
    assert "127.0.0.1" in entorno["NO_PROXY"]
    # El registro vive fuera de la carpeta del agente.
    assert (tmp_path / "a" / "registros" / f"{ID1}.log").is_file()
    assert not (carpeta / f"{ID1}.log").exists()


def test_una_corrida_que_falla_dice_su_codigo_y_su_salida(tmp_path):
    async def caso():
        ejecutor = _ejecutor(tmp_path)
        await ejecutor.lanzar(
            run_id=ID1,
            paquete=_paquete(),
            entorno={"TEST_MODO": "fallar"},
            duracion_s=60,
        )
        return await _esperar_fin(ejecutor, ID1)

    estado = asyncio.run(caso())
    assert estado.codigo == 3
    assert "algo salio mal" in estado.cola


def test_una_corrida_desconocida_no_tiene_estado(tmp_path):
    assert _ejecutor(tmp_path).estado(ID1) is None


@pytest.mark.parametrize("malo", ["../x", "a/b", "no-es-uuid", ""])
def test_un_id_de_corrida_con_rutas_no_lanza_nada(tmp_path, malo):
    async def caso():
        await _ejecutor(tmp_path).lanzar(
            run_id=malo, paquete=_paquete(), entorno={}, duracion_s=60
        )

    with pytest.raises(ValueError, match="id de corrida"):
        asyncio.run(caso())


def test_un_paquete_que_no_es_del_producto_no_lanza_ningun_proceso(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("main.py")
        info.size = 3
        tar.addfile(info, io.BytesIO(b"mal"))

    async def caso():
        ejecutor = _ejecutor(tmp_path)
        with pytest.raises(GuionNoAdmitido):
            await ejecutor.lanzar(
                run_id=ID1, paquete=buf.getvalue(), entorno={}, duracion_s=60
            )
        return ejecutor

    ejecutor = asyncio.run(caso())
    assert ejecutor.estado(ID1) is None


def test_detener_mata_el_proceso_y_deja_su_motivo(tmp_path):
    async def caso():
        ejecutor = _ejecutor(tmp_path)
        await ejecutor.lanzar(
            run_id=ID1,
            paquete=_paquete(),
            entorno={"TEST_MODO": "dormir"},
            duracion_s=60,
        )
        assert ejecutor.estado(ID1).viva
        # Sin servidor al otro lado, interrumpir conversaciones solo avisa.
        inicio = time.monotonic()
        await ejecutor.detener(ID1, "corrida cancelada")
        return ejecutor.estado(ID1), time.monotonic() - inicio

    estado, tardo = asyncio.run(caso())
    assert not estado.viva
    assert estado.motivo == "corrida cancelada"
    assert estado.codigo == -1
    assert tardo < 20


def test_el_vigilante_mata_la_corrida_que_pasa_de_su_plazo(tmp_path):
    async def caso():
        ejecutor = _ejecutor(tmp_path)
        await ejecutor.lanzar(
            run_id=ID1,
            paquete=_paquete(),
            entorno={"TEST_MODO": "dormir"},
            duracion_s=60,
        )
        ejecutor._corridas[ID1].plazo = time.monotonic() - 1

        class _Sesiones:
            def __call__(self):
                raise AssertionError("no debería llegar a la base")

        await ejecutor._vigilar_una_vez(_Sesiones())
        return ejecutor.estado(ID1)

    estado = asyncio.run(caso())
    assert not estado.viva
    assert "tiempo máximo" in estado.motivo


def test_la_duracion_pedida_se_recorta_al_tope(tmp_path):
    async def caso():
        ejecutor = _ejecutor(tmp_path, duracion_maxima_s=40, duracion_defecto_s=30)
        antes = time.monotonic()
        await ejecutor.lanzar(
            run_id=ID1,
            paquete=_paquete(),
            entorno={"TEST_MODO": "dormir"},
            duracion_s=99999,
        )
        plazo = ejecutor._corridas[ID1].plazo - antes
        await ejecutor.detener_todo()
        return plazo

    assert asyncio.run(caso()) < 45


def test_el_tope_de_corridas_a_la_vez_hace_esperar_y_luego_salta(tmp_path):
    async def caso():
        ejecutor = _ejecutor(tmp_path, corridas_a_la_vez=1, espera_de_hueco_s=1)
        await ejecutor.esperar_hueco(ID1)
        # Repetir para la misma corrida no gasta otro hueco.
        await ejecutor.esperar_hueco(ID1)
        with pytest.raises(HuecoAgotado, match="CORRIDAS_A_LA_VEZ"):
            await ejecutor.esperar_hueco(ID2)
        ejecutor.soltar_hueco(ID1)
        await ejecutor.esperar_hueco(ID2)
        ejecutor.soltar_hueco(ID2)

    asyncio.run(caso())


def test_el_hueco_se_libera_al_terminar_la_corrida(tmp_path):
    async def caso():
        ejecutor = _ejecutor(tmp_path, corridas_a_la_vez=1, espera_de_hueco_s=5)
        await ejecutor.esperar_hueco(ID1)
        await ejecutor.lanzar(
            run_id=ID1, paquete=_paquete(), entorno={"TEST_MODO": "ok"}, duracion_s=60
        )
        await _esperar_fin(ejecutor, ID1)
        await ejecutor.esperar_hueco(ID2)

    asyncio.run(caso())


def test_parar_el_servidor_mata_todas_las_corridas(tmp_path):
    async def caso():
        ejecutor = _ejecutor(tmp_path, corridas_a_la_vez=3)
        for run_id in (ID1, ID2, ID3):
            await ejecutor.lanzar(
                run_id=run_id,
                paquete=_paquete(),
                entorno={"TEST_MODO": "dormir"},
                duracion_s=60,
            )
        assert ejecutor.en_marcha == 3
        await ejecutor.detener_todo()
        return ejecutor

    ejecutor = asyncio.run(caso())
    assert ejecutor.en_marcha == 0


def test_se_usa_el_python_del_producto_por_defecto(tmp_path):
    assert _ejecutor(tmp_path)._python == sys.executable
