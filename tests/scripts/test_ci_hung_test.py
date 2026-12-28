"""A test that hangs ends by itself and says which one it was, with its stack."""

import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_suite_has_a_limit_per_test() -> None:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    options = config["tool"]["pytest"]["ini_options"]

    # Above the longest deadline a probe reports by itself (600 s), and far
    # below the limit of the CI job.
    assert options["timeout"] == 900
    assert options["timeout_method"] == "thread"
    assert options["faulthandler_timeout"] < options["timeout"]


def test_a_hung_test_is_named_with_its_stack(tmp_path: Path) -> None:
    (tmp_path / "test_hung.py").write_text(
        "import time\n\n\ndef test_that_hangs():\n    time.sleep(60)\n",
        encoding="utf-8",
    )
    options = ["-n", "1", "-o", "addopts=", "-o", "timeout=4"]
    options += ["-o", "faulthandler_timeout=2"]
    options += ["-o", "timeout_method=thread", "-p", "no:cacheprovider"]
    options.append(f"--basetemp={tmp_path / 'bt'}")

    run = subprocess.run(
        [sys.executable, "-m", "pytest", "test_hung.py", *options],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )

    output = run.stdout + run.stderr
    assert run.returncode != 0, output
    assert "test_hung.py::test_that_hangs" in output
    assert "line 5 in test_that_hangs" in output
