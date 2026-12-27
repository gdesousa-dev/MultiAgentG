"""`scripts/ci.sh` and `scripts/ci.ps1`, run as a developer runs them.

Each test copies a script into a small repository, puts a stand-in `uv` on `PATH` and
looks at the exit code, at the output and at what the stand-in was asked to do.

The tests of `ci.ps1` carry `ci_ps1` in their name, because
`test_telemetria_powershell.py` selects them by it. Starting PowerShell is slow, so
several calls that need the same setting share one process (`Bench.calls`).
"""

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.multiagentg.plazos import PLAZO_PROCESO_S
from tests.multiagentg.sh_de_git import sh_del_sistema

ROOT = Path(__file__).resolve().parents[2]
WINDOWS = os.name == "nt"

IDS = ["suppressions", "ruff-format", "ruff-check", "ty", "pytest"]
UV_COMMANDS = [
    "run ruff format",
    "run ruff check --fix",
    "run ty check",
    "run pytest -v --tb=short",
]
# In pieces, because the repository's own gate searches this file as well.
FORBIDDEN = [
    "# type: " + "ignore",
    "# ty: " + "ignore",
    "from __future__ import " + "annotations",
]
CALL_MARK = "-- call --"


@dataclass(frozen=True)
class Outcome:
    code: int
    out: str
    err: str

    @property
    def commands(self) -> list[str]:
        """The commands the script announced, in order."""
        return [line[2:] for line in self.out.splitlines() if line.startswith("+ ")]

    @property
    def claims_success(self) -> bool:
        return "passed" in self.out + self.err


@dataclass(frozen=True)
class Options:
    """One call, before it is written the way each script wants it."""

    only: list[str] = field(default_factory=list)
    skip: list[str] = field(default_factory=list)
    dry_run: bool = False
    help: bool = False
    raw: list[str] = field(default_factory=list)

    def for_sh(self) -> list[str]:
        words = [word for name in self.only for word in ("--only", name)]
        words += [word for name in self.skip for word in ("--skip", name)]
        words += ["--dry-run"] * self.dry_run + ["--help"] * self.help
        return words + self.raw

    def for_powershell(self) -> list[str]:
        words = ["-Only", ",".join(self.only)] if self.only else []
        words += ["-Skip", ",".join(self.skip)] if self.skip else []
        words += ["-DryRun"] * self.dry_run + ["-Help"] * self.help
        return words + self.raw


class Bench:
    """A repository with one of the scripts, a stand-in `uv` and a private `PATH`."""

    def __init__(self, folder: Path, script: str, interpreter: str) -> None:
        self.interpreter = interpreter
        self.is_sh = script == "ci.sh"
        self.repository = folder / "a repository"
        self.elsewhere = folder / "elsewhere"
        self.stand_in = folder / "stand-in"
        self.log = folder / "uv.log"
        for new in (self.repository / "scripts", self.elsewhere, self.stand_in):
            new.mkdir(parents=True)

        git = shutil.which("git")
        assert git, "these tests need git"
        self.script = self.repository / "scripts" / script
        # As git checks it out on this platform: with CRLF on Windows.
        source = (ROOT / "scripts" / script).read_text(encoding="utf-8")
        self.script.write_text(source, encoding="utf-8", newline=os.linesep)
        self.write("harmless.py", "VALUE = 1\n")

        self.environment = {
            name: value
            for name, value in os.environ.items()
            if not name.upper().startswith("GIT_") and name.upper() != "PATH"
        } | {
            "GIT_CEILING_DIRECTORIES": str(folder),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "HOME": str(folder),
            "POWERSHELL_TELEMETRY_OPTOUT": "1",
            "UV_STAND_IN_LOG": str(self.log),
        }
        self.path = self._path_without_uv(folder, git)
        self._write_stand_in()
        self.set_uv(True)
        subprocess.run(
            [git, "init", "--quiet", str(self.repository)],
            env=self.environment,
            check=True,
            timeout=PLAZO_PROCESO_S,
        )

    def _path_without_uv(self, folder: Path, git: str) -> str:
        """A `PATH` with `git` and the shell's own needs, whatever else is installed."""
        if not WINDOWS:
            # `git` often shares its folder with everything else.
            tools = folder / "tools"
            tools.mkdir()
            (tools / "git").symlink_to(git)
            return str(tools)
        system = Path(os.environ["SYSTEMROOT"]) / "System32"
        folders = [str(Path(git).parent), str(system)]
        assert shutil.which("uv", path=os.pathsep.join(folders)) is None
        return os.pathsep.join(folders)

    def _write_stand_in(self) -> None:
        for_sh = self.stand_in / "uv"
        for_sh.write_text(
            "#!/bin/sh\n"
            'printf \'%s\\n\' "$*" >> "$UV_STAND_IN_LOG"\n'
            'if [ "$*" = "${UV_STAND_IN_FAILS-}" ]; then exit 7; fi\n',
            encoding="utf-8",
            newline="\n",
        )
        for_sh.chmod(0o755)
        if WINDOWS:
            (self.stand_in / "uv.cmd").write_text(
                "@echo off\n"
                '>>"%UV_STAND_IN_LOG%" echo %*\n'
                'if "%*"=="%UV_STAND_IN_FAILS%" exit /b 7\n'
                "exit /b 0\n",
                encoding="ascii",
                newline="\r\n",
            )

    def set_uv(self, present: bool) -> None:
        folders = [str(self.stand_in), self.path] if present else [self.path]
        self.environment["PATH"] = os.pathsep.join(folders)

    def fail_on(self, command: str) -> None:
        self.environment["UV_STAND_IN_FAILS"] = command

    def write(self, name: str, text: str) -> None:
        file = self.repository / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    @property
    def launched(self) -> list[str]:
        """What the stand-in has been asked to do so far."""
        if not self.log.exists():
            return []
        lines = self.log.read_text(encoding="utf-8").splitlines()
        return [line.strip() for line in lines]

    def _start(self, *arguments: str, cwd: Path) -> Outcome:
        done = subprocess.run(
            [self.interpreter, *arguments],
            cwd=cwd,
            env=self.environment,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=PLAZO_PROCESO_S,
        )
        return Outcome(done.returncode, done.stdout, done.stderr)

    def run(self, options: Options | None = None) -> Outcome:
        """One call, with the script's file given to the interpreter."""
        options = options or Options()
        if self.is_sh:
            return self._start(str(self.script), *options.for_sh(), cwd=self.repository)
        return self._start(
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.script),
            *options.for_powershell(),
            cwd=self.repository,
        )

    def calls(self, *several: Options) -> list[Outcome]:
        """Calls one after another from another folder; PowerShell starts only once.

        There the calls are typed as at a prompt, so a comma list arrives as an array.
        """
        if self.is_sh:
            return [
                self._start(str(self.script), *options.for_sh(), cwd=self.elsewhere)
                for options in several
            ]
        lines = []
        for options in several:
            words = " ".join(options.for_powershell())
            lines += [
                f"[Console]::Error.WriteLine('{CALL_MARK}')",
                f"& '{self.script}' {words}",
                f"'{CALL_MARK}' + $LASTEXITCODE",
            ]
        lines.append("(Get-Location).ProviderPath")
        whole = self._start(
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            "; ".join(lines),
            cwd=self.elsewhere,
        )
        outcomes = []
        rest = whole.out
        for err in whole.err.split(CALL_MARK)[1:]:
            out, _, rest = rest.partition(CALL_MARK)
            code, _, rest = rest.partition("\n")
            outcomes.append(Outcome(int(code), out, err))
        assert len(outcomes) == len(several), whole
        assert Path(rest.strip()) == self.elsewhere, "the caller lost their folder"
        return outcomes


def _bench(folder: Path, program: str) -> Bench:
    interpreter = sh_del_sistema() if program == "sh" else shutil.which(program)
    if interpreter is None:
        pytest.skip(f"{program} is not installed")
    script = "ci.sh" if program == "sh" else "ci.ps1"
    return Bench(folder, script, interpreter)


@pytest.fixture(params=["sh", "pwsh"], ids=["ci_sh", "ci_ps1"])
def bench(request, tmp_path) -> Bench:
    return _bench(tmp_path, request.param)


def test_without_options_every_check_runs_in_order(bench):
    outcome = bench.run()
    assert outcome.code == 0, outcome
    assert outcome.claims_success
    assert bench.launched == UV_COMMANDS
    assert outcome.commands[0].startswith("git grep --untracked -nE ")
    assert outcome.commands[1:] == [f"uv {command}" for command in UV_COMMANDS]
    announced = [
        re.sub(r"[^a-z-]", "", line)
        for line in outcome.out.splitlines()
        if not line.startswith("+ ")
    ]
    assert [line for line in announced if line in IDS] == IDS


@pytest.mark.parametrize(
    "program",
    [
        pytest.param("sh", id="ci_sh"),
        pytest.param("pwsh", id="ci_ps1"),
        *([pytest.param("powershell", id="ci_ps1-5.1")] if WINDOWS else []),
    ],
)
def test_the_first_failure_stops_the_run_with_the_code_of_the_tool(program, tmp_path):
    bench = _bench(tmp_path, program)
    bench.fail_on("run ruff check --fix")
    outcome = bench.run(Options(only=["ty", "ruff-check", "suppressions"]))
    assert outcome.code == 7, outcome
    assert bench.launched == ["run ruff check --fix"]
    assert len(outcome.commands) == 2, "the search runs too, and before the tool"
    assert not outcome.claims_success
    assert outcome.err.strip()


def test_only_and_skip_select_and_the_order_stays(bench):
    selection = Options(only=["pytest", "ty", "ruff-format"], skip=["ty", "ruff-check"])
    outcome = bench.run(selection)
    assert outcome.code == 0, outcome
    assert bench.launched == ["run ruff format", "run pytest -v --tb=short"]
    assert len(outcome.commands) == 2


def test_what_can_be_done_without_uv(bench):
    bench.set_uv(False)
    allowed = f"{FORBIDDEN[0]}\n{FORBIDDEN[1]}\n{FORBIDDEN[2]}\n"
    bench.write(".gitignore", "generated/\n")
    bench.write("vendor/package/module.py", allowed)
    bench.write("generated/module.py", allowed)
    bench.write("notes.md", allowed)
    bench.write("capitals.py", allowed.upper())

    dry, real, search, usage = bench.calls(
        Options(dry_run=True),
        Options(),
        Options(only=["suppressions"]),
        Options(help=True),
    )

    assert dry.code == 0, dry
    assert dry.commands[1:] == [f"uv {command}" for command in UV_COMMANDS]
    pattern = "|".join(FORBIDDEN)
    assert dry.commands[0] == (
        f"git grep --untracked -nE '{pattern}' -- '*.py' ':(exclude)vendor'"
    )

    assert real.code != 0
    assert real.commands == [], "it has to stop before the first check"
    assert "uv" in real.err
    assert "https://" in real.err
    assert not real.claims_success

    assert search.code == 0, search
    assert len(search.commands) == 1
    assert search.claims_success

    assert usage.code == 0, usage
    assert all(name in usage.out for name in IDS)
    assert "canvas" in usage.out
    assert "dependencias" in usage.out
    assert usage.commands == []
    assert bench.launched == []


def test_forbidden_texts_are_found_from_any_folder(bench):
    names = ["first.py", "deep/er/second.py", "src/vendor/third.py"]
    for name, text in zip(names, FORBIDDEN, strict=True):
        bench.write(name, f"VALUE = 1\nOTHER = 2  {text}\n")
    [outcome] = bench.calls(Options())
    assert outcome.code == 1, outcome
    for name, text in zip(names, FORBIDDEN, strict=True):
        assert f"{name}:2:OTHER = 2  {text}" in outcome.out
    assert "harmless.py" not in outcome.out
    assert outcome.err.strip()
    assert not outcome.claims_success
    assert bench.launched == []


def test_a_search_that_cannot_run_is_a_failure(bench):
    shutil.rmtree(bench.repository / ".git", onexc=_make_writable_and_retry)
    outcome = bench.run(Options(only=["suppressions"]))
    assert outcome.code != 0
    assert outcome.err.strip()
    assert not outcome.claims_success


def _make_writable_and_retry(function, path, _error) -> None:
    os.chmod(path, 0o700)
    function(path)


def test_a_wrong_request_runs_nothing(bench):
    unknown = [
        Options(only=["playwright"]),
        Options(only=["ty"], skip=["playwright"]),
        Options(only=["ty", "playwright"]),
    ]
    empty = [Options(only=["ty"], skip=["ty"]), Options(skip=IDS)]
    strange = [Options(only=["ty"], raw=["-Bogus"]), Options(raw=["ty"])]
    if bench.is_sh:
        strange += [Options(raw=["--only"]), Options(raw=["--skip"])]
        lacking = ["--only", "--skip"]
    else:
        strange += [Options(raw=["-Only"]), Options(raw=["-Skip", "-DryRun"])]
        strange += [Options(only=["ty"], raw=["-Only", "ty"])]
        lacking = ["-Only", "-Skip", "-Only"]
    outcomes = bench.calls(*unknown, *empty, *strange)
    for outcome in outcomes:
        assert outcome.code != 0, outcome
        assert outcome.err.strip(), outcome
        assert outcome.commands == [], outcome
        assert not outcome.claims_success, outcome
        # Plain text: none of what PowerShell adds to an error of its own.
        assert "CategoryInfo" not in outcome.err
        assert "\x1b[" not in outcome.err
    for outcome in outcomes[: len(unknown)]:
        assert "playwright" in outcome.err
        assert all(name in outcome.err for name in IDS)
    bogus = outcomes[len(unknown) + len(empty)]
    assert "-Bogus" in bogus.err
    assert "usage" in (bogus.out + bogus.err).lower()
    for outcome, option in zip(outcomes[-len(lacking) :], lacking, strict=True):
        assert option in outcome.err, outcome
    assert bench.launched == []


def test_ci_sh_is_tracked_as_executable():
    listed = subprocess.run(
        ["git", "ls-files", "--stage", "scripts/ci.sh"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        timeout=PLAZO_PROCESO_S,
    )
    assert listed.stdout.startswith("100755 ")


def test_ci_ps1_is_ascii():
    """Windows PowerShell 5.1 reads a file without a mark in the local code page."""
    assert (ROOT / "scripts" / "ci.ps1").read_bytes().isascii()
