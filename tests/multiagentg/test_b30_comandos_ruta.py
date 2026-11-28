"""The command surface is really mounted and authenticates by itself (B-30, P-114).

A route that answers a refusal instead of 404 is what P-114 demands: without a
credential the answer is 401, never a route nobody hung. Here the route is the real
one, mounted by `create_app` with the vendor, and what it answers with the
credential is the real catalog read from a project layer built for the test.

The MCP-prompts route is not exercised against a live server here: what it needs
from one is read by `infrastructure/agent_server/mcp_prompts.py`, whose own tests
(`tests/multiagentg/test_b30_comandos.py`) use a controlled fake server. What is
measured here is the seam: it exists, it authenticates, and with no server
configured it answers the empty menu instead of failing.
"""

from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

TOKEN = "t" * 32
BEARER = {"Authorization": "Bearer " + TOKEN}

#: A project whose `.mag/comandos/` declares one command with model, agent and
#: subagent, next to the instructions that reference it.
PLANTILLA = """---
description: despliega el proyecto
agent: build
model: opus
subagent: auditor
---
Despliega $ARGUMENTS.
"""


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """The app over a state and a project built for this test, and a test client."""
    from fastapi.testclient import TestClient

    from multiagentg.infrastructure.agent_server import create_app

    estado = tmp_path / "estado"
    trabajo = tmp_path / "trabajo"
    (estado / "agente").mkdir(parents=True)
    (trabajo / ".mag" / "comandos").mkdir(parents=True)
    (trabajo / ".mag" / "comandos" / "desplegar.md").write_text(
        PLANTILLA, encoding="utf-8"
    )
    monkeypatch.setenv("MULTIAGENTG_HOME", str(estado))
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str((estado / "agente").resolve()))
    (estado / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "bypass"\n', encoding="utf-8"
    )
    app = create_app(
        auth_token=TOKEN, workspace_path=trabajo, conversations_path=estado
    )
    with TestClient(
        app,
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        raise_server_exceptions=False,
    ) as c:
        yield c


def test_sin_credencial_es_un_401_y_no_un_404(cliente):
    """P-114: the route is mounted, and mounting it is what refuses the caller."""
    assert cliente.get("/api/comandos").status_code == 401
    assert cliente.get("/api/comandos/mcp").status_code == 401


def test_con_credencial_la_ruta_contesta(cliente):
    r = cliente.get("/api/comandos", headers=BEARER)
    assert r.status_code == 200
    assert isinstance(r.json()["comandos"], list)


def test_la_ruta_de_prompts_contesta_con_lo_que_hay(cliente):
    r = cliente.get("/api/comandos/mcp", headers=BEARER)
    assert r.status_code == 200
    # No server is configured in this state, so the menu is empty instead of
    # failing: one server that is down must not break the surface.
    assert r.json()["prompts"] == []


def test_un_origen_ajeno_no_entra_ni_con_credencial(cliente):
    r = cliente.get(
        "/api/comandos", headers={**BEARER, "Origin": "https://tercero.invalid"}
    )
    assert r.status_code in (401, 403)
