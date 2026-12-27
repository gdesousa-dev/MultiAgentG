"""A value the model or a repository wrote reaches `grep`, `rg` and `git` as data.

Each search backend gets the pattern as the value of `-e` and the folder behind
`--`, and the git cache refuses a ref that starts like an option, so no such text
changes what the program does.
"""

import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from multiagentg.infrastructure.agent_server.headless import _vendor_on_path

OPTION_LIKE = "--needle"


@pytest.fixture(scope="module")
def vendor() -> SimpleNamespace:
    """The vendored modules under test, imported once `vendor/` is on the path."""
    _vendor_on_path()
    importlib.import_module("openhands.sdk.agent")
    names = {
        "cached_repo": "openhands.sdk.git.cached_repo",
        "exceptions": "openhands.sdk.git.exceptions",
        "glob_impl": "openhands.tools.glob.impl",
        "grep_impl": "openhands.tools.grep.impl",
        "grep": "openhands.tools.grep.definition",
    }
    return SimpleNamespace(
        **{key: importlib.import_module(name) for key, name in names.items()}
    )


def _captured(monkeypatch: pytest.MonkeyPatch, module) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(argv, **_):
        calls.append(list(argv))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(module.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("backend", ["ripgrep", "grep"])
def test_the_pattern_and_the_folder_are_never_options(
    vendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    executor = vendor.grep_impl.GrepExecutor(str(tmp_path))
    executor._search_backend = backend
    calls = _captured(monkeypatch, vendor.grep_impl)

    executor(vendor.grep.GrepAction(pattern=OPTION_LIKE, include="--include-me"))

    (argv,) = calls
    assert argv[argv.index(OPTION_LIKE) - 1] == "-e"
    assert argv[-2:] == ["--", str(tmp_path.resolve())]
    assert "--include-me" not in argv


def test_a_pattern_that_starts_like_an_option_is_searched_as_text(
    vendor,
    tmp_path: Path,
) -> None:
    """The backend this machine has: ripgrep, grep or the Python walk."""
    (tmp_path / "hit.txt").write_text(f"a {OPTION_LIKE} here\n", encoding="utf-8")
    (tmp_path / "miss.txt").write_text("nothing\n", encoding="utf-8")
    executor = vendor.grep_impl.GrepExecutor(str(tmp_path))

    observation = executor(vendor.grep.GrepAction(pattern=OPTION_LIKE))

    assert not observation.is_error
    assert [Path(match).name for match in observation.matches] == ["hit.txt"]


def test_the_file_pattern_is_the_value_of_its_flag(
    vendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = vendor.glob_impl.GlobExecutor(str(tmp_path))
    calls = _captured(monkeypatch, vendor.glob_impl)

    executor._execute_with_ripgrep(OPTION_LIKE, tmp_path)

    (argv,) = calls
    assert argv[argv.index(OPTION_LIKE) - 1] == "-g"


def _git_calls(monkeypatch: pytest.MonkeyPatch, vendor) -> list[list[str]]:
    calls: list[list[str]] = []

    def run_git_command(argv, *_, **__):
        calls.append(list(argv))
        return ""

    monkeypatch.setattr(vendor.cached_repo, "run_git_command", run_git_command)
    return calls


def test_the_address_of_a_clone_is_never_an_option(
    vendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _git_calls(monkeypatch, vendor)

    vendor.cached_repo.GitHelper().clone(OPTION_LIKE, tmp_path, branch="main")

    (argv,) = calls
    assert argv[-3:] == ["--", OPTION_LIKE, str(tmp_path)]


@pytest.mark.parametrize("operation", ["fetch", "checkout", "reset_hard"])
def test_a_ref_that_starts_like_an_option_runs_no_git(
    vendor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    calls = _git_calls(monkeypatch, vendor)
    helper = vendor.cached_repo.GitHelper()

    with pytest.raises(vendor.exceptions.GitCommandError):
        if operation == "fetch":
            helper.fetch(tmp_path, ref=OPTION_LIKE)
        else:
            getattr(helper, operation)(tmp_path, OPTION_LIKE)

    assert calls == []
