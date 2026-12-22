"""Los fallos de CI deben poder leerse sin descargar sus logs de Azure."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "pytest_annotations.py"


def _run(report: Path) -> subprocess.CompletedProcess[str]:
    # El hijo es Python nuestro, pero su codificacion de salida depende de la
    # maquina: con `PYTHONIOENCODING` escribe UTF-8 y sin ella, la pagina de
    # codigos de la consola (cp1252). `-X utf8` la fija, y asi la lectura de
    # abajo acierta siempre en vez de mojibake o `U+FFFD` segu'n la caja.
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), str(report)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def test_reports_failures_and_collection_errors(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text(
        '<testsuites><testsuite tests="4" failures="1" errors="1" skipped="1">'
        '<testcase classname="tests.test_demo" name="test_bad">'
        '<failure message="short">AssertionError: actual != expected\nline 2</failure>'
        '</testcase><testcase name="collection"><error message="ImportError" />'
        '</testcase><testcase name="passed" /><testcase name="skipped">'
        '<skipped message="platform" /></testcase></testsuite></testsuites>',
        encoding="utf-8",
    )
    result = _run(report)
    assert result.returncode == 0
    assert result.stdout.splitlines() == [
        "JUnit aggregate: tests=4 failures=1 errors=1 skipped=1",
        "::error title=tests.test_demo%3A%3Atest_bad::AssertionError: actual != expected%0Aline 2",
        "::error title=collection::ImportError",
    ]


def test_escapes_workflow_commands(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text(
        '<testsuite tests="1" failures="1" errors="0" skipped="0">'
        '<testcase name="test[x,y:50%]">'
        "<failure>50%\n::notice::not a command</failure></testcase></testsuite>",
        encoding="utf-8",
    )
    result = _run(report)
    assert result.returncode == 0
    assert result.stdout.splitlines() == [
        "JUnit aggregate: tests=1 failures=1 errors=0 skipped=0",
        "::error title=test[x%2Cy%3A50%25]::50%25%0A::notice::not a command",
    ]


def test_restricted_stdout_encoding_preserves_annotations(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text(
        '<testsuite tests="1" failures="1" errors="0" skipped="0">'
        '<testcase classname="tests.test_demo" name="test_bad">'
        "<failure>DPAPI falló: \ufffd\n50% and ::notice::text</failure>"
        "</testcase></testsuite>",
        encoding="utf-8",
    )
    entorno = dict(os.environ)
    entorno["PYTHONIOENCODING"] = "cp1252"

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(report)],
        env=entorno,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    assert result.stdout.decode("utf-8").splitlines() == [
        "JUnit aggregate: tests=1 failures=1 errors=0 skipped=0",
        "::error title=tests.test_demo%3A%3Atest_bad::"
        "DPAPI falló: \ufffd%0A50%25 and ::notice::text",
    ]


def test_success_emits_no_errors(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text(
        '<testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase name="ok" /></testsuite>',
        encoding="utf-8",
    )
    result = _run(report)
    assert result.returncode == 0
    assert result.stdout == "JUnit aggregate: tests=1 failures=0 errors=0 skipped=0\n"


def test_success_prints_exact_zero_skip_aggregate(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text(
        '<testsuites tests="12" failures="0" errors="0" skipped="0">'
        '<testsuite><testcase name="ok" /></testsuite></testsuites>',
        encoding="utf-8",
    )
    result = _run(report)
    assert result.returncode == 0
    assert result.stdout == "JUnit aggregate: tests=12 failures=0 errors=0 skipped=0\n"


def test_failure_aggregates_do_not_mask_pytest_result(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text(
        '<testsuite tests="9" failures="2" errors="1" skipped="3">'
        '<testcase name="bad"><failure>broken</failure></testcase></testsuite>',
        encoding="utf-8",
    )
    result = _run(report)
    assert result.returncode == 0
    assert result.stdout.splitlines() == [
        "JUnit aggregate: tests=9 failures=2 errors=1 skipped=3",
        "::error title=bad::broken",
    ]


def test_malformed_report_is_actionable(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text("<testsuite><testcase></testsuite>", encoding="utf-8")
    result = _run(report)
    assert result.returncode == 1
    assert result.stdout == (
        "::error::No se pudo leer el informe JUnit; revisar el XML generado.\n"
    )
    assert result.stderr == ""


def test_aggregate_attributes_are_required(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text('<testsuite><testcase name="ok" /></testsuite>', encoding="utf-8")
    result = _run(report)
    assert result.returncode == 1
    assert result.stdout == (
        "::error::No se pudo leer el informe JUnit; revisar el XML generado.\n"
    )
    assert result.stderr == ""


def test_multiple_complete_aggregates_are_ambiguous(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text(
        '<testsuites tests="12" failures="0" errors="0" skipped="0">'
        '<testsuite tests="1" failures="0" errors="0" skipped="0">'
        '<testcase name="ok" /></testsuite></testsuites>',
        encoding="utf-8",
    )
    result = _run(report)
    assert result.returncode == 1
    assert result.stdout == (
        "::error::No se pudo leer el informe JUnit; revisar el XML generado.\n"
    )
    assert "JUnit aggregate:" not in result.stdout
    assert result.stderr == ""


def test_unsupported_root_is_rejected_with_aggregate_attributes(tmp_path: Path) -> None:
    report = tmp_path / "pytest.xml"
    report.write_text(
        '<document tests="12" failures="0" errors="0" skipped="0">'
        '<testcase name="ok" /></document>',
        encoding="utf-8",
    )
    result = _run(report)
    assert result.returncode == 1
    assert result.stdout == (
        "::error::No se pudo leer el informe JUnit; revisar el XML generado.\n"
    )
    assert "JUnit aggregate:" not in result.stdout
    assert result.stderr == ""


def test_missing_report_is_not_silently_successful(tmp_path: Path) -> None:
    result = _run(tmp_path / "missing.xml")
    assert result.returncode == 1
    assert "::error::No se generó" in result.stdout
    assert "JUnit aggregate:" not in result.stdout
