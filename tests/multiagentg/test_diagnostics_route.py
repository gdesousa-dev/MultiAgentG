"""The diagnostic routes of a running server and the command that asks them."""

import asyncio
import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.agent_server import (
    agent_server,
    diagnostics_route,
    diagnostics_sources,
    mag_api,
)
from multiagentg.infrastructure.logs import bitacora
from multiagentg.presentation import cli

HEADERS = {"Authorization": "Bearer t", "host": "127.0.0.1"}
SENTINEL = "sk-" + "s" * 24
HEAP = "/api/debug/heap-dump"
CPU = "/api/debug/cpu-profile"


@pytest.fixture
def server(tmp_path, monkeypatch):
    state = tmp_path / "state"
    system = tmp_path / "system"
    state.mkdir()
    system.mkdir()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(state))
    monkeypatch.setattr(managed_config, "current_system_directory", lambda: system)
    environment: dict[str, str] = {}
    monkeypatch.setattr(diagnostics_sources, "environment", lambda: environment)
    monkeypatch.setattr(diagnostics_route, "clock", lambda: 1700000000.9)
    (state / "prefs.toml").write_text(
        "[diagnostics]\nenabled = true\n", encoding="utf-8"
    )
    app = agent_server.create_app(auth_token="t")
    app.state.conversation_service = SimpleNamespace(
        _event_services={}, _conversation_records={}
    )
    return SimpleNamespace(
        app=app,
        state=state,
        environment=environment,
        client=TestClient(app, client=("127.0.0.1", 50000)),
    )


def test_a_heap_capture_is_published_in_the_default_folder(server):
    answer = server.client.post(HEAP, headers=HEADERS)

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert list(body) == ["path", "format", "pid", "size_bytes"]
    name = f"heap-{os.getpid()}-1700000000.heap.json"
    path = server.state / "diagnostics" / name
    assert os.path.samefile(body["path"], path)
    assert body["format"] == "heap-json-v1"
    assert body["size_bytes"] == path.stat().st_size
    assert json.loads(path.read_bytes())["pid"] == os.getpid()


def test_the_same_second_collides_and_keeps_the_first(server):
    first = server.client.post(HEAP, headers=HEADERS).json()["path"]
    before = Path(first).read_bytes()

    answer = server.client.post(HEAP, headers=HEADERS)

    assert answer.status_code == 409
    assert list(answer.json()) == ["detail"]
    assert Path(first).read_bytes() == before


@pytest.mark.parametrize("directory", ["relative", "~/x"])
def test_a_refused_directory_is_400(server, directory):
    answer = server.client.post(HEAP, headers=HEADERS, params={"directory": directory})

    assert answer.status_code == 400
    assert list(answer.json()) == ["detail"]


def test_a_body_is_refused(server):
    answer = server.client.post(HEAP, headers=HEADERS, json={"enabled": True})

    assert answer.status_code == 400


def test_a_failed_capture_is_500_and_says_nothing(server, monkeypatch):
    def boom(*args):
        raise RuntimeError(SENTINEL)

    monkeypatch.setattr(diagnostics_route.heap.tracemalloc, "take_snapshot", boom)

    answer = server.client.post(HEAP, headers=HEADERS)

    assert answer.status_code == 500
    assert answer.json() == {"detail": "the capture failed"}
    assert os.listdir(server.state / "diagnostics") == []


def test_a_cpu_profile_is_published_and_one_runs_at_a_time(server, monkeypatch):
    seen = []

    def capture(stop):
        seen.append(threading.current_thread().name)
        # While it samples, another request is answered and refused.
        seen.append(server.client.post(CPU, headers=HEADERS))
        return b"{}"

    monkeypatch.setattr(diagnostics_route.cpu, "capture", capture)
    with server.client:
        answer = server.client.post(CPU, headers=HEADERS)

    assert answer.status_code == 200, answer.text
    name = f"cpu-{os.getpid()}-1700000000.cpuprofile"
    assert Path(answer.json()["path"]).name == name
    assert answer.json()["format"] == "chrome-cpuprofile-v1"
    assert seen[0].startswith("mag-cpu-profile")
    assert seen[1].status_code == 409
    assert seen[1].json() == {"detail": "capture-already-running"}


def test_a_signal_capture_ends_in_a_record(server, caplog):
    captures = server.app.state.mag_diagnostics
    caplog.set_level("INFO", logger="multiagentg.agent_server")

    asyncio.run(captures.asked(server.app, "heap"))
    server.environment["SOME_TOKEN"] = SENTINEL
    asyncio.run(captures.asked(server.app, "heap"))
    captures.running.add("cpu")
    asyncio.run(captures.asked(server.app, "cpu"))

    assert "diagnostic heap capture written" in caplog.text
    assert "residency refused" in caplog.text
    assert "capture-already-running" in caplog.text
    assert SENTINEL not in caplog.text
    # The record names the file, never the folders above it.
    assert str(server.state) not in caplog.text
    name = f"heap-{os.getpid()}-1700000000.heap.json"
    assert os.listdir(server.state / "diagnostics") == [name]


def untouchable(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("reached")

    for owner, name in (
        (diagnostics_route.policy, "enabled_in_force"),
        (diagnostics_sources, "snapshot"),
        (diagnostics_route.publish, "prepare"),
        (diagnostics_route.heap, "capture"),
        (diagnostics_route.cpu, "capture"),
        (diagnostics_route.bitacora, "paquete"),
    ):
        monkeypatch.setattr(owner, name, fail)


def refused_before_anything(state, vendor: bool) -> None:
    app = agent_server.create_app(auth_token="t", approval_token="approve")
    assert app.state.vendor_available is vendor
    client = TestClient(app, client=("127.0.0.1", 50000))
    for headers in (
        {"host": "127.0.0.1"},
        {"host": "127.0.0.1", "Authorization": "Bearer wrong"},
        {"host": "127.0.0.1", "Authorization": "Bearer approve"},
    ):
        for answer in (
            client.post(HEAP, headers=headers, content=b"{not json"),
            client.post(CPU, headers=headers, content=b"{not json"),
            client.get("/api/diagnostico", headers=headers),
        ):
            assert answer.status_code in (401, 403), answer.text
    assert not (state / "diagnostics").exists()


def test_no_credential_is_answered_before_anything(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    monkeypatch.setattr(agent_server, "VENDOR_AVAILABLE", False)
    untouchable(monkeypatch)

    refused_before_anything(tmp_path, vendor=False)


#: The same checks in a process that has the vendored server, which this one may
#: not: it is found at the first import.
_WITH_VENDOR = """
import sys, pytest, test_diagnostics_route as tests
from pathlib import Path
with pytest.MonkeyPatch.context() as patch:
    tests.untouchable(patch)
    tests.refused_before_anything(Path(sys.argv[1]), vendor=True)
"""


def test_the_vendored_app_answers_no_credential_before_anything(tmp_path):
    here = Path(__file__).resolve()
    paths = [here.parents[2] / "src", here.parents[2] / "vendor", here.parent]
    environment = os.environ | {
        "PYTHONPATH": os.pathsep.join(map(str, paths)),
        "MULTIAGENTG_HOME": str(tmp_path),
    }

    done = subprocess.run(
        [sys.executable, "-c", _WITH_VENDOR, str(tmp_path)],
        env=environment,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=300,
        check=False,
    )

    assert done.returncode == 0, done.stderr[-3000:]


@pytest.mark.parametrize("path", [HEAP, "/api/diagnostico"])
def test_without_the_opt_in_nothing_is_captured(server, path):
    (server.state / "prefs.toml").write_text("", encoding="utf-8")
    method = server.client.get if path == "/api/diagnostico" else server.client.post

    answer = method(path, headers=HEADERS)

    assert answer.status_code == 403
    assert answer.json() == {"detail": "diagnostics are not enabled"}
    assert not (server.state / "diagnostics").exists()


def test_a_resident_secret_refuses_before_the_folder_exists(server):
    server.environment["SOME_TOKEN"] = SENTINEL

    answer = server.client.post(HEAP, headers=HEADERS)

    assert answer.status_code == 403
    assert "SOME_TOKEN" in answer.json()["detail"]
    assert SENTINEL not in answer.text
    assert not (server.state / "diagnostics").exists()


def test_without_a_conversation_service_the_residency_is_unknown(server):
    server.app.state.conversation_service = None

    answer = server.client.post(HEAP, headers=HEADERS)

    assert answer.status_code == 403
    assert "residency-unknown" in answer.json()["detail"]


def conversation(server, llm, secrets=()):
    agent = SimpleNamespace(llm=llm, mcp_config={})
    live = SimpleNamespace(
        agent=agent,
        workspace=SimpleNamespace(working_dir=None),
        _state=SimpleNamespace(
            secret_registry=SimpleNamespace(
                secret_sources=dict.fromkeys(secrets), _exported_values={}
            )
        ),
    )
    stored = SimpleNamespace(agent=agent, secrets={}, workspace=None)
    server.app.state.conversation_service._event_services["one"] = SimpleNamespace(
        _conversation=live, stored=stored, credential_bindings={}
    )


class _Unreadable:
    def get_secret_value(self):
        raise AssertionError("the session token was read")


def test_a_model_routed_to_the_server_is_admitted_unread(server):
    conversation(
        server,
        SimpleNamespace(
            model="openai/falso",
            base_url="http://127.0.0.1:4321/v1",
            api_key=_Unreadable(),
            num_retries=0,
        ),
    )
    server.app.state.__dict__["puerto_propio"] = 4321

    assert server.client.post(HEAP, headers=HEADERS).status_code == 200


def test_a_provider_key_refuses_a_capture_and_not_the_log_export(server):
    server.environment["OPENAI_API_KEY"] = SENTINEL
    conversation(
        server,
        SimpleNamespace(
            model="openai/x", base_url="https://api.example.com", api_key=SENTINEL
        ),
    )
    (server.state / "brains.toml").write_text(
        'default_profile = "a"\n[[profiles]]\nname = "a"\nkind = "local"\n'
        'band = "B"\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "x"\n'
        'api_key_env = "OPENAI_API_KEY"\n',
        encoding="utf-8",
    )

    assert server.client.post(HEAP, headers=HEADERS).status_code == 403
    answer = server.client.get("/api/diagnostico", headers=HEADERS)

    assert answer.status_code == 200, answer.text


def test_a_conversation_secret_refuses_the_log_export_too(server):
    conversation(server, None, secrets=["MINE"])

    answer = server.client.get("/api/diagnostico", headers=HEADERS)

    assert answer.status_code == 403
    assert "MINE" in answer.json()["detail"]


def test_the_log_export_is_masked_published_once_and_never_replaced(server):
    run = bitacora.iniciar(server.state)
    bitacora.escribir(run, "server", "key " + SENTINEL)

    answer = server.client.get("/api/diagnostico", headers=HEADERS)

    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"] == "application/zip"
    published = server.state / "diagnostics" / "mag-diagnostico-1700000000.zip"
    assert published.read_bytes() == answer.content
    with zipfile.ZipFile(io.BytesIO(answer.content)) as archive:
        assert "manifest.json" in archive.namelist()
        for name in archive.namelist():
            assert SENTINEL not in archive.read(name).decode()
    again = server.client.get("/api/diagnostico", headers=HEADERS)
    assert again.status_code == 409
    assert published.read_bytes() == answer.content


def test_the_command_export_refuses_an_existing_file(server, tmp_path):
    destination = tmp_path / "out.zip"
    destination.write_bytes(b"earlier")
    out = io.StringIO()
    arguments = cli.build_parser().parse_args(
        ["logs", "--state-dir", str(server.state), "export", str(destination)]
    )

    assert cli._run_logs(arguments, out) == 1
    assert destination.read_bytes() == b"earlier"


def run_debug(monkeypatch, arguments, answer=(200, b""), token="t"):
    """`(code, stdout, the requests sent)` of one `mag debug` command."""
    import httpx

    sent = []

    def post(url, **options):
        sent.append((url, options))
        status, content = answer
        return httpx.Response(status, content=content)

    monkeypatch.setattr(httpx, "post", post)
    if token:
        monkeypatch.setenv("MAG_AUTH_TOKEN", token)
    else:
        monkeypatch.delenv("MAG_AUTH_TOKEN", raising=False)
    out = io.StringIO()
    parsed = cli.build_parser().parse_args(["debug", *arguments])
    return cli._run_debug(parsed, out), out.getvalue(), sent


@pytest.mark.parametrize(("kind", "route"), [("heap", HEAP), ("cpu", CPU)])
def test_the_command_prints_the_path_and_takes_the_token(monkeypatch, kind, route):
    body = {"path": "/s/x", "format": "f", "pid": 1, "size_bytes": 2}

    reply = (200, json.dumps(body).encode())

    code, out, sent = run_debug(monkeypatch, [kind, "--directory", "/s"], reply)

    assert (code, out) == (0, '{"path":"/s/x","format":"f"}\n')
    assert "MAG_AUTH_TOKEN" not in os.environ
    url, options = sent[0]
    assert url.startswith("http://127.0.0.1:") and url.endswith(route)
    assert options["params"] == {"directory": "/s"}
    assert options["headers"] == {"Authorization": "Bearer t"}
    assert options["trust_env"] is False


def test_the_command_says_a_refusal_on_stderr(monkeypatch, capsys):
    refusal = (403, b'{"detail":"diagnostics are not enabled"}')

    code, out, _ = run_debug(monkeypatch, ["heap"], answer=refusal)

    assert (code, out) == (1, "")
    assert "diagnostics are not enabled" in capsys.readouterr().err


def test_the_command_refuses_another_machine_and_a_missing_token(monkeypatch):
    for arguments, token in (
        (["heap", "--server", "http://10.0.0.1:80"], "t"),
        (["heap"], None),
    ):
        code, out, sent = run_debug(monkeypatch, arguments, token=token)
        assert (code, out, sent) == (1, "", [])
    with pytest.raises(SystemExit) as stop:
        cli.build_parser().parse_args(["debug"])
    assert stop.value.code == 2


def stored_secret(server, monkeypatch):
    record = SimpleNamespace(agent=None, secrets={"KEPT": None}, workspace=None)
    server.app.state.conversation_service._conversation_records["old"] = (
        SimpleNamespace(stored=record)
    )


def tool_server(**declared):
    def place(server, monkeypatch):
        conversation(server, None)
        one = server.app.state.conversation_service._event_services["one"]
        entry = {"env": None, "headers": None, "auth": None} | declared
        one.stored.agent.mcp_config["tool"] = SimpleNamespace(**entry)

    return place


def webhook(server, monkeypatch):
    hook = SimpleNamespace(headers={"Authorization": "x"})
    server.app.state.config = SimpleNamespace(webhooks=[hook])


def cloud_key(server, monkeypatch):
    llm = SimpleNamespace(
        model="bedrock/x", base_url=None, api_key=None, aws_secret_access_key="x"
    )
    conversation(server, llm)


def agent_request(server, monkeypatch):
    (server.state / "brains.toml").write_text(
        'default_profile = "b"\n[[profiles]]\nname = "b"\nkind = "local"\n'
        'band = "B"\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "x"\n'
        'api_key_env = ""\n',
        encoding="utf-8",
    )
    (server.state / "agents.toml").write_text(
        '[[agents]]\nname = "a"\nbrain = "b"\nmode = "primary"\n'
        'permission = "bypass"\n[agents.request.headers]\nX-Auth-Key = "x"\n',
        encoding="utf-8",
    )


def newer_settings(server, monkeypatch):
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(server.state))
    (server.state / "settings.json").write_text(
        '{"schema_version": 99}', encoding="utf-8"
    )


def unlocked_vault(server, monkeypatch):
    server.app.state.boveda_clave = {str(mag_api._base()): b"key"}


@pytest.mark.parametrize(
    ("place", "told"),
    [
        (stored_secret, "conversation-secrets (KEPT)"),
        (tool_server(auth="oauth"), "credential-bindings (mcp.tool.auth)"),
        (tool_server(env={"PGPASSWORD": "x"}), "request-fields (PGPASSWORD)"),
        (tool_server(headers={"X-Auth-Key": "x"}), "request-fields (X-Auth-Key)"),
        (webhook, "request-fields (Authorization)"),
        (cloud_key, "credential-bindings (llm.aws_secret_access_key)"),
        (agent_request, "request-fields (X-Auth-Key)"),
        (newer_settings, "residency-unknown in request-fields"),
        (unlocked_vault, "vault-unlocked in vault"),
    ],
)
def test_every_store_of_the_server_is_looked_into(server, monkeypatch, place, told):
    place(server, monkeypatch)

    answer = server.client.post(HEAP, headers=HEADERS)

    assert answer.status_code == 403, answer.text
    assert told in answer.json()["detail"]


def test_the_server_takes_the_signals_while_it_runs(server, monkeypatch):
    seen = []

    @contextlib.asynccontextmanager
    async def installed(ask):
        seen.append("installed")
        yield
        seen.append("restored")

    @contextlib.asynccontextmanager
    async def vendor(app):
        seen.append("services up")
        yield
        seen.append("services down")

    monkeypatch.setattr(diagnostics_route.signals, "installed", installed)

    async def run():
        async with agent_server._ciclo_con_bucle_del_servidor(vendor)(server.app):
            seen.append("serving")

    asyncio.run(run())

    assert seen == [
        "services up",
        "installed",
        "serving",
        "restored",
        "services down",
    ]
    assert server.app.state.mag_diagnostics.stop.is_set()


def test_a_model_at_another_port_is_not_the_servers_own(server):
    (server.state / "brains.toml").write_text(
        'default_profile = "a"\n[[profiles]]\nname = "a"\nkind = "local"\n'
        'band = "B"\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "x"\n'
        'api_key_env = ""\n',
        encoding="utf-8",
    )
    conversation(
        server,
        SimpleNamespace(
            model="openai/a",
            base_url="http://127.0.0.1:1234/v1",
            api_key="x",
            num_retries=0,
        ),
    )
    server.app.state.__dict__["puerto_propio"] = 4321

    answer = server.client.post(HEAP, headers=HEADERS)

    assert answer.status_code == 403, answer.text
    assert "llm.api_key" in answer.json()["detail"]
