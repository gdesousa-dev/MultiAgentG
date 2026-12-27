"""A real `mag service` for the tests: its own folder, port, process and model.

Each scenario runs in a process of its own, types the commands as a person does
and answers with everything it saw. It never touches the state of the user nor
the default port, and it leaves no server behind.
"""

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

from multiagentg.infrastructure import doctor
from tests.multiagentg.plazos import PLAZO_HOLGADO_S, PLAZO_PROCESO_S

RAIZ = Path(__file__).resolve().parents[2]

#: What every scenario starts with. The port and the waits are the only two
#: things that change here; the wait of `stop` is the one of the product.
PRELUDE = f"""
import contextlib, http.server, io, json, os, subprocess, sys, threading, time
import urllib.error, urllib.request
from pathlib import Path

from multiagentg.infrastructure import canal_token, doctor
from multiagentg.infrastructure.agent_server import relevo
from multiagentg.infrastructure.service import lifecycle, process, state
from multiagentg.presentation import cli

LONG = {PLAZO_HOLGADO_S!r}
folder, port = Path(os.environ["MULTIAGENTG_HOME"]), int(sys.argv[1])
doctor.DEFAULT_PORT = port
# The scenario stands for a user at a terminal who says yes to the credentials.
cli._user_takes_the_credentials = lambda: True
WINDOWS = sys.platform == "win32"
timing = lifecycle.Timing(ready_s={PLAZO_PROCESO_S!r}, release_s=LONG, health_s=LONG)
lifecycle.Timing = lambda: timing
relevo.ESPERA_ARRANQUE_S = {PLAZO_PROCESO_S!r}
system = process.System()

forced = []
really_kill = process.kill_tree


def counted_kill(pid, system):
    forced.append(pid)
    really_kill(pid, system)


process.kill_tree = counted_kill


def mag(*words):
    out, err = (io.TextIOWrapper(io.BytesIO(), encoding="utf-8") for _ in range(2))
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(words))
    for stream in (out, err):
        stream.flush()
    return code, out.buffer.getvalue().decode(), err.buffer.getvalue().decode()


def record(name="daemon.json"):
    return json.loads((folder / name).read_text(encoding="utf-8"))


def ask(method, route, token=None, body=None):
    headers = {{"Content-Type": "application/json"}}
    if token:
        headers |= {{"Authorization": "Bearer " + token, "X-Session-API-Key": token}}
    request = urllib.request.Request(
        f"http://127.0.0.1:{{port}}{{route}}",
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=LONG) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as refused:
        return refused.code, refused.read().decode("utf-8", "replace")


def get(route, token=None):
    return ask("GET", route, token)


def credentials(frame):
    data = json.loads(frame.split(" ", 1)[1])
    return [data["token"], data["approval"]]


def alive(entry):
    found = system.inspect(entry["pid"])
    return found is not None and found.start == entry["start_identity"]


def until(condition):
    limit = time.monotonic() + {PLAZO_PROCESO_S!r}
    while not (answer := condition()):
        assert time.monotonic() < limit, "it never happened"
        time.sleep(0.2)
    return answer


class Model(http.server.BaseHTTPRequestHandler):
    '''A model that answers `done`, and never to a message that says HOLD.'''

    asked, over = threading.Event(), threading.Event()

    def log_message(self, *_args): ...

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        said = [m["content"] for m in body["messages"] if m["role"] == "user"]
        if "HOLD" in json.dumps(said[-1:]):
            Model.asked.set()
            Model.over.wait()
            return
        answer = json.dumps({{
            "id": "x", "object": "chat.completion", "created": 0, "model": "fake",
            "choices": [{{"index": 0, "finish_reason": "stop",
                         "message": {{"role": "assistant", "content": "done"}}}}],
            "usage": {{"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
        }}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)


class Quiet(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *_args): ...


model = Quiet(("127.0.0.1", 0), Model)
threading.Thread(target=model.serve_forever, daemon=True).start()


def message(text):
    return {{"role": "user", "content": [{{"type": "text", "text": text}}], "run": True}}


def talk(token, text):
    work = folder.parent / "work"
    work.mkdir(exist_ok=True)
    status, body = ask("POST", "/api/conversations", token, {{
        "agent": {{
            "llm": {{
                "model": "openai/fake", "api_key": "x", "usage_id": "agent",
                "base_url": f"http://127.0.0.1:{{model.server_address[1]}}/v1",
                "timeout": int({PLAZO_PROCESO_S!r}),
            }},
            "tools": [],
        }},
        "workspace": {{"working_dir": str(work)}},
        "initial_message": message(text),
    }})
    assert status == 201, body
    return json.loads(body)["id"]


def doing(token, conversation):
    status, body = get(f"/api/conversations/{{conversation}}", token)
    return json.loads(body)["execution_status"] if status == 200 else status


def events(token, conversation):
    return get(f"/api/conversations/{{conversation}}/events/search", token)[0]


def busy(token):
    '''A conversation whose model is being waited for right now.'''
    Model.asked.clear()
    conversation = talk(token, "HOLD")
    until(Model.asked.is_set)
    return conversation


def foreground(token, *arguments):
    '''`mag server` as the window launches it.'''
    with open(folder.parent / "foreground.log", "ab") as output:
        child = subprocess.Popen(
            [sys.executable, "-m", "multiagentg.presentation.cli", "server",
             "--port", str(port), "--data-dir", str(folder), *arguments],
            stdin=subprocess.PIPE, stdout=output, stderr=subprocess.STDOUT,
        )
    canal_token.write(child.stdin, token)
    return child


def text_of(path):
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


seen = {{}}
try:
    exec(compile(Path(sys.argv[2]).read_text(encoding="utf-8"), "scenario", "exec"))
finally:
    seen["cleanup"] = mag("service", "stop")
    if seen["cleanup"][0] and (last := relevo.leer(folder)):
        # What a scenario left in the foreground, by the pid it declared.
        with contextlib.suppress(OSError):
            really_kill(last.pid, system) if WINDOWS else os.kill(last.pid, 9)
    seen["forced"] = forced
    seen["log"] = text_of(folder / "logs/service.log")
    seen["foreground_log"] = text_of(folder.parent / "foreground.log")
    print("SEEN " + json.dumps(seen))
"""


def run_scenario(base: Path, scenario: str) -> dict:
    """Run one scenario and answer with what it saw."""
    folder, script = base / "state", base / "scenario.py"
    folder.mkdir()
    script.write_text(scenario, encoding="utf-8")
    environment = {
        name: value
        for name, value in os.environ.items()
        if name not in ("MAG_AUTH_TOKEN", "OH_PERSISTENCE_DIR", "OH_SECRET_KEY")
    }
    environment |= {
        "PYTHONPATH": os.pathsep.join([str(RAIZ / "src"), str(RAIZ / "vendor")]),
        "PYTHONUTF8": "1",
        "MULTIAGENTG_HOME": str(folder),
        "HOME": str(folder),
        "USERPROFILE": str(folder),
    }
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    assert port != doctor.DEFAULT_PORT
    done = subprocess.run(
        [sys.executable, "-c", PRELUDE, str(port), str(script)],
        cwd=base,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S * 4,
    )
    lines = [x for x in done.stdout.splitlines() if x.startswith("SEEN ")]
    assert lines, done.stdout + done.stderr
    assert done.returncode == 0, lines[-1] + done.stderr
    return json.loads(lines[-1].removeprefix("SEEN "))
