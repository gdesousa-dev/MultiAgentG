"""`mag uninstall`: quita de verdad un agente (npm/uv) o limpia el estado de mag.

Los gestores son los ejecutables falsos de `gestor_falso.py`; el estado es una
carpeta temporal con ficheros de verdad. Un `uninstall` que solo devolviera
instrucciones, o que contara los ficheros sin borrarlos, falla.
"""

import io
import os
import shutil
import sys
from pathlib import Path

import pytest

from multiagentg.infrastructure.installer import uninstall, uninstall_agent
from multiagentg.infrastructure.installer.estado import directorio_intocable
from multiagentg.presentation import cli
from tests.multiagentg import gestor_falso
from tests.multiagentg.otra_instancia import retiene_el_candado


def _si(plan):
    return True


# ---- Desinstalar un agente ---------------------------------------------------


def test_quita_de_verdad_el_agente_y_verifica_que_ya_no_esta(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    assert shutil.which("claude") is not None

    resultado = uninstall_agent("claude", confirmar=_si)

    assert resultado.success is True, resultado
    assert shutil.which("claude") is None
    assert [(c["gestor"], c["argv"]) for c in falsos.llamadas()] == [
        ("npm", ["uninstall", "--global", "@anthropic-ai/claude-code"])
    ]


def test_un_agente_de_uv_se_quita_con_uv_tool_uninstall(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("aider")
    resultado = uninstall_agent("aider", confirmar=_si)
    assert resultado.success is True, resultado
    assert [(c["gestor"], c["argv"]) for c in falsos.llamadas()] == [
        ("uv", ["tool", "uninstall", "aider-chat"])
    ]


def test_la_confirmacion_recibe_el_comando_exacto(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("codex")
    planes = []

    def confirmar(plan):
        planes.append(plan)
        assert falsos.llamadas() == [], "se ejecutó antes de confirmar"
        return True

    uninstall_agent("codex", confirmar=confirmar)
    (plan,) = planes
    assert plan.accion == "desinstalar"
    assert list(plan.comando[1:]) == ["uninstall", "--global", "@openai/codex"]


@pytest.mark.parametrize("respuesta", [lambda plan: False, None])
def test_sin_confirmacion_no_se_quita_nada(tmp_path, monkeypatch, respuesta):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    resultado = uninstall_agent("claude", confirmar=respuesta)
    assert resultado.success is False
    assert "confirm" in resultado.message.lower()
    assert falsos.llamadas() == []
    assert falsos.presentes() == ["claude"]


def test_dry_run_enseña_el_comando_y_no_ejecuta(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    resultado = uninstall_agent("claude", dry_run=True, confirmar=_si)
    assert resultado.success is True
    assert "dry-run" in resultado.message.lower()
    assert "uninstall --global @anthropic-ai/claude-code" in resultado.message
    assert falsos.llamadas() == [] and falsos.presentes() == ["claude"]


def test_si_no_esta_instalado_no_hay_nada_que_hacer(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    resultado = uninstall_agent("claude", confirmar=_si)
    assert resultado.success is True
    assert "no está instalado" in resultado.message
    assert falsos.llamadas() == []


def test_si_el_gestor_falla_el_agente_sigue_y_se_dice(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    monkeypatch.setenv("FAKE_GESTOR_FALLA", "1")
    resultado = uninstall_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert "falló" in resultado.message
    assert "fallo simulado del gestor" in resultado.hint
    assert falsos.presentes() == ["claude"]


def test_si_sigue_en_el_path_tras_quitarlo_no_se_da_por_hecho(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    monkeypatch.setenv("FAKE_GESTOR_NO_QUITA", "1")
    resultado = uninstall_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert "sigue" in resultado.message
    assert falsos.presentes() == ["claude"]


def test_sin_el_gestor_dice_cual_falta(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    (falsos.bin / ("npm.cmd" if os.name == "nt" else "npm")).unlink()
    resultado = uninstall_agent("claude", confirmar=_si)
    assert resultado.success is False
    assert "npm" in resultado.message


def test_agente_desconocido_no_ejecuta_nada(tmp_path, monkeypatch):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    # hermes, dsh y grok dicen por qué no se ofrecen (P-062, test_install_agent.py).
    resultado = uninstall_agent("inexistente", confirmar=_si)
    assert resultado.success is False
    assert "desconocido" in resultado.message.lower()
    assert falsos.llamadas() == []


# ---- Limpiar el estado de mag ------------------------------------------------


def _estado(tmp_path: Path) -> Path:
    estado = tmp_path / "estado"
    (estado / "logs").mkdir(parents=True)
    (estado / "logs" / "2026-09-30.log").write_text("arranque\n", encoding="utf-8")
    (estado / "conversations").mkdir()
    (estado / "conversations" / "a.json").write_text("{}", encoding="utf-8")
    for nombre in ("mag.lock", "mag.db", "brains.toml", "secretos.enc", ".env"):
        (estado / nombre).write_text("x", encoding="utf-8")
    return estado


def _quedan(estado: Path) -> set[str]:
    return {ruta.name for ruta in estado.iterdir()} if estado.exists() else set()


def test_sin_purge_solo_borra_lo_regenerable(tmp_path):
    estado = _estado(tmp_path)
    resultado = uninstall(confirmar=_si, state_dir=estado)
    assert resultado.success is True, resultado
    assert _quedan(estado) == {
        "conversations",
        "mag.db",
        "brains.toml",
        "secretos.enc",
        ".env",
    }
    assert "--purge" in resultado.hint


def test_con_purge_borra_todo_el_estado(tmp_path):
    estado = _estado(tmp_path)
    resultado = uninstall(purge=True, confirmar=_si, state_dir=estado)
    assert resultado.success is True, resultado
    assert not estado.exists()


def test_la_confirmacion_lista_lo_que_se_va_a_borrar(tmp_path):
    estado = _estado(tmp_path)
    vistos = []

    def confirmar(plan):
        vistos.append(plan)
        assert (estado / "mag.db").exists(), "se borró antes de confirmar"
        return True

    uninstall(purge=True, confirmar=confirmar, state_dir=estado)
    (plan,) = vistos
    assert plan.directorio == estado
    assert {ruta.name for ruta in plan.entradas} == {
        "logs",
        "conversations",
        "mag.lock",
        "mag.db",
        "brains.toml",
        "secretos.enc",
        ".env",
    }


@pytest.mark.parametrize("respuesta", [lambda plan: False, None])
def test_sin_confirmacion_no_se_borra_nada(tmp_path, respuesta):
    estado = _estado(tmp_path)
    antes = _quedan(estado)
    resultado = uninstall(purge=True, confirmar=respuesta, state_dir=estado)
    assert resultado.success is False
    assert "confirm" in resultado.message.lower()
    assert _quedan(estado) == antes


def test_dry_run_lista_y_no_borra(tmp_path):
    estado = _estado(tmp_path)
    antes = _quedan(estado)
    resultado = uninstall(purge=True, dry_run=True, confirmar=_si, state_dir=estado)
    assert resultado.success is True
    assert "dry-run" in resultado.message.lower()
    assert "secretos.enc" in resultado.message
    assert _quedan(estado) == antes


def test_sin_estado_no_hay_nada_que_borrar(tmp_path):
    resultado = uninstall(confirmar=_si, state_dir=tmp_path / "no-hay")
    assert resultado.success is True
    assert "nada que borrar" in resultado.message.lower()


def test_dry_run_sin_estado_sigue_diciendo_dry_run(tmp_path):
    resultado = uninstall(dry_run=True, state_dir=tmp_path / "no-hay")
    assert resultado.success is True
    assert "dry-run" in resultado.message.lower()


def _enlazar_directorio(enlace: Path, destino: Path) -> None:
    """Symlink; en Windows sin permiso para crearlo, un junction (no lo pide)."""
    try:
        enlace.symlink_to(destino, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(destino), str(enlace))


def test_un_enlace_simbolico_se_quita_sin_tocar_lo_que_apunta(tmp_path):
    fuera = tmp_path / "fuera"
    fuera.mkdir()
    (fuera / "importante.txt").write_text("no me borres", encoding="utf-8")
    estado = _estado(tmp_path)
    _enlazar_directorio(estado / "workspace", fuera)
    resultado = uninstall(purge=True, confirmar=_si, state_dir=estado)
    assert resultado.success is True, resultado
    assert not estado.exists()
    assert (fuera / "importante.txt").read_text(encoding="utf-8") == "no me borres"


def test_con_una_instancia_activa_no_borra_nada(tmp_path):
    estado = _estado(tmp_path)
    antes = _quedan(estado)
    with retiene_el_candado(estado / "mag.lock"):
        resultado = uninstall(purge=True, confirmar=_si, state_dir=estado)
    assert resultado.success is False
    assert "instancia" in resultado.message
    assert _quedan(estado) == antes


def test_no_borra_el_home_ni_la_raiz_aunque_se_lo_pidan(tmp_path, monkeypatch):
    casa = tmp_path / "casa"
    casa.mkdir()
    (casa / "documento.txt").write_text("mío", encoding="utf-8")
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setenv("USERPROFILE", str(casa))
    resultado = uninstall(purge=True, confirmar=_si, state_dir=casa)
    assert resultado.success is False
    assert (casa / "documento.txt").exists()
    assert directorio_intocable(Path(Path.home().anchor)) is not None
    assert directorio_intocable(casa.parent) is not None
    assert directorio_intocable(casa / ".multiagentg") is None


def test_no_borra_un_repositorio_git(tmp_path):
    repo = tmp_path / "proyecto"
    (repo / ".git").mkdir(parents=True)
    (repo / "codigo.py").write_text("x = 1\n", encoding="utf-8")
    resultado = uninstall(purge=True, confirmar=_si, state_dir=repo)
    assert resultado.success is False
    assert (repo / "codigo.py").exists()


# ---- El CLI ------------------------------------------------------------------


def _mag(monkeypatch, entrada, *argv):
    monkeypatch.setattr(sys, "stdin", io.StringIO(entrada))
    return cli.main(["uninstall", *argv])


def test_cli_quita_un_agente_con_yes(tmp_path, monkeypatch, capsys):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    rc = _mag(monkeypatch, "", "claude", "--yes")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "uninstall --global @anthropic-ai/claude-code" in salida
    assert falsos.presentes() == []


def test_cli_pregunta_y_solo_quita_si_se_responde_que_si(tmp_path, monkeypatch, capsys):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    assert _mag(monkeypatch, "n\n", "claude") == 1
    assert falsos.presentes() == ["claude"]
    capsys.readouterr()
    assert _mag(monkeypatch, "s\n", "claude") == 0
    assert falsos.presentes() == []


def test_cli_sin_terminal_y_sin_yes_cancela(tmp_path, monkeypatch, capsys):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    rc = _mag(monkeypatch, "", "claude")
    assert rc == 1
    assert "--yes" in capsys.readouterr().out
    assert falsos.presentes() == ["claude"]


def test_cli_purge_no_se_combina_con_un_agente(tmp_path, monkeypatch, capsys):
    falsos = gestor_falso.montar(tmp_path, monkeypatch)
    falsos.poner_agente("claude")
    rc = _mag(monkeypatch, "", "claude", "--purge", "--yes")
    assert rc == 2
    assert "--purge" in capsys.readouterr().out
    assert falsos.llamadas() == []


def test_cli_limpia_el_estado_y_dice_que_borra(tmp_path, monkeypatch, capsys):
    estado = _estado(tmp_path)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    rc = _mag(monkeypatch, "", "--purge", "--yes")
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "secretos.enc" in salida
    assert not estado.exists()


def test_cli_sin_yes_ni_terminal_no_borra_el_estado(tmp_path, monkeypatch, capsys):
    estado = _estado(tmp_path)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    antes = _quedan(estado)
    rc = _mag(monkeypatch, "", "--purge")
    assert rc == 1
    assert "--yes" in capsys.readouterr().out
    assert _quedan(estado) == antes


def test_cli_dry_run_del_estado_no_borra(tmp_path, monkeypatch, capsys):
    estado = _estado(tmp_path)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    antes = _quedan(estado)
    rc = _mag(monkeypatch, "", "--purge", "--dry-run")
    assert rc == 0
    assert "dry-run" in capsys.readouterr().out.lower()
    assert _quedan(estado) == antes


def test_la_ayuda_dice_que_hace_uninstall(capsys):
    with pytest.raises(SystemExit):
        cli.main(["uninstall", "--help"])
    texto = capsys.readouterr().out
    assert "--purge" in texto and "--yes" in texto and "agente" in texto.lower()
