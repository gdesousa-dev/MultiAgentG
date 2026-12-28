"""`grep` and `glob` show lines, and only of files the agent may read unasked."""

import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from multiagentg.application.command_gate import ContextoDePuerta, readable_unasked
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import Regla
from multiagentg.infrastructure.agent_server import search_results
from multiagentg.infrastructure.agent_server.headless import _vendor_on_path

RULES = (
    Regla("read", "*", "allow"),
    Regla("read", "*.env", "ask"),
    Regla("read", "*.env.example", "allow"),
    Regla("read", "*asked.txt", "ask"),
    Regla("read", "*denied.txt", "deny"),
)
FILES = (
    "ok.txt",
    ".env",
    ".env.example",
    "asked.txt",
    "denied.txt",
    "vault/key.txt",
)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "vault").mkdir(parents=True)
    for name in FILES:
        (root / name).write_text(f"first\nneedle of {name}\n", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("needle outside\n", encoding="utf-8")
    return root


def _context(project: Path, mode: PermissionMode) -> ContextoDePuerta:
    return ContextoDePuerta(
        permiso=mode,
        reglas=RULES,
        confirming_rules=(RULES[1],),
        rutas_protegidas=(str(project / "vault"),),
    )


@pytest.mark.parametrize(
    ("mode", "readable"),
    [
        (PermissionMode.PREGUNTAR, {"ok.txt", ".env.example"}),
        (PermissionMode.AUTOMATICO, {"ok.txt", ".env.example"}),
        (PermissionMode.BYPASS, {"ok.txt", ".env.example", ".env", "asked.txt"}),
    ],
)
def test_only_what_is_read_unasked_is_readable(
    project: Path, mode: PermissionMode, readable: set[str]
) -> None:
    context = _context(project, mode)

    seen = {
        name
        for name in FILES
        if readable_unasked(str(project / name), context, str(project), str(project))
    }

    assert seen == readable


def test_a_searched_folder_outside_the_project_is_readable(project: Path) -> None:
    """The call that named it was already asked; its rules still hold."""
    context = _context(project, PermissionMode.AUTOMATICO)
    other = project.parent / "other"

    assert readable_unasked(str(other / "a.txt"), context, str(project), str(other))
    assert not readable_unasked(
        str(other / "denied.txt"), context, str(project), str(other)
    )


@pytest.fixture(scope="module")
def vendor() -> SimpleNamespace:
    _vendor_on_path()
    importlib.import_module("openhands.sdk.agent")
    names = ("grep.impl", "grep.definition", "glob.impl", "glob.definition")
    return SimpleNamespace(
        **{
            name.replace(".", "_"): importlib.import_module(f"openhands.tools.{name}")
            for name in names
        }
    )


def _filtered(project: Path, inner, name: str, monkeypatch: pytest.MonkeyPatch):
    context = _context(project, PermissionMode.AUTOMATICO)
    monkeypatch.setattr(search_results, "_context_of", lambda *_: context)
    return search_results.FilteredSearch(inner, name, str(project))


def test_grep_shows_the_lines_and_counts_what_it_leaves_out(
    vendor, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inner = vendor.grep_impl.GrepExecutor(str(project))
    search = _filtered(project, inner, "grep", monkeypatch)

    seen = search(vendor.grep_definition.GrepAction(pattern="needle", include="*"))

    assert f"{project / 'ok.txt'}:2: needle of ok.txt" in seen.text
    assert "needle of .env\n" not in seen.text + "\n"
    assert "needle of denied.txt" not in seen.text
    assert "needle of vault" not in seen.text
    assert "left out" in seen.text
    assert str(project / "denied.txt") not in seen.matches


def test_grep_cuts_long_lines_and_long_results(
    vendor, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = "".join(f"needle {'x' * 900}\n" for _ in range(search_results.MAX_LINES + 1))
    (project / "ok.txt").write_text(body, encoding="utf-8")
    inner = vendor.grep_impl.GrepExecutor(str(project))
    search = _filtered(project, inner, "grep", monkeypatch)

    seen = search(vendor.grep_definition.GrepAction(pattern="needle x", include="*"))

    lines = [line for line in seen.text.splitlines() if ":" in line and "xxx" in line]
    assert len(lines) == search_results.MAX_LINES
    assert max(map(len, lines)) < search_results.MAX_LINE_CHARS + 200
    assert "cut at" in seen.text


def test_grep_never_reads_what_lies_outside_the_searched_folder(
    vendor, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What a link would resolve to."""
    outside = project.parent / "outside.txt"

    def inner(action, conversation=None):
        return vendor.grep_definition.GrepObservation.from_text(
            text="found",
            matches=[str(outside)],
            pattern=action.pattern,
            search_path=str(project),
        )

    search = _filtered(project, inner, "grep", monkeypatch)

    seen = search(vendor.grep_definition.GrepAction(pattern="needle"))

    assert seen.matches == []
    assert "needle outside" not in seen.text


def test_glob_keeps_paths_and_leaves_out_the_unreadable(
    vendor, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inner = vendor.glob_impl.GlobExecutor(str(project))
    search = _filtered(project, inner, "glob", monkeypatch)

    seen = search(vendor.glob_definition.GlobAction(pattern="**/*.txt"))

    assert str(project / "ok.txt") in seen.files
    assert str(project / "denied.txt") not in seen.files
    assert str(project / "denied.txt") not in seen.text


def test_the_agent_gets_the_filtered_search(vendor, project: Path) -> None:
    base = importlib.import_module("openhands.sdk.agent.base")
    importlib.import_module("openhands.sdk.tool.spec")
    search_results.install_search_filter()
    state = SimpleNamespace(
        workspace=SimpleNamespace(working_dir=str(project)), tags={}
    )
    spec = importlib.import_module("openhands.sdk.tool").Tool(name="grep")

    (grep,) = base.resolve_tool(spec, state)

    assert isinstance(grep.executor, search_results.FilteredSearch)
    assert "path:line" in grep.description
