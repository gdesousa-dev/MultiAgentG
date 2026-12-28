"""El cableado de la puerta de ejecución, sin el vendor.

Lo que hace falta del servidor vendido se prueba en `test_vendor_confirmacion.py`
(proceso aparte). Aquí: las confirmaciones pendientes, la lectura de la
configuración —que ante un fichero roto lo deniega todo— y el
error que sale por el socket.
"""

import json
from pathlib import Path

import pytest

from multiagentg.application.command_gate import Accion, decidir_comando
from multiagentg.application.gate_rutas import RUTAS_DE_PROCESO
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla
from multiagentg.infrastructure.agent_server.gate_ejecucion import (
    ORIGEN_HOOK,
    ORIGEN_MCP,
    Confirmaciones,
    EjecucionNoAutorizada,
    autorizar_comando,
    leer_contexto,
)


class _Reloj:
    def __init__(self):
        self.ahora = 1000.0

    def __call__(self):
        return self.ahora


def _confirmaciones(**kwargs):
    reloj = _Reloj()
    return Confirmaciones(reloj=reloj, **kwargs), reloj


def test_pedir_dos_veces_lo_mismo_da_el_mismo_id():
    confirmaciones, _ = _confirmaciones()
    primera = confirmaciones.pedir("touch x", "/tmp")
    assert confirmaciones.pedir("touch x", "/tmp") == primera
    assert confirmaciones.pedir("touch x", "/otro") != primera
    assert confirmaciones.pedir("touch y", "/tmp") != primera


def test_sin_aprobar_no_se_consume():
    confirmaciones, _ = _confirmaciones()
    confirmaciones.pedir("touch x", "/tmp")
    assert confirmaciones.consumir("touch x", "/tmp") is False


def test_aprobar_un_id_inventado_es_false():
    confirmaciones, _ = _confirmaciones()
    assert confirmaciones.aprobar("inventado") is False


def test_aprobada_se_consume_una_sola_vez_y_solo_para_ese_comando_y_cwd():
    confirmaciones, _ = _confirmaciones()
    clave = confirmaciones.pedir("touch x", "/tmp")
    assert confirmaciones.aprobar(clave) is True
    assert confirmaciones.consumir("touch y", "/tmp") is False
    assert confirmaciones.consumir("touch x", "/otro") is False
    assert confirmaciones.consumir("touch x", "/tmp") is True
    assert confirmaciones.consumir("touch x", "/tmp") is False
    assert confirmaciones.aprobar(clave) is False


def test_tras_consumirse_pedir_de_nuevo_da_un_id_nuevo():
    confirmaciones, _ = _confirmaciones()
    clave = confirmaciones.pedir("touch x", "/tmp")
    confirmaciones.aprobar(clave)
    confirmaciones.consumir("touch x", "/tmp")
    assert confirmaciones.pedir("touch x", "/tmp") != clave


def test_una_aprobada_que_no_se_usa_no_se_reaprovecha_para_otra_peticion_pendiente():
    confirmaciones, _ = _confirmaciones()
    clave = confirmaciones.pedir("touch x", "/tmp")
    confirmaciones.aprobar(clave)
    assert confirmaciones.pedir("touch x", "/tmp") != clave


def test_caduca_sin_aprobar_y_aprobada_sin_usar():
    confirmaciones, reloj = _confirmaciones(caducidad_s=60)
    sin_aprobar = confirmaciones.pedir("touch x", "/tmp")
    aprobada = confirmaciones.pedir("touch y", "/tmp")
    confirmaciones.aprobar(aprobada)
    reloj.ahora += 61
    assert confirmaciones.aprobar(sin_aprobar) is False
    assert confirmaciones.consumir("touch y", "/tmp") is False


def test_aprobar_renueva_la_caducidad():
    confirmaciones, reloj = _confirmaciones(caducidad_s=60)
    clave = confirmaciones.pedir("touch x", "/tmp")
    reloj.ahora += 50
    confirmaciones.aprobar(clave)
    reloj.ahora += 50
    assert confirmaciones.consumir("touch x", "/tmp") is True


def test_el_numero_de_pendientes_esta_acotado():
    confirmaciones, _ = _confirmaciones(maximo=3)
    claves = [confirmaciones.pedir(f"touch {n}", "/tmp") for n in range(5)]
    assert confirmaciones.aprobar(claves[0]) is False
    assert confirmaciones.aprobar(claves[-1]) is True


# La bandeja única de confirmaciones pendientes (P-044): un sitio donde todas
# las superficies dejan la suya, con su origen, y desde donde se resuelve.


def test_la_bandeja_guarda_el_origen_la_operacion_el_contexto_y_la_huella():
    confirmaciones, _ = _confirmaciones()
    clave = confirmaciones.pedir(
        "touch x",
        "/tmp",
        origen=ORIGEN_MCP,
        contexto="/tmp",
        huella="huella",
        detalle={"riesgo": "UNKNOWN"},
    )
    pendiente = confirmaciones.pendientes()[0]
    assert pendiente["id"] == clave
    assert pendiente["origen"] == "mcp"
    assert pendiente["operacion"] == "touch x"
    assert pendiente["contexto"] == "/tmp"
    assert pendiente["huella"] == "huella"
    assert pendiente["riesgo"] == "UNKNOWN"
    assert pendiente["confirmar"]["ruta"] == f"/api/confirmaciones/{clave}"
    assert pendiente["denegar"]["ruta"] == f"/api/confirmaciones/{clave}/denegar"


def test_la_bandeja_no_enseña_las_que_ya_estan_aprobadas():
    confirmaciones, _ = _confirmaciones()
    clave = confirmaciones.pedir("touch x", "/tmp", origen=ORIGEN_HOOK)
    confirmaciones.aprobar(clave)
    assert confirmaciones.pendientes() == []


def test_la_bandeja_enseña_el_plazo_y_saca_la_que_caduca():
    confirmaciones, reloj = _confirmaciones(caducidad_s=60)
    confirmaciones.pedir("touch x", "/tmp")
    assert confirmaciones.pendientes()[0]["caduca_en_s"] == 60
    reloj.ahora += 61
    assert confirmaciones.pendientes() == []


def test_la_bandeja_respeta_el_tope_de_pendientes():
    confirmaciones, _ = _confirmaciones(maximo=3)
    for n in range(5):
        confirmaciones.pedir(f"touch {n}", "/tmp")
    assert len(confirmaciones.pendientes()) == 3


def test_denegar_quita_la_pendiente_y_no_impide_volver_a_pedir():
    confirmaciones, _ = _confirmaciones()
    clave = confirmaciones.pedir("touch x", "/tmp")
    assert confirmaciones.rechazar(clave) is True
    assert confirmaciones.pendientes() == []
    assert confirmaciones.rechazar(clave) is False
    assert confirmaciones.consumir("touch x", "/tmp") is False
    # No se recuerda la negativa: la siguiente vez se pide otra vez, con otro id.
    assert confirmaciones.pedir("touch x", "/tmp") != clave


def test_la_aprobacion_de_una_operacion_no_vale_para_otros_argumentos():
    confirmaciones, _ = _confirmaciones()
    operacion = confirmaciones.pedir_operacion(
        "huella-1", etiqueta="pre_message", contexto="conv-1"
    )
    pendiente = confirmaciones.pendientes()[0]
    assert pendiente["origen"] == "mensaje"
    assert pendiente["operacion"] == "pre_message"
    assert pendiente["contexto"] == "conv-1"
    assert pendiente["huella"] == "huella-1"
    assert confirmaciones.aprobar(operacion) is True
    assert confirmaciones.consumir_operacion("huella-1") is True
    # La misma operación con otros argumentos tiene otra huella: hace falta otra.
    assert confirmaciones.consumir_operacion("huella-2") is False


def test_autorizar_comando_deja_su_origen_y_su_huella_en_la_bandeja(estado):
    confirmaciones, _ = _confirmaciones()
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("touch x", "/tmp", confirmaciones)
    pendiente = confirmaciones.pendientes()[0]
    assert pendiente["origen"] == "bash"
    assert pendiente["huella"] == error.value.detalle["huella"]
    assert pendiente["huella"]


# Configuración: prefs.toml, permisos.toml y hooks.toml del directorio de estado.


@pytest.fixture
def estado(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def test_sin_ficheros_rigen_los_valores_por_defecto_del_producto(estado):
    contexto = leer_contexto()
    assert contexto.agente is AgentMode.BUILD
    assert contexto.permiso is PermissionMode.PREGUNTAR
    assert contexto.reglas == REGLAS_DEFECTO
    assert contexto.pre_tool == "allow"


def test_se_lee_lo_que_dice_la_configuracion(estado):
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "plan"\npermission = "bypass"\n', encoding="utf-8"
    )
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "make *"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    (estado / "hooks.toml").write_text('pre_tool = "deny"\n', encoding="utf-8")
    contexto = leer_contexto()
    assert contexto.agente is AgentMode.PLAN
    assert contexto.permiso is PermissionMode.BYPASS
    assert contexto.reglas == (Regla("bash", "make *", "deny"),)
    assert contexto.pre_tool == "deny"


def test_a_corrupt_configuration_denies_everything(estado):
    (estado / "prefs.toml").write_text("esto no es [toml", encoding="utf-8")
    (estado / "permisos.toml").write_text("esto no es [toml", encoding="utf-8")
    (estado / "hooks.toml").write_text("esto no es [toml", encoding="utf-8")
    contexto = leer_contexto()
    assert "prefs.toml" in (contexto.configuracion_ilegible or "")
    decision = decidir_comando("ls", contexto)
    assert decision.accion is Accion.DENEGAR


def test_un_modo_inexistente_a_mano_no_abre_la_puerta(estado):
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "turbo"\npermission = "todo-vale"\n', encoding="utf-8"
    )
    contexto = leer_contexto()
    assert contexto.permiso is PermissionMode.PREGUNTAR


# autorizar_comando


def test_autorizar_con_preguntar_lanza_409_y_no_deja_pasar(estado):
    confirmaciones, _ = _confirmaciones()
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("touch x", "/tmp", confirmaciones)
    assert error.value.status_code == 409
    detalle = error.value.detalle
    assert detalle["error"] == "requiere_confirmacion"
    assert (
        detalle["confirmar"]["ruta"] == f"/api/confirmaciones/{detalle['confirmacion']}"
    )
    # Por el socket el error llega como texto: tiene que ser el JSON entero.
    assert json.loads(str(error.value)) == detalle


def test_autorizar_tras_aprobar_deja_pasar_una_vez(estado):
    confirmaciones, _ = _confirmaciones()
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("touch x", "/tmp", confirmaciones)
    confirmaciones.aprobar(error.value.detalle["confirmacion"])
    autorizar_comando("touch x", "/tmp", confirmaciones)
    with pytest.raises(EjecucionNoAutorizada):
        autorizar_comando("touch x", "/tmp", confirmaciones)


def test_autorizar_deniega_con_403_y_la_confirmacion_no_lo_salva(estado):
    confirmaciones, _ = _confirmaciones()
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("rm x", "/tmp", confirmaciones)
    assert error.value.status_code == 403
    assert error.value.detalle["error"] == "comando_denegado"


def test_autorizar_con_bypass_no_pregunta(estado):
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    autorizar_comando("touch x", "/tmp", _confirmaciones()[0])


# El `.env` del estado lleva el token: la puerta lo protege pase lo que pase (P-041)


def test_el_contexto_protege_el_env_del_estado_y_sabe_nombrar_el_hogar(
    estado, monkeypatch
):
    monkeypatch.delenv("OH_PERSISTENCE_DIR", raising=False)
    contexto = leer_contexto()
    assert contexto.rutas_protegidas == (
        str(estado / ".env"),
        str(estado / "prefs.toml"),
        str(estado / "agente" / "settings.json"),
        str(estado / "permisos.toml"),
        *RUTAS_DE_PROCESO,
    )
    variables = dict(contexto.variables)
    assert variables["MULTIAGENTG_HOME"] == str(estado)
    assert variables["HOME"] == str(Path.home())
    assert variables["USERPROFILE"] == str(Path.home())


@pytest.mark.parametrize(
    "comando",
    [
        "cat /proc/self/environ",
        "cat /proc/1234/cmdline",
        "strings /proc/self/mem",
        "cat /proc/*/environ",
    ],
)
def test_autorizar_niega_el_entorno_y_la_linea_de_ordenes_del_servidor(estado, comando):
    # P-075: `cat /proc/<pid>/environ` devolvía `MAG_AUTH_TOKEN` incluso en bypass.
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando(comando, str(estado), _confirmaciones()[0])
    assert error.value.status_code == 403
    assert error.value.detalle["error"] == "comando_denegado"
    assert "protegida" in error.value.detalle["motivo"]
    # Lo que no es una ruta protegida ya no pasa sin más si cae fuera del
    # proyecto: la frontera externa lo pregunta (B-12).
    with pytest.raises(EjecucionNoAutorizada) as cpuinfo:
        autorizar_comando("cat /proc/cpuinfo", str(estado), _confirmaciones()[0])
    assert cpuinfo.value.status_code == 409
    assert "fuera del proyecto" in cpuinfo.value.detalle["motivo"]


def test_quitar_la_regla_read_del_env_no_abre_el_del_estado(estado):
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "read"\npatron = "*"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    autorizar_comando(f"cat {estado}/trabajo/.env", str(estado), _confirmaciones()[0])
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando(f"cat {estado}/.env", str(estado), _confirmaciones()[0])
    assert error.value.status_code == 403
    assert error.value.detalle["error"] == "comando_denegado"
    assert "protegida" in error.value.detalle["motivo"]


def test_autorizar_usa_el_cwd_para_las_rutas_relativas(estado):
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "read"\npatron = "*"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    confirmaciones = _confirmaciones()[0]
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("cat ../.env", str(estado / "workspace"), confirmaciones)
    assert error.value.status_code == 403
    # Un `..` desde otro directorio ya no cae en el `.env` del estado, pero SÍ
    # sale del proyecto: la familia `external_directory` lo pregunta (B-12).
    with pytest.raises(EjecucionNoAutorizada) as fuera:
        autorizar_comando("cat ../.env", str(estado.parent / "otro"), confirmaciones)
    assert fuera.value.status_code == 409
    assert "fuera del proyecto" in fuera.value.detalle["motivo"]
    # Sin directorio de trabajo no hay proyecto que comparar: como antes.
    autorizar_comando("cat ../.env", "", confirmaciones)


# A verb written as a path is the program the caller wrote, not the system binary
# of that name, so the classification keeps the command as written (PC-07).


@pytest.mark.parametrize(
    "comando",
    ["./cat /etc/hostname", "../cat /etc/hostname", "/bin/cat /etc/hostname"],
    ids=["ruta-relativa", "subiendo-un-directorio", "ruta-absoluta"],
)
def test_a_verb_written_as_a_path_is_not_the_binary_of_that_name(estado, comando):
    """PC-07: `./cat` is judged as `./cat`, never as the system `cat`.

    Resolving the verb to its basename made the whole read-only list reach any
    command the caller wrote as a path, so the gate judged `./cat` as the
    system binary it may not be. Now the classification keeps the command as
    written: a path-qualified verb is whatever the caller put at that path, and
    the risk comes back UNKNOWN — the safe answer, which asks.
    """
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando(comando, str(estado), _confirmaciones()[0])
    assert error.value.detalle["riesgo"] == "UNKNOWN"
    # The same verb written by name is still LOW: only the path form changes.
    with pytest.raises(EjecucionNoAutorizada) as by_name:
        autorizar_comando("cat /etc/hostname", str(estado), _confirmaciones()[0])
    assert by_name.value.detalle["riesgo"] == "LOW"


def test_the_plan_mode_does_not_run_a_safe_verb_written_as_a_path(estado):
    """PC-07: in plan mode the path-written verb is denied, not run.

    `plan` lets through only what can be sworn to be read-only, so the
    difference is the gate answering 403 instead of letting the caller's own
    program run with the session's privileges.
    """
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "plan"\npermission = "bypass"\n', encoding="utf-8"
    )
    confirmaciones = _confirmaciones()[0]
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("./cat /etc/hostname", str(estado), confirmaciones)
    assert error.value.status_code == 403
    assert "propone, no ejecuta" in error.value.detalle["motivo"]
    # Written by name it is still read-only, but it leaves the project: the
    # external boundary asks before anything is read (B-12), and plan mode
    # keeps its own denial for what it cannot swear is read-only.
    with pytest.raises(EjecucionNoAutorizada) as por_nombre:
        autorizar_comando("cat /etc/hostname", str(estado), confirmaciones)
    assert por_nombre.value.status_code == 409
    assert "fuera del proyecto" in por_nombre.value.detalle["motivo"]


def test_a_rule_naming_the_binary_does_not_cover_the_path_written_verb(estado):
    """PC-07: `bash cat *` allow does not dispense `./cat`.

    A rule names the program of that name. A verb written as a path is not that
    program, so the rule does not match it and the command asks for
    confirmation instead of being dispensed by a `cat` the caller never wrote.
    """
    (estado / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "bash"\npatron = "cat *"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "preguntar"\n', encoding="utf-8"
    )
    confirmaciones = _confirmaciones()[0]
    # Inside the project the rule dispenses it, as always.
    autorizar_comando("cat notas.txt", str(estado), confirmaciones)
    with pytest.raises(EjecucionNoAutorizada) as error:
        autorizar_comando("./cat /etc/hostname", str(estado), confirmaciones)
    assert error.value.detalle["riesgo"] == "UNKNOWN"
    assert "bash cat *" not in error.value.detalle["motivo"]
    # Outside the project the same rule does NOT dispense it: the boundary
    # asks before anything is read (B-12).
    with pytest.raises(EjecucionNoAutorizada) as fuera:
        autorizar_comando("cat /etc/hostname", str(estado), confirmaciones)
    assert fuera.value.status_code == 409
    assert "fuera del proyecto" in fuera.value.detalle["motivo"]
