"""Smoke: what a person does on the first day, end to end, on the real server.

A conversation in a project; a file created and changed; a command; a
confirmation asked, refused and approved; undo and redo; a turn stopped in the
middle; the server closed in the middle of another and started again, and the
same conversation going on. Each piece has
its own tests; this one exists because all of them were green while the first
edit of any conversation never ended. It is one test on purpose: what it
measures is that the pieces hold together in this order, over one state.

Only the brain is scripted (`servidor_real.py`). It is the product as it comes:
the default permission, which asks before writing and before running.
"""

import json
from pathlib import Path

from tests.multiagentg.servidor_real import (
    ESPERA_CONFIRMACION,
    CerebroFalso,
    Servidor,
    cambiar,
    crear,
    ejecutar,
    esperar_a,
    ha_empezado,
    repo_con_commit,
    sigue,
)


def test_a_first_day_with_the_product(tmp_path):
    repo = repo_con_commit(tmp_path / "project")
    notas = repo / "notes.txt"
    despues = repo / "after.txt"
    testigo = tmp_path / "wait"
    en_curso = tmp_path / "wait-again"
    cerebro = CerebroFalso()
    cerebro.guion = {
        "[refused]": [[crear(notas, "never\n")], "refused"],
        "[work]": [
            [crear(notas, "draft\n")],
            [cambiar(notas, "draft", "final")],
            [ejecutar("git status --short")],
            "worked",
        ],
        "[long]": [[esperar_a(testigo)], "never said"],
        "[closed]": [[esperar_a(en_curso)], "never said either"],
        "[go on]": [
            [crear(despues, "more\n")],
            [ejecutar("git log -1 --format=%s")],
            "went on",
        ],
    }
    servidor = Servidor(tmp_path / "server", cerebro)
    servidor.arrancar()
    try:
        conversacion = servidor.nueva_conversacion(repo)

        # It asks before writing, and what is refused is not written.
        servidor.decir(conversacion, "[refused]")
        _esperar_estado(servidor, conversacion, ESPERA_CONFIRMACION)
        assert not notas.exists()
        servidor.contestar(conversacion, False)
        servidor.esperar(
            lambda: servidor.estado(conversacion) != ESPERA_CONFIRMACION,
            "the refusal to be taken",
        )
        assert not notas.exists()
        assert servidor.pasos(conversacion)["pasos"] == []

        # A file created and changed, and a command whose output comes back.
        preguntas = servidor.turno(conversacion, "[work]")
        assert preguntas >= 1
        assert notas.read_text(encoding="utf-8") == "final\n"
        assert "?? notes.txt" in json.dumps(cerebro.pedidos[-1])

        # Undo and redo, step by step.
        servidor.deshacer(conversacion)
        assert notas.read_text(encoding="utf-8") == "draft\n"
        servidor.deshacer(conversacion)
        assert not notas.exists()
        servidor.rehacer(conversacion)
        servidor.rehacer(conversacion)
        assert notas.read_text(encoding="utf-8") == "final\n"

        # Stopped in the middle of a command that would not end by itself.
        servidor.decir(conversacion, "[long]")
        _aprobar_y_ver_correr(servidor, conversacion, testigo)
        servidor.pedir("POST", f"/api/conversations/{conversacion}/interrupt")
        _esperar_estado(servidor, conversacion, "paused")
        servidor.esperar(lambda: not sigue(testigo), "the command to be stopped")

        # The server closed while another one is running, and started again: the
        # conversation is there, with its history, and goes on.
        servidor.decir(conversacion, "[closed]")
        _aprobar_y_ver_correr(servidor, conversacion, en_curso)
        servidor.parar()
        assert not sigue(en_curso)
        servidor.arrancar()
        assert len(servidor.pasos(conversacion)["pasos"]) == 2
        servidor.turno(conversacion, "[go on]")
        assert despues.read_text(encoding="utf-8") == "more\n"
        assert "base" in json.dumps(cerebro.pedidos[-1][-1])
        servidor.deshacer(conversacion)
        assert not despues.exists()
        assert notas.read_text(encoding="utf-8") == "final\n"
        servidor.rehacer(conversacion)
        assert despues.read_text(encoding="utf-8") == "more\n"
    finally:
        testigo.unlink(missing_ok=True)
        en_curso.unlink(missing_ok=True)
        servidor.parar()
        cerebro.cerrar()


def _esperar_estado(servidor: Servidor, conversacion: str, estado: str) -> None:
    servidor.esperar(lambda: servidor.estado(conversacion) == estado, estado)


def _aprobar_y_ver_correr(servidor: Servidor, conversacion: str, testigo: Path) -> None:
    """Approve the command the agent asked for and see it running."""
    _esperar_estado(servidor, conversacion, ESPERA_CONFIRMACION)
    servidor.contestar(conversacion, True)
    servidor.esperar(lambda: ha_empezado(testigo), "the command to start")
