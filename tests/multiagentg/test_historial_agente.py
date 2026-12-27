"""Deshacer y rehacer de lo que la puerta autorizó, sin el vendor (P-114).

El seam real es `Agent._execute_action_event` del vendor, el mismo que envuelve
el formato (P-116). Aquí, con un agente de mentira que solo escribe un fichero y
un estado de conversación falso con lo que el módulo toca (`agent_state`,
`blocked_actions`, el espacio de trabajo), se comprueba el reparto: qué deja
paso (la escritura que pasa la puerta), qué no (la denegada, la que no cambia
nada), y que un deshacer devuelve el fichero con la conversación reflejándolo y
un rehacer lo reaplica, sin estados fantasma y sin perder nada en silencio.
"""

import subprocess
import threading
import time
import types
from pathlib import Path

import pytest

from multiagentg.infrastructure import ops_historial as ops
from multiagentg.infrastructure.agent_server import historial_agente
from tests.multiagentg.plazos import PLAZO_HOLGADO_S


def _repo(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("v1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True
    )
    return tmp_path


class _EstadoFalso:
    """El estado de la conversación: lo que el historial lee y escribe."""

    def __init__(self, conversacion, repo):
        self.id = conversacion
        self.agent_state = {}
        self.blocked_actions = {}
        self.workspace = types.SimpleNamespace(working_dir=str(repo))
        self.guardados = 0
        # Reentrante por hilo, como el del vendor.
        self._cerrojo = threading.RLock()

    def acquire(self, blocking=True):
        return self._cerrojo.acquire(blocking)

    def release(self):
        self._cerrojo.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *excinfo):
        # El estado real persiste al salir del `with`: aquí se cuenta.
        self.guardados += 1
        self.release()
        return None


def _conversacion(estado):
    return types.SimpleNamespace(state=estado)


def _agente(contenido="edit del agente\n", original_escribe=True):
    """Un agente de mentira: escribe el contenido en la ruta de la acción."""

    class Agente:
        def _execute_action_event(self, conversation, action_event):
            ruta = getattr(action_event.action, "path", None)
            if original_escribe and ruta is not None:
                Path(ruta).write_text(contenido, encoding="utf-8")
            return [("obs", getattr(action_event, "tool_name", ""))]

    return Agente


def _escritura(path, comando="create", accion="act-1"):
    return types.SimpleNamespace(
        id=accion,
        tool_name="file_editor",
        action=types.SimpleNamespace(path=str(path), command=comando),
    )


def _paso(indice, pre="sha-pre", post="sha-post"):
    return {
        "id": f"paso-{indice}",
        "etiqueta": f"file_editor a{indice}.txt",
        "rutas": [f"a{indice}.txt"],
        "pre": pre,
        "post": post,
        "estado": historial_agente.HECHO,
        "ts": 1.0 * indice,
    }


# --- El registro, sin git ni vendor ------------------------------------------


def test_registro_vacio_no_tiene_nada_que_deshacer_ni_que_rehacer():
    hist = historial_agente.HistorialDePasos.de_registro({})
    with pytest.raises(historial_agente.SinNadaQueDeshacer):
        hist.paso_para_deshacer()
    with pytest.raises(historial_agente.SinNadaQueRehacer):
        hist.paso_para_rehacer()


def test_abrir_avanza_el_puntero_y_cerrar_fija_el_post():
    hist = historial_agente.HistorialDePasos()
    hist.abrir({**_paso(1), "estado": historial_agente.EN_CURSO, "post": ""})
    assert hist.punto == 1
    hist.cerrar("paso-1", "sha-post")
    assert hist.pasos[0]["estado"] == historial_agente.HECHO
    assert hist.pasos[0]["post"] == "sha-post"


def test_deshacer_y_rehacer_mueven_el_puntero_sin_estados_fantasma():
    hist = historial_agente.HistorialDePasos()
    hist.abrir(_paso(1))
    hist.abrir(_paso(2))
    assert hist.paso_para_deshacer()["id"] == "paso-2"
    hist.marcar_deshecho("paso-2")
    assert hist.punto == 1
    assert hist.paso_para_rehacer()["id"] == "paso-2"
    hist.marcar_hecho("paso-2")
    assert hist.punto == 2
    with pytest.raises(historial_agente.SinNadaQueRehacer):
        hist.paso_para_rehacer()
    hist.marcar_deshecho("paso-2")
    hist.marcar_deshecho("paso-1")
    assert hist.punto == 0
    with pytest.raises(historial_agente.SinNadaQueDeshacer):
        hist.paso_para_deshacer()


def test_marcar_sin_el_paso_justo_no_mueve_el_puntero():
    """El puntero solo se mueve con un paso real: nunca a un punto que no existe."""
    hist = historial_agente.HistorialDePasos()
    hist.abrir(_paso(1))
    hist.marcar_deshecho("paso-1")
    hist.marcar_deshecho("paso-1")
    hist.marcar_hecho("paso-inexistente")
    assert hist.punto == 0


def test_una_escritura_nueva_invalida_lo_deshecho_y_lo_dice():
    hist = historial_agente.HistorialDePasos()
    hist.abrir(_paso(1))
    hist.marcar_deshecho("paso-1")
    hist.abrir(_paso(2))
    assert [p["estado"] for p in hist.pasos] == [historial_agente.HECHO]
    assert [p["id"] for p in hist.descartados] == ["paso-1"]
    assert hist.descartados[0]["estado"] == historial_agente.DESCARTADO
    assert hist.descartados[0]["motivo"]


def test_el_limite_se_dice_y_no_pierde_nada_en_silencio():
    hist = historial_agente.HistorialDePasos()
    for indice in range(historial_agente.MAX_PASOS + 1):
        hist.abrir(_paso(indice))
    assert len(hist.pasos) == historial_agente.MAX_PASOS
    assert hist.punto == historial_agente.MAX_PASOS
    descartado = hist.descartados[-1]
    assert descartado["id"] == "paso-0"
    assert descartado["estado"] == historial_agente.DESCARTADO
    assert str(historial_agente.MAX_PASOS) in descartado["motivo"]
    # Deshechos todos los que quedan, el más antiguo ya no está: la frontera se
    # dice, y lo que el límite retiró queda visible con su motivo.
    for _vuelta in range(historial_agente.MAX_PASOS):
        paso = hist.paso_para_deshacer()
        hist.marcar_deshecho(paso["id"])
    with pytest.raises(historial_agente.SinNadaQueDeshacer):
        hist.paso_para_deshacer()
    assert hist.payload()["descartados"][-1]["id"] == "paso-0"
    assert hist.payload()["limite"] == historial_agente.MAX_PASOS


def test_un_paso_a_medias_no_es_un_punto_del_historial():
    registro = {
        "pasos": [
            _paso(1),
            {**_paso(2), "estado": historial_agente.EN_CURSO, "post": ""},
        ],
        "punto": 2,
    }
    hist = historial_agente.HistorialDePasos.de_registro(registro)
    assert [p["id"] for p in hist.pasos] == ["paso-1"]
    assert hist.punto == 1


def test_el_registro_sobrevive_al_ida_y_vuelta():
    hist = historial_agente.HistorialDePasos()
    hist.abrir(_paso(1))
    hist.abrir(_paso(2))
    hist.marcar_deshecho("paso-2")
    vuelta = historial_agente.HistorialDePasos.de_registro(hist.como_registro())
    assert vuelta.payload() == hist.payload()


def test_changing_a_history_leaves_the_record_it_was_read_from_alone():
    """The state compares the new record with the old one to decide if it saves.

    A step changed in place changes both, and the comparison sees nothing new.
    """
    registro = {"pasos": [_paso(1)], "punto": 1, "descartados": []}
    hist = historial_agente.HistorialDePasos.de_registro(registro)

    hist.marcar_deshecho("paso-1")

    assert registro["pasos"] == [_paso(1)]
    assert hist.pasos[0]["estado"] == historial_agente.DESHECHO


def test_un_registro_roto_no_inventa_un_historial():
    hist = historial_agente.HistorialDePasos.de_registro({"pasos": "no es una lista"})
    assert hist.pasos == []
    assert hist.punto == 0


# --- El seam, con el agente de mentira ---------------------------------------


def test_una_escritura_deja_paso_con_antes_y_despues(tmp_path):
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-escritura", repo)
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)

    clase()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))

    registro = estado.agent_state[historial_agente.CLAVE]
    assert len(registro["pasos"]) == 1
    paso = registro["pasos"][0]
    assert paso["pre"] == ""  # el árbol estaba limpio: antes era HEAD
    assert paso["post"]  # y después quedó la escritura del agente
    assert paso["estado"] == historial_agente.HECHO
    assert paso["rutas"] == [str(repo / "a.txt")]
    assert (repo / "a.txt").read_text(encoding="utf-8") == "edit del agente\n"


def test_deshacer_devuelve_el_fichero_y_la_conversacion_lo_refleja(tmp_path):
    """La verificación de P-114: un deshacer devuelve el fichero editado."""
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-deshacer", repo)
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)
    clase()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))

    resultado = historial_agente._operar(estado, str(repo), "deshacer")

    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1\n"
    assert resultado.sentido == "deshacer"
    registro = estado.agent_state[historial_agente.CLAVE]
    assert registro["pasos"][0]["estado"] == historial_agente.DESHECHO
    assert registro["punto"] == 0
    assert estado.guardados >= 1
    respuesta = resultado.respuesta()
    assert respuesta["punto"] == 0
    assert respuesta["limite"] == historial_agente.MAX_PASOS


def test_rehacer_lo_reaplica_y_la_conversacion_lo_refleja(tmp_path):
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-rehacer", repo)
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)
    clase()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))
    historial_agente._operar(estado, str(repo), "deshacer")

    resultado = historial_agente._operar(estado, str(repo), "rehacer")

    assert (repo / "a.txt").read_text(encoding="utf-8") == "edit del agente\n"
    registro = estado.agent_state[historial_agente.CLAVE]
    assert registro["pasos"][0]["estado"] == historial_agente.HECHO
    assert registro["punto"] == 1
    assert resultado.sentido == "rehacer"


def test_dos_escrituras_se_deshacen_paso_a_paso(tmp_path):
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-dos", repo)
    primera = _agente("primera edición\n")
    segunda = _agente("segunda edición\n")
    historial_agente._envolver_ejecucion(primera)
    primera()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))
    historial_agente._envolver_ejecucion(segunda)
    segunda()._execute_action_event(
        _conversacion(estado), _escritura(repo / "a.txt", accion="act-2")
    )
    assert len(estado.agent_state[historial_agente.CLAVE]["pasos"]) == 2

    historial_agente._operar(estado, str(repo), "deshacer")
    assert (repo / "a.txt").read_text(encoding="utf-8") == "primera edición\n"
    historial_agente._operar(estado, str(repo), "deshacer")
    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1\n"
    registro = estado.agent_state[historial_agente.CLAVE]
    assert registro["punto"] == 0
    assert all(p["estado"] == historial_agente.DESHECHO for p in registro["pasos"])


def test_una_escritura_denegada_no_deja_rastro(tmp_path):
    """La puerta manda: lo que la puerta denegó no se captura (P-114)."""
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-denegada", repo)
    estado.blocked_actions = {"act-1": "denegado por la puerta"}
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)

    clase()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))

    assert historial_agente.CLAVE not in estado.agent_state
    with pytest.raises(historial_agente.SinNadaQueDeshacer):
        historial_agente.HistorialDePasos.de_registro(
            estado.agent_state.get(historial_agente.CLAVE, {})
        ).paso_para_deshacer()


def test_una_escritura_que_no_cambia_nada_no_deja_paso(tmp_path):
    """El agente escribe lo mismo que había: no hay nada que deshacer."""
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-igual", repo)
    clase = _agente(contenido="v1\n")
    historial_agente._envolver_ejecucion(clase)

    clase()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))

    assert historial_agente.CLAVE not in estado.agent_state


def test_un_fichero_nuevo_se_deshace_y_se_rehace(tmp_path):
    """Una escritura sobre árbol limpio crea un fichero: deshacerlo lo retira."""
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-nuevo", repo)
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)

    clase()._execute_action_event(_conversacion(estado), _escritura(repo / "nuevo.txt"))
    assert (repo / "nuevo.txt").exists()

    historial_agente._operar(estado, str(repo), "deshacer")
    assert not (repo / "nuevo.txt").exists()
    historial_agente._operar(estado, str(repo), "rehacer")
    assert (repo / "nuevo.txt").read_text(encoding="utf-8") == "edit del agente\n"


def test_deshacer_no_pierde_lo_que_habia_y_lo_dice(tmp_path):
    """Lo que apareció tras la escritura no se destruye en silencio."""
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-resguardo", repo)
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)
    clase()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))
    # Trabajo que apareció después de que el paso se cerró.
    (repo / "trabajo.txt").write_text("trabajo de después\n", encoding="utf-8")

    resultado = historial_agente._operar(estado, str(repo), "deshacer")

    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1\n"
    assert resultado.resguardo
    respuesta = resultado.respuesta()
    assert respuesta["resguardo"] == resultado.resguardo
    assert "stash" in respuesta["aviso"]
    # Y se puede recuperar: el resguardo es una entrada de la pila de siempre.
    ops.restaurar(repo, resultado.resguardo)
    assert (repo / "trabajo.txt").read_text(encoding="utf-8") == "trabajo de después\n"


def test_deshacer_sin_nada_que_deshacer_lo_dice(tmp_path):
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-frontera", repo)
    with pytest.raises(historial_agente.SinNadaQueDeshacer):
        historial_agente._operar(estado, str(repo), "deshacer")


def test_una_vista_no_deja_paso(tmp_path):
    """`view` solo lee: `rutas_editadas` no la devuelve y no se captura."""
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-vista", repo)
    clase = _agente(original_escribe=False)
    historial_agente._envolver_ejecucion(clase)

    clase()._execute_action_event(
        _conversacion(estado), _escritura(repo / "a.txt", comando="view")
    )

    assert historial_agente.CLAVE not in estado.agent_state


def test_sin_espacio_git_no_hay_historial_pero_la_escritura_sigue(tmp_path):
    """Un espacio sin repo git: la escritura corre, sin pasos que ofrecer."""
    estado = _EstadoFalso("conv-sin-git", tmp_path)
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)
    objetivo = tmp_path / "a.txt"
    objetivo.write_text("v1\n", encoding="utf-8")

    clase()._execute_action_event(_conversacion(estado), _escritura(objetivo))

    assert objetivo.read_text(encoding="utf-8") == "edit del agente\n"
    assert historial_agente.CLAVE not in estado.agent_state


def test_a_write_does_not_wait_for_the_state_its_own_step_holds(tmp_path):
    """The step holds the state and waits for the tool, which runs elsewhere.

    The write ends, whoever asks sees its step, and the record reaches the
    state when the step lets go of it, next to what the step itself left there.
    """
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-held", repo)
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)
    herramienta = threading.Thread(
        target=clase()._execute_action_event,
        args=(_conversacion(estado), _escritura(repo / "a.txt")),
        daemon=True,
    )
    with estado:
        herramienta.start()
        herramienta.join(PLAZO_HOLGADO_S)
        assert not herramienta.is_alive(), "the write waits for its own step"
        assert historial_agente._historial_de(estado).punto == 1
        assert historial_agente.CLAVE not in estado.agent_state
        estado.agent_state = {**estado.agent_state, "de_otro": 1}

    limite = time.monotonic() + PLAZO_HOLGADO_S
    while historial_agente.CLAVE not in estado.agent_state:
        assert time.monotonic() < limite, "the record never reached the state"
        time.sleep(0.01)
    assert estado.agent_state["de_otro"] == 1
    assert estado.agent_state[historial_agente.CLAVE]["punto"] == 1
    assert historial_agente._historial_de(estado).punto == 1


def test_undoing_does_not_wait_for_a_held_state_and_counts_each_step_once(tmp_path):
    """Two undos in a row before the state is free: each returns its own step."""
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-twice", repo)
    for contenido in ("one\n", "two\n"):
        clase = _agente(contenido=contenido)
        historial_agente._envolver_ejecucion(clase)
        clase()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))
    vistos = []

    def deshacer_dos():
        for _ in range(2):
            historial_agente._operar(estado, str(repo), "deshacer")
            vistos.append((repo / "a.txt").read_text(encoding="utf-8"))

    desde_fuera = threading.Thread(target=deshacer_dos, daemon=True)
    with estado:
        desde_fuera.start()
        desde_fuera.join(PLAZO_HOLGADO_S)
        assert vistos == ["one\n", "v1\n"]
        assert historial_agente._historial_de(estado).punto == 0


def test_a_tool_that_fails_runs_once_and_what_it_wrote_can_be_undone(tmp_path):
    repo = _repo(tmp_path)
    estado = _EstadoFalso("conv-fails", repo)
    veces = []

    class Agente:
        def _execute_action_event(self, conversation, action_event):
            veces.append(action_event.id)
            Path(action_event.action.path).write_text("half\n", encoding="utf-8")
            raise ValueError("the edit failed")

    historial_agente._envolver_ejecucion(Agente)
    with pytest.raises(ValueError, match="the edit failed"):
        Agente()._execute_action_event(
            _conversacion(estado), _escritura(repo / "a.txt")
        )

    assert veces == ["act-1"]
    historial_agente._operar(estado, str(repo), "deshacer")
    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1\n"


def test_el_envoltorio_es_idempotente():
    clase = _agente(original_escribe=False)
    historial_agente._envolver_ejecucion(clase)
    primera = clase._execute_action_event
    historial_agente._envolver_ejecucion(clase)
    assert clase._execute_action_event is primera


# --- Las rutas, con el servicio de conversaciones de mentira -----------------


class _EventosFalsos:
    def __init__(self, estado):
        self._estado = estado

    def get_conversation(self):
        return _conversacion(self._estado)


class _ServicioFalso:
    def __init__(self, estado):
        self._estado = estado

    async def get_event_service(self, conversacion):
        return _EventosFalsos(self._estado)


def test_las_rutas_de_deshacer_y_rehacer(tmp_path):
    """La exposición: listar, deshacer, la frontera dicha, y rehacer."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    repo = _repo(tmp_path)
    estado = _EstadoFalso("0123456789abcdef0123456789abcdef", repo)
    clase = _agente()
    historial_agente._envolver_ejecucion(clase)
    clase()._execute_action_event(_conversacion(estado), _escritura(repo / "a.txt"))

    app = FastAPI()
    historial_agente.registrar_rutas(app, "token-secreto")
    app.state.conversation_service = _ServicioFalso(estado)
    cliente = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    cabeceras = {"authorization": "Bearer token-secreto"}
    cuerpo = {"conversation": "0123456789abcdef0123456789abcdef"}

    listado = cliente.get(
        "/api/deshacer/pasos", params=cuerpo, headers=cabeceras
    ).json()
    assert listado["punto"] == 1
    assert len(listado["pasos"]) == 1
    assert listado["limite"] == historial_agente.MAX_PASOS

    deshecho = cliente.post("/api/deshacer/deshacer", json=cuerpo, headers=cabeceras)
    assert deshecho.status_code == 200
    assert (repo / "a.txt").read_text(encoding="utf-8") == "v1\n"
    assert deshecho.json()["sentido"] == "deshacer"

    # La frontera se dice, no se inventa un paso que no existe.
    frente = cliente.post("/api/deshacer/deshacer", json=cuerpo, headers=cabeceras)
    assert frente.status_code == 409

    rehecho = cliente.post("/api/deshacer/rehacer", json=cuerpo, headers=cabeceras)
    assert rehecho.status_code == 200
    assert (repo / "a.txt").read_text(encoding="utf-8") == "edit del agente\n"


def test_las_rutas_exigen_credencial(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    repo = _repo(tmp_path)
    estado = _EstadoFalso("0123456789abcdef0123456789abcde0", repo)
    app = FastAPI()
    historial_agente.registrar_rutas(app, "token-secreto")
    app.state.conversation_service = _ServicioFalso(estado)
    cliente = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    assert (
        cliente.get(
            "/api/deshacer/pasos",
            params={"conversation": "0123456789abcdef0123456789abcde0"},
        ).status_code
        == 401
    )
