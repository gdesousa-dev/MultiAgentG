"""The undo history while the agent works, on the path the product takes.

A turn of the server runs asynchronously: its loop holds the state of the
conversation for the whole step and the tools run in other threads. A history
that waits for that state from the thread of a tool waits for a step that waits
for the tool, and the first edit of a conversation never ends. The synchronous
`run()` does not show it, because there the tool runs in the thread that holds
the state. So these turns go through the real server, over HTTP, with only the
brain scripted (`servidor_real.py`).
"""

import pytest

from tests.multiagentg.servidor_real import (
    CerebroFalso,
    Servidor,
    cambiar,
    crear,
    esperar_a,
    repo_con_commit,
)


@pytest.fixture(scope="module")
def cerebro():
    falso = CerebroFalso()
    yield falso
    falso.cerrar()


@pytest.fixture(scope="module")
def servidor(tmp_path_factory, cerebro):
    vivo = Servidor(tmp_path_factory.mktemp("history") / "server", cerebro)
    vivo.arrancar()
    yield vivo
    vivo.parar()


def _estados(historial) -> list[str]:
    return [paso["estado"] for paso in historial["pasos"]]


def test_an_edit_in_a_repository_with_a_commit_ends_and_can_be_undone(
    servidor, cerebro, tmp_path
):
    repo = repo_con_commit(tmp_path / "repo")
    fichero = repo / "a.txt"
    cerebro.guion["[one edit]"] = [[crear(fichero, "one\n")], "done"]
    conversacion = servidor.nueva_conversacion(repo)

    servidor.turno(conversacion, "[one edit]")

    assert fichero.read_text(encoding="utf-8") == "one\n"
    assert _estados(servidor.pasos(conversacion)) == ["hecho"]
    servidor.deshacer(conversacion)
    assert not fichero.exists()
    servidor.rehacer(conversacion)
    assert fichero.read_text(encoding="utf-8") == "one\n"


def test_an_edit_in_a_new_empty_folder_ends(servidor, cerebro, tmp_path):
    carpeta = tmp_path / "new"
    carpeta.mkdir()
    fichero = carpeta / "a.txt"
    cerebro.guion["[new folder]"] = [[crear(fichero, "one\n")], "done"]
    conversacion = servidor.nueva_conversacion(carpeta)

    servidor.turno(conversacion, "[new folder]")

    assert fichero.read_text(encoding="utf-8") == "one\n"


def test_an_undo_asked_in_the_middle_of_a_step_does_not_stop_it(
    servidor, cerebro, tmp_path
):
    """Undo from outside while the step that holds the conversation is running.

    The three calls are one step: the state stays held from the first edit to
    the second. The undo comes in between, and the edit that follows waits for
    nothing the undo could be holding.
    """
    repo = repo_con_commit(tmp_path / "repo")
    primero, segundo = repo / "a.txt", repo / "b.txt"
    testigo = tmp_path / "wait"
    cerebro.guion["[undo in between]"] = [
        [crear(primero, "one\n"), esperar_a(testigo), crear(segundo, "two\n")],
        "done",
    ]
    conversacion = servidor.nueva_conversacion(repo)

    servidor.decir(conversacion, "[undo in between]")
    servidor.esperar(
        lambda: servidor.estado(conversacion) == "waiting_for_confirmation",
        "the confirmation",
    )
    servidor.contestar(conversacion, True)
    servidor.esperar(
        lambda: _estados(servidor.pasos(conversacion)) == ["hecho"],
        "the first edit in the history",
    )
    servidor.deshacer(conversacion)
    assert not primero.exists()
    testigo.unlink()
    servidor.acabar(conversacion, 0)

    assert segundo.read_text(encoding="utf-8") == "two\n"
    historial = servidor.pasos(conversacion)
    assert _estados(historial) == ["hecho"]
    assert historial["pasos"][0]["rutas"] == [str(segundo)]
    # What was undone and can no longer be redone is said, not lost.
    assert [paso["rutas"] for paso in historial["descartados"]] == [[str(primero)]]


def test_the_steps_of_a_turn_survive_a_restart(servidor, cerebro, tmp_path):
    repo = repo_con_commit(tmp_path / "repo")
    fichero = repo / "a.txt"
    cerebro.guion["[two edits]"] = [
        [crear(fichero, "one\n")],
        [cambiar(fichero, "one", "two")],
        "done",
    ]
    conversacion = servidor.nueva_conversacion(repo)
    servidor.turno(conversacion, "[two edits]")
    servidor.deshacer(conversacion)
    antes = servidor.pasos(conversacion)
    assert _estados(antes) == ["hecho", "deshecho"]

    servidor.parar()
    servidor.arrancar()

    assert servidor.pasos(conversacion) == antes
    servidor.rehacer(conversacion)
    assert fichero.read_text(encoding="utf-8") == "two\n"
