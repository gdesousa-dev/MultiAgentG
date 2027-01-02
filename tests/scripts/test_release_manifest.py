"""P-029 (part b): every release carries artifact, sha256, version, tag, commit,
notes and verification instructions (owner decision of 2026-11-07: no commercial
Authenticode certificate, and its absence does not block a release).

These tests run `scripts/release-manifest.ps1` (ADR-0064: running it, not only
reading it) and check three things:

- the bundle is written with all seven things, and it is NOT written when one of
  the four proven values (sha256, version, tag, commit) is missing or malformed;
- the pre-publish gate (`-Verify`) fails on a release that lacks any of them or
  whose artifact no longer matches its recorded hash;
- the verification instructions are EXECUTED, not read: the command printed in
  the notes recomputes the hash and detects a tampered artifact.
"""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ARTIFACT_NAME = "setup-MultiAgentG-online-6.2.589.exe"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
PAYLOAD = b"MultiAgentG release bundle payload\n" * 37


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _script_path() -> Path:
    return _repo_root() / "scripts" / "release-manifest.ps1"


def _product_version() -> str:
    datos = tomllib.loads((_repo_root() / "pyproject.toml").read_text(encoding="utf-8"))
    return str(datos["project"]["version"])


def _powershell() -> str:
    """The shell the release script is run with: PowerShell 7 when the machine
    has it, the one Windows ships otherwise."""
    for name in ("pwsh", "powershell"):
        found = shutil.which(name)
        if found:
            return found
    pytest.fail("neither pwsh nor powershell is on PATH; these tests need one")


@pytest.mark.parametrize(
    ("installed", "chosen"),
    [(("pwsh", "powershell"), "pwsh"), (("powershell",), "powershell")],
)
def test_powershell_seven_is_preferred(monkeypatch, installed, chosen):
    monkeypatch.setattr(
        shutil, "which", lambda name: name if name in installed else None
    )
    assert _powershell() == chosen


def test_a_machine_without_powershell_fails_instead_of_skipping(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(pytest.fail.Exception, match="pwsh"):
        _powershell()


def _sha256sum() -> str | None:
    """A `sha256sum` for the GNU instruction: `PATH` first, Git for Windows
    after (the same machine the `sh` helper of `sh_de_git.py` looks at)."""
    en_ruta = shutil.which("sha256sum")
    if en_ruta is not None:
        return en_ruta
    for ruta in (
        r"C:\Program Files\Git\usr\bin\sha256sum.exe",
        r"C:\Program Files (x86)\Git\usr\bin\sha256sum.exe",
    ):
        if Path(ruta).is_file():
            return ruta
    return None


def _entorno() -> dict[str, str]:
    # PowerShell 7 sends telemetry unless this variable is 1 (P-074): the tests
    # that spawn it neither send it nor leave a `telemetry.uuid` behind.
    return {
        **os.environ,
        "POWERSHELL_TELEMETRY_OPTOUT": "1",
    }


def _run(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=None if cwd is None else str(cwd),
        env=_entorno(),
        text=True,
        errors="replace",
        capture_output=True,
        check=False,
    )


def _fenced(texto: str, lang: str) -> str:
    patron = re.compile("```" + lang + r"[^\n]*\n(.*?)```", re.DOTALL)
    encontrado = patron.search(texto)
    assert encontrado, f"the notes lost their {lang} command"
    return encontrado.group(1).strip()


def _generate(
    tmp_path: Path,
    artifact: Path | None = None,
    commit: str = COMMIT,
    version: str | None = None,
    tag: str | None = None,
) -> tuple[Path, Path, Path]:
    """Run the generator on a dummy artifact; return (artifact, release dir,
    manifest)."""
    release = tmp_path / "release"
    release.mkdir()
    if artifact is None:
        artifact = release / ARTIFACT_NAME
        artifact.write_bytes(PAYLOAD)
    args = [
        _powershell(),
        "-NoProfile",
        "-File",
        str(_script_path()),
        "-Artifact",
        str(artifact),
        "-Commit",
        commit,
        "-Output",
        str(release),
    ]
    if version is not None:
        args += ["-Version", version]
    if tag is not None:
        args += ["-Tag", tag]
    result = _run(args)
    assert result.returncode == 0, result.stdout + result.stderr
    version_efectiva = version or _product_version()
    manifest = release / f"release-{version_efectiva}.json"
    assert manifest.is_file(), result.stdout + result.stderr
    return artifact, release, manifest


def _leer_manifest(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8"))


def _verify(release: Path, manifest: Path) -> subprocess.CompletedProcess[str]:
    return _run(
        [
            _powershell(),
            "-NoProfile",
            "-File",
            str(_script_path()),
            "-Verify",
            "-Manifest",
            str(manifest),
        ]
    )


def test_the_release_bundle_carries_the_seven_things(tmp_path: Path) -> None:
    """The owner's P-029: artifact, sha256, version, tag, commit, notes and the
    instructions to check the download, all of them on disk."""
    version = _product_version()
    _, release, manifest_path = _generate(tmp_path)
    manifest = _leer_manifest(manifest_path)

    assert manifest["artifact"] == ARTIFACT_NAME
    assert manifest["sha256"] == hashlib.sha256(PAYLOAD).hexdigest()
    assert manifest["version"] == version
    assert manifest["tag"] == f"v{version}"
    assert manifest["commit"] == COMMIT

    notas = release / str(manifest["notes"])
    checksums = release / str(manifest["checksums"])
    assert notas.is_file()
    assert checksums.read_text(encoding="utf-8") == (
        f"{manifest['sha256']}  {ARTIFACT_NAME}\n"
    )

    texto = notas.read_text(encoding="utf-8")
    for item in (
        manifest["sha256"],
        version,
        f"v{version}",
        COMMIT,
        str(manifest["verification"]["windows_powershell"]),
        str(manifest["verification"]["gnu_coreutils"]),
    ):
        assert item in texto, item
    assert "Authenticode" in texto


@pytest.mark.parametrize(
    ("kwargs", "mensaje"),
    [
        ({"tag": "release-1"}, "tag"),
        ({"version": "seis-punto-dos"}, "version"),
        ({"commit": "0123"}, "commit"),
    ],
)
def test_nothing_is_written_when_a_proven_value_is_wrong(
    tmp_path: Path, kwargs: dict[str, str], mensaje: str
) -> None:
    """An artifact cannot be published without its hash, version, tag or
    commit: the generator fails before writing the bundle."""
    release = tmp_path / "release"
    release.mkdir()
    artifact = release / ARTIFACT_NAME
    artifact.write_bytes(PAYLOAD)

    args = [
        _powershell(),
        "-NoProfile",
        "-File",
        str(_script_path()),
        "-Artifact",
        str(artifact),
        "-Commit",
        COMMIT,
        "-Output",
        str(release),
    ]
    for clave, valor in kwargs.items():
        args += [f"-{clave}", valor]
    result = _run(args)

    assert result.returncode != 0
    assert mensaje in (result.stdout + result.stderr).lower()
    assert list(release.glob("release-*.json")) == []
    assert list(release.glob("release-notes-*.md")) == []


def test_an_artifact_that_does_not_exist_has_no_sha256(tmp_path: Path) -> None:
    release = tmp_path / "release"
    release.mkdir()
    falta = release / ARTIFACT_NAME
    args = [
        _powershell(),
        "-NoProfile",
        "-File",
        str(_script_path()),
        "-Artifact",
        str(falta),
        "-Commit",
        COMMIT,
        "-Output",
        str(release),
    ]
    result = _run(args)

    assert result.returncode != 0
    assert "sha256" in (result.stdout + result.stderr).lower()
    assert list(release.glob("release-*.json")) == []


@pytest.mark.parametrize("campo", ["artifact", "sha256", "version", "tag", "commit"])
def test_verify_fails_if_the_release_lacks_one_of_them(
    tmp_path: Path, campo: str
) -> None:
    _, _, manifest_path = _generate(tmp_path)
    manifest = _leer_manifest(manifest_path)
    del manifest[campo]
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    result = _verify(manifest_path.parent, manifest_path)

    assert result.returncode != 0
    assert campo in (result.stdout + result.stderr).lower()


def test_verify_accepts_the_complete_release(tmp_path: Path) -> None:
    _, release, manifest = _generate(tmp_path)

    result = _verify(release, manifest)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout


def test_verify_fails_if_the_artifact_changed_afterwards(tmp_path: Path) -> None:
    artifact, release, manifest = _generate(tmp_path)
    artifact.write_bytes(PAYLOAD + b"tampered")

    result = _verify(release, manifest)

    assert result.returncode != 0
    assert "sha256" in (result.stdout + result.stderr).lower()


def test_the_verification_instructions_are_executed_not_read(tmp_path: Path) -> None:
    """The command the notes tell the user to run recomputes the hash, and a
    tampered artifact no longer matches the published one."""
    artifact, release, manifest_path = _generate(tmp_path)
    manifest = _leer_manifest(manifest_path)
    published = str(manifest["sha256"])
    texto = (release / str(manifest["notes"])).read_text(encoding="utf-8")

    comando = _fenced(texto, "powershell")
    assert ARTIFACT_NAME in comando
    assert "SHA256" in comando

    resultado = _run([_powershell(), "-NoProfile", "-Command", comando], cwd=release)
    assert resultado.returncode == 0, resultado.stdout + resultado.stderr
    assert published.upper() in resultado.stdout.upper()

    artifact.write_bytes(PAYLOAD + b"tampered")
    alterado = _run([_powershell(), "-NoProfile", "-Command", comando], cwd=release)
    assert published.upper() not in alterado.stdout.upper()

    sha = _sha256sum()
    if sha is None:
        pytest.skip("sha256sum is not available on this platform")
    artifact.write_bytes(PAYLOAD)
    comando_gnu = shlex.split(_fenced(texto, "bash"))
    bueno = _run([sha, *comando_gnu[1:]], cwd=release)
    assert bueno.returncode == 0, bueno.stdout + bueno.stderr
    assert "OK" in bueno.stdout

    artifact.write_bytes(PAYLOAD + b"otra vez")
    malo = _run([sha, *comando_gnu[1:]], cwd=release)
    assert malo.returncode != 0
    assert "FAILED" in (malo.stdout + malo.stderr).upper()


def test_build_setup_writes_the_release_bundle(tmp_path: Path) -> None:
    """build-setup.ps1 must call the manifest generator with the resolved
    commit, so a built installer never lacks its traceability."""
    texto = (_repo_root() / "scripts" / "build-setup.ps1").read_text(encoding="utf-8")

    assert "release-manifest.ps1" in texto
    assert "-Artifact $setup.FullName" in texto
    assert "-Commit $commit" in texto
    # The generated script's parameters are English (-Notes, not -Notas): a
    # renamed parameter here used to fail only at build time.
    assert "-Notes $Notas" in texto
    assert "git rev-list -n 1 $Ref" in texto
    assert "Version:    $Ref" not in texto
