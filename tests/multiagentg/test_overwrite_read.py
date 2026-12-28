"""`create` replaces a file only after this conversation read it whole."""

import importlib
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from multiagentg.infrastructure.agent_server.headless import _vendor_on_path


@pytest.fixture(scope="module")
def modules() -> SimpleNamespace:
    _vendor_on_path()
    importlib.import_module("openhands.sdk.agent")
    names = {
        "impl": "openhands.tools.file_editor.impl",
        "definition": "openhands.tools.file_editor.definition",
        "overwrite": "multiagentg.infrastructure.agent_server.overwrite_read",
    }
    return SimpleNamespace(
        **{key: importlib.import_module(name) for key, name in names.items()}
    )


def _editor(modules: SimpleNamespace, root: Path):
    inner = modules.impl.FileEditorExecutor(workspace_root=str(root))
    editor = modules.overwrite.OverwriteAfterRead(inner)

    def run(command: str, path: Path, **more):
        action = modules.definition.FileEditorAction(
            command=command, path=str(path), **more
        )
        return editor(action, None)

    return run


@pytest.fixture
def target(tmp_path: Path) -> Path:
    path = tmp_path / "a.txt"
    path.write_text("one\ntwo\n", encoding="utf-8")
    return path


def _create(run, target: Path):
    return run("create", target, file_text="new\n")


def test_an_unread_file_is_not_replaced(modules, tmp_path, target: Path) -> None:
    refused = _create(_editor(modules, tmp_path), target)

    assert refused.is_error
    assert "view" in refused.text
    assert target.read_text(encoding="utf-8") == "one\ntwo\n"


def test_a_file_read_whole_is_replaced_and_can_be_undone(
    modules, tmp_path, target: Path
) -> None:
    run = _editor(modules, tmp_path)
    run("view", target)

    replaced = _create(run, target)

    assert not replaced.is_error
    assert target.read_text(encoding="utf-8") == "new\n"
    run("undo_edit", target)
    assert target.read_text(encoding="utf-8") == "one\ntwo\n"


def test_a_ranged_view_does_not_count(modules, tmp_path, target: Path) -> None:
    run = _editor(modules, tmp_path)
    run("view", target, view_range=[1, 1])

    assert _create(run, target).is_error


def test_a_truncated_view_does_not_count(modules, tmp_path, target: Path) -> None:
    target.write_text("a line of text\n" * 5000, encoding="utf-8")
    run = _editor(modules, tmp_path)
    run("view", target)

    assert _create(run, target).is_error


def test_a_change_after_the_read_refuses(modules, tmp_path, target: Path) -> None:
    run = _editor(modules, tmp_path)
    run("view", target)
    target.write_text("changed elsewhere\n", encoding="utf-8")

    assert _create(run, target).is_error


def test_its_own_file_and_its_own_edits_stay_replaceable(modules, tmp_path) -> None:
    path = tmp_path / "made.txt"
    run = _editor(modules, tmp_path)
    run("create", path, file_text="alpha\n")
    run("str_replace", path, old_str="alpha", new_str="beta")

    assert not run("create", path, file_text="gamma\n").is_error


def test_another_conversation_has_not_read_it(modules, tmp_path, target: Path) -> None:
    _editor(modules, tmp_path)("view", target)

    assert _create(_editor(modules, tmp_path), target).is_error


def test_the_agent_gets_the_editor(modules: ModuleType, tmp_path: Path) -> None:
    base = importlib.import_module("openhands.sdk.agent.base")
    tool = importlib.import_module("openhands.sdk.tool").Tool
    modules.overwrite.install_overwrite_after_read()
    importlib.import_module("openhands.tools.file_editor")
    state = SimpleNamespace(
        workspace=SimpleNamespace(working_dir=str(tmp_path)),
        agent=SimpleNamespace(llm=SimpleNamespace(vision_is_active=lambda: False)),
        persistence_dir=None,
        tags={},
    )

    (editor,) = base.resolve_tool(tool(name="file_editor"), state)

    assert isinstance(editor.executor, modules.overwrite.OverwriteAfterRead)
