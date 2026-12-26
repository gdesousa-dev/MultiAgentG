"""Git ignores the files that usually hold secrets, and keeps their examples."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _ignored(path: str) -> bool:
    done = subprocess.run(
        ["git", "-C", str(ROOT), "check-ignore", "--no-index", "-q", path],
        capture_output=True,
        check=False,
    )
    assert done.returncode in (0, 1), done.stderr
    return done.returncode == 0


@pytest.mark.parametrize(
    "path",
    [".env", ".env.local", "deploy/.env.production", "server.pem", "certs/tls.key"],
)
def test_secret_files_are_ignored(path):
    assert _ignored(path)


@pytest.mark.parametrize("path", [".env.example", "deploy/.env.sample"])
def test_env_examples_can_be_tracked(path):
    assert not _ignored(path)
