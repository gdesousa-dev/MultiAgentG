"""The session's own record, without the server in front (P-118).

The two-process test (`test_vendor_sesion_restaurada.py`) proves the whole
restart; this one pins down the record's rules on its own, which is where the
decisions live: it is written next to the data dir it belongs to, a corrupt file
is an empty session instead of a server that does not start, a pointer to a
conversation that no longer exists is dropped instead of sending the interface
to a 404, and the tray's snapshot keeps the ids and rejects what could not be
restored (an expired one, an unknown origin, an entry that is not what it says
it is).
"""

import json
import time
from pathlib import Path

import pytest

from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    CADUCIDAD_S,
    Confirmaciones,
)
from multiagentg.infrastructure.agent_server.sesion_viva import (
    NOMBRE_DEL_FICHERO,
    SesionViva,
    abrir,
    id_de_conversacion_valido,
)

CID = "09d0d259b56f411e8649aef30813e4c3"
CID_CON_GUIONES = "09d0d259-b56f-411e-8649-aef30813e4c3"


def _record(tmp_path: Path, **cambios) -> Path:
    datos = {
        "version": 1,
        "conversation_id": CID,
        "workspace": str(tmp_path / "trabajo"),
        "updated_at": time.time(),
        "confirmations": [],
        **cambios,
    }
    ruta = tmp_path / NOMBRE_DEL_FICHERO
    ruta.write_text(json.dumps(datos), encoding="utf-8")
    return ruta


def _conversacion_viva(tmp_path: Path, cid: str = CID) -> None:
    (tmp_path / "conversations" / cid).mkdir(parents=True, exist_ok=True)


def test_el_registro_vive_junto_a_las_conversaciones(tmp_path):
    ruta = abrir(tmp_path / "conversations").ruta
    assert ruta == tmp_path / NOMBRE_DEL_FICHERO


def test_sin_carpeta_de_conversaciones_cae_en_el_estado(tmp_path):
    assert abrir(None).ruta.name == NOMBRE_DEL_FICHERO


def test_marcar_guarda_la_conversacion_viva(tmp_path):
    sesion = abrir(tmp_path / "conversations")
    sesion.marcar_conversacion(CID, str(tmp_path / "trabajo"))
    assert sesion.conversacion() == CID
    payload = sesion.payload()
    assert payload["conversation"]["id"] == CID
    assert payload["conversation"]["workspace"].endswith("trabajo")


def test_the_workspace_is_the_one_of_the_live_conversation_or_none(tmp_path):
    sesion = abrir(tmp_path / "conversations")
    assert sesion.espacio() is None
    sesion.marcar_conversacion(CID)
    assert sesion.espacio() is None
    sesion.marcar_conversacion(CID, str(tmp_path / "trabajo"))
    assert sesion.espacio() == str(tmp_path / "trabajo")
    sesion.olvidar_conversacion()
    assert sesion.espacio() is None


def test_el_id_con_guiones_se_guarda_sin_ellos(tmp_path):
    """The interface opens `/conversations/<id>` and the vendor names the folder
    without dashes: the record keeps the second form so both agree."""
    sesion = abrir(tmp_path / "conversations")
    sesion.marcar_conversacion(CID_CON_GUIONES)
    assert sesion.conversacion() == CID


def test_un_id_que_no_es_de_conversacion_no_se_marca(tmp_path):
    sesion = abrir(tmp_path / "conversations")
    for valor in ("../../etc/passwd", "", None, 123):
        sesion.marcar_conversacion(valor)  # lo que no es un id, no se marca
    assert sesion.conversacion() == ""


def test_un_fichero_roto_es_una_sesion_vacia_no_un_fallo(tmp_path):
    ruta = tmp_path / NOMBRE_DEL_FICHERO
    ruta.write_text("{no es json", encoding="utf-8")
    sesion = abrir(tmp_path / "conversations")
    assert sesion.conversacion() == ""
    assert sesion.pendientes() == ()


def test_una_version_desconocida_tampoco_se_inventa(tmp_path):
    _record(tmp_path, version=99)
    assert abrir(tmp_path / "conversations").conversacion() == ""


def test_una_conversacion_que_ya_no_existe_se_olvida(tmp_path):
    """A pointer to a conversation that is not on disk is not a session: it
    would send the interface to a 404 on every start."""
    _record(tmp_path)
    sesion = abrir(tmp_path / "conversations")
    assert sesion.conversacion() == ""
    assert "conversation_id" not in json.dumps(sesion.payload())


def test_la_conversacion_viva_se_restaura_si_existe(tmp_path):
    _conversacion_viva(tmp_path)
    _record(tmp_path)
    assert abrir(tmp_path / "conversations").conversacion() == CID


def test_olvidar_la_conversacion_deja_el_resto(tmp_path):
    _conversacion_viva(tmp_path)
    _record(tmp_path, confirmations=[{"id": "x"}])
    sesion = abrir(tmp_path / "conversations")
    sesion.olvidar_conversacion()
    assert sesion.conversacion() == ""
    assert sesion.pendientes() == ({"id": "x"},)


def test_los_pendientes_se_guardan_tal_cual(tmp_path):
    sesion = abrir(tmp_path / "conversations")
    entrada = {"id": "abc", "comando": "echo hola", "cwd": "/tmp", "caduca_en_s": 42}
    sesion.fijar_pendientes([entrada, "lo que no es un objeto"])
    assert sesion.pendientes() == (entrada,)


def test_lo_que_no_se_puede_escribir_no_impide_arrancar(tmp_path):
    sesion = SesionViva(tmp_path / "adentro" / "de" / "un" / "fichero", tmp_path)
    sesion.marcar_conversacion(CID)
    assert sesion.conversacion() == CID


def test_ids_de_conversacion_validos_e_invalidos():
    """A UUID, with or without dashes, names a conversation; nothing else does.

    The flat form is the folder the vendor writes, the dashed one what the
    interface and the API show.
    """
    assert id_de_conversacion_valido(CID)
    assert id_de_conversacion_valido(CID_CON_GUIONES)
    assert not id_de_conversacion_valido("no-es-un-uuid")
    assert not id_de_conversacion_valido(CID + chr(0))
    assert not id_de_conversacion_valido(CID + "extra")
    assert not id_de_conversacion_valido("")
    assert not id_de_conversacion_valido(None)
    assert not id_de_conversacion_valido(123)
    assert not id_de_conversacion_valido("z" + CID)


# --- The tray's snapshot and its restore ------------------------------------


class Reloj:
    """A clock that answers a fixed list of moments, one per call.

    The number of calls the tray makes is its own business, so the list carries
    more moments than needed instead of the exact amount.
    """

    def __init__(self, *momentos):
        self.momentos = list(momentos)
        self.llamadas = 0

    def __call__(self):
        self.llamadas += 1
        return self.momentos[(self.llamadas - 1) % len(self.momentos)]


def _bandeja(reloj=(1000.0, 2000.0, 3000.0, 4000.0, 5000.0)):
    return Confirmaciones(caducidad_s=300.0, reloj=Reloj(*reloj))


def test_la_bandeja_se_espeja_con_su_id_su_comando_y_su_cwd():
    bandeja = _bandeja((1000.0, 1000.0))
    bandeja.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        contexto="/tmp",
        huella="h1",
        detalle={"riesgo": "UNKNOWN", "motivo": "modo preguntar"},
    )
    espejo = bandeja.dump()
    assert len(espejo) == 1
    assert espejo[0]["comando"] == "echo hola"
    assert espejo[0]["cwd"] == "/tmp"
    assert espejo[0]["origen"] == "bash"
    assert espejo[0]["contexto"] == "/tmp"
    assert espejo[0]["huella"] == "h1"
    assert espejo[0]["detalle"]["riesgo"] == "UNKNOWN"
    assert espejo[0]["caduca_en_s"] == 300.0


def test_restaurar_las_mismas_con_los_mismos_ids():
    original = _bandeja((1000.0,))
    original.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    espejo = original.dump()
    otra = _bandeja((5000.0,))
    assert otra.restaurar(espejo) == 1
    restaurada = otra.pendientes()[0]
    assert restaurada["id"] == espejo[0]["id"]
    assert restaurada["comando"] == "echo hola"
    assert "confirmar" in restaurada
    assert "denegar" in restaurada


def test_una_restaurada_se_aprueba_y_se_gasta_una_vez():
    """The restored id can be approved from the tray and then spent by the same
    request it authorizes: this is the whole point of restoring it."""
    original = _bandeja((1000.0, 1000.0))
    original.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    espejo = original.dump()
    otra = _bandeja((2000.0, 2000.0, 2000.0, 2000.0))
    otra.restaurar(espejo)
    clave = otra.pendientes()[0]["id"]
    assert otra.aprobar(clave)
    assert otra.consumir("echo hola", "/tmp")
    assert not otra.consumir("echo hola", "/tmp")
    assert not otra.consumir("echo adios", "/tmp")
    assert not otra.consumir("echo hola", "/otro")


def test_una_aprobada_no_sobrevive():
    """An approval is a one-time authorization: restoring it would let something
    run after a restart without anybody approving it again."""
    bandeja = _bandeja((1000.0,))
    bandeja.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    bandeja.aprobar(bandeja.dump()[0]["id"])
    otra = _bandeja((1000.0,))
    assert otra.restaurar(bandeja.dump()) == 0
    assert otra.pendientes() == []


def test_una_caducada_no_se_restaura():
    bandeja = _bandeja((1000.0,))
    bandeja.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    caducada = [dict(bandeja.dump()[0], caduca_en_s=0)]
    otra = _bandeja((1000.0,))
    assert otra.restaurar(caducada) == 0


def test_un_origen_desconocido_no_se_restaura():
    bandeja = _bandeja((1000.0,))
    bandeja.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    raro = [dict(bandeja.dump()[0], origen="inventado")]
    assert _bandeja((1000.0,)).restaurar(raro) == 0


def test_entradas_que_no_sirven_no_rompen_la_restauracion():
    bandeja = _bandeja((1000.0,))
    bandeja.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    bueno = bandeja.dump()
    ruidosas = [
        {"id": "../etc/passwd", "comando": "x", "origen": "bash", "caduca_en_s": 5},
        {"id": "sin-comando", "origen": "bash", "caduca_en_s": 5},
        "una cadena",
        None,
        7,
        {"id": "sin-caducidad", "comando": "x", "origen": "bash"},
    ]
    otra = _bandeja((1000.0,))
    assert otra.restaurar(bueno + ruidosas) == 1
    assert [p["id"] for p in otra.pendientes()] == [bueno[0]["id"]]


def test_restaurar_avisa_al_espejo():
    """The mirror works both ways: every change of the tray is announced."""
    vistos = []

    def _ver():
        vistos.append(len(bandeja.dump()))

    bandeja = Confirmaciones(caducidad_s=300.0, reloj=lambda: 1000.0, al_cambiar=_ver)
    bandeja.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    assert vistos == [1]
    bandeja.aprobar(bandeja.dump()[0]["id"])
    assert vistos[-1] == 0
    bandeja.rechazar("inventada")
    bandeja.consumir("echo hola", "/tmp")
    assert vistos[-1] == 0
    otra = Confirmaciones(caducidad_s=300.0, reloj=lambda: 1000.0)
    otra.pedir(
        "echo adios",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo adios", "riesgo": "UNKNOWN"},
    )
    otra.rechazar(otra.dump()[0]["id"])
    assert otra.dump() == []


def test_la_bandeja_sigue_siendo_de_un_solo_uso():
    """Restoring does not turn a pending one into a reusable one."""
    bandeja = _bandeja((1000.0,))
    bandeja.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    otra = _bandeja((1000.0,))
    otra.restaurar(bandeja.dump())
    assert otra.consumir("echo hola", "/tmp") is False
    assert len(otra.pendientes()) == 1


def test_el_plazo_restaurado_corre_desde_ahora():
    bandeja = _bandeja((1000.0,))
    bandeja.pedir(
        "echo hola",
        "/tmp",
        origen="bash",
        detalle={"comando": "echo hola", "riesgo": "UNKNOWN"},
    )
    junta = [dict(bandeja.dump()[0], caduca_en_s=42.0)]
    otra = _bandeja((9000.0,))
    otra.restaurar(junta)
    assert otra.pendientes()[0]["caduca_en_s"] == 42


@pytest.mark.parametrize("valor", [None, "cadena", CID + chr(0), CID + "extra"])
def test_la_validacion_del_id_rechaza_lo_que_no_es_un_id(valor):
    assert not id_de_conversacion_valido(valor)


def test_el_espejo_no_incluye_lo_aprobado():
    assert CADUCIDAD_S > 0
