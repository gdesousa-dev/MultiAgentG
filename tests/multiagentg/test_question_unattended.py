"""A question with nobody to answer it fails at once, without entering the tray."""

import importlib
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from multiagentg.infrastructure.agent_server import callers, tool_set_mount
from multiagentg.infrastructure.agent_server.headless import _vendor_on_path
from multiagentg.infrastructure.automatizaciones import politica


class _Tray:
    def pedir_pregunta(self, *_, **__):
        raise AssertionError("the question entered the tray")


def _never(_):
    raise AssertionError("the tool waited")


@pytest.fixture(scope="module")
def tool() -> ModuleType:
    _vendor_on_path()
    importlib.import_module("openhands.sdk.agent")
    return importlib.import_module(
        "multiagentg.infrastructure.agent_server.pregunta_tool"
    )


def _conversation(folder: Path, tags: dict[str, str]) -> SimpleNamespace:
    return SimpleNamespace(
        id="c",
        state=SimpleNamespace(
            workspace=SimpleNamespace(working_dir=str(folder)), tags=tags
        ),
    )


def _ask(tool, conversation):
    executor = tool.PreguntaExecutor(bandeja=_Tray(), dormir=_never)
    action = tool.PreguntaAction(pregunta="Which?", opciones=["a", "b"])
    return executor(action, conversation)


def test_a_headless_or_automation_run_gets_an_error(tool, tmp_path: Path) -> None:
    politica.registrar_raiz_de_corridas(tmp_path)
    try:
        answered = _ask(tool, _conversation(tmp_path, {}))
    finally:
        politica.retirar_raiz_de_corridas(tmp_path)

    assert answered.is_error
    assert "nobody" in answered.text


def test_a_subagent_gets_an_error(tool, tmp_path: Path) -> None:
    tags = callers.tags_of_child("general", "parent")

    answered = _ask(tool, _conversation(tmp_path, tags))

    assert answered.is_error


def test_an_editor_session_gets_an_error(tool, tmp_path: Path) -> None:
    tool_set_mount.register_unanswerable(tmp_path)

    answered = _ask(tool, _conversation(tmp_path, {}))

    assert answered.is_error


def test_an_attended_conversation_still_asks(tool, tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match="entered the tray"):
        _ask(tool, _conversation(tmp_path, {}))
