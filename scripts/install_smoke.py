"""Checks of the install smoke test (.github/workflows/install-smoke.yml).

Standard library only: it runs with the Python of the machine, outside the product.
`llm` stands for a local model; `create` and `find` start the installed `mag server`
as the window does; `leftovers` lists what an uninstall left in a user folder.
"""

import argparse
import contextlib
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "qwen3:8b"
LLM_PORT = 11434
REPLY = "SMOKE-REPLY"
#: MAG_SMOKE_REAL_LLM=1 checks the answer of a REAL local model instead of the
#: fake one: any non-empty reply counts, and no reply token is expected. The
#: fake model keeps the default so the checks stay deterministic for everyone
#: who has no Ollama.
REAL = os.environ.get("MAG_SMOKE_REAL_LLM") == "1"


def _assistant_text(body: str) -> str:
    try:
        data = json.loads(body)
    except Exception:
        return ""
    elecciones = data.get("choices") or []
    if not elecciones:
        return ""
    mensaje = (elecciones[0] or {}).get("message") or {}
    return str(mensaje.get("content") or "")


class Model(BaseHTTPRequestHandler):
    def _send(self, kind: str, body: str) -> None:
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        listed = {"object": "list", "data": [{"id": MODEL, "object": "model"}]}
        self._send("application/json", json.dumps(listed | {"models": []}))

    def do_POST(self) -> None:
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        message = {"role": "assistant", "content": REPLY}
        answer: dict[str, object] = {"id": "smoke", "created": 0, "model": MODEL}
        if not asked.get("stream"):
            choice = {"index": 0, "finish_reason": "stop", "message": message}
            usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
            answer |= {"object": "chat.completion", "choices": [choice], "usage": usage}
            self._send("application/json", json.dumps(answer))
            return
        choice = {"index": 0, "finish_reason": "stop", "delta": message}
        answer |= {"object": "chat.completion.chunk", "choices": [choice]}
        self._send(
            "text/event-stream", f"data: {json.dumps(answer)}\n\ndata: [DONE]\n\n"
        )


def ask(port: int, route: str, token: str = "", body: dict | None = None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers |= {"Authorization": f"Bearer {token}", "X-Session-API-Key": token}
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{route}",
        data=None if body is None else json.dumps(body).encode(),
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as answer:
            return answer.status, answer.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def until(what: str, probe, seconds: int = 240):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        with contextlib.suppress(OSError):
            if found := probe():
                return found
        time.sleep(1)
    raise SystemExit(f"timed out waiting for {what}")


def expect(what: str, got: int, wanted: int, detail: str = "") -> None:
    print(f"{what}: {got}")
    if got != wanted:
        raise SystemExit(f"{what}: expected {wanted}, got {got}. {detail[:2000]}")


@contextlib.contextmanager
def server(mag: str):
    """`mag server`, with the token written on its standard input."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    token = secrets.token_urlsafe(32)
    log = Path(tempfile.gettempdir()) / f"mag-smoke-{port}.log"
    with log.open("wb") as output:
        child = subprocess.Popen(
            [mag, "server", "--port", str(port)],
            stdin=subprocess.PIPE,
            stdout=output,
            stderr=subprocess.STDOUT,
            cwd=Path.home(),
        )
    failed = True
    try:
        assert child.stdin
        frame = json.dumps({"token": token, "approval": ""})
        child.stdin.write(f"mag-canal-v1 {frame}\n".encode())
        child.stdin.close()

        def healthy():
            if child.poll() is not None:
                raise SystemExit(f"mag server exited with {child.returncode}")
            return ask(port, "/api/server_info")[0] == 200

        until("the health check", healthy)
        print(ask(port, "/api/server_info")[1])
        expect("no token", ask(port, "/v1/models")[0], 401)
        expect("wrong token", ask(port, "/v1/models", "wrong")[0], 401)
        expect("token", ask(port, "/v1/models", token)[0], 200)
        yield port, token
        failed = False
    finally:
        # `mag.exe` is a launcher: on Windows the whole tree holds the port.
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(child.pid), "/T", "/F"],
                check=False,
                capture_output=True,
            )
        else:
            child.terminate()
        child.wait(timeout=60)
        if failed:
            print(log.read_text(encoding="utf-8", errors="replace")[-6000:])
        log.unlink(missing_ok=True)


def replied(port: int, token: str, conversation: str) -> bool:
    status, body = ask(port, f"/api/conversations/{conversation}/events/search", token)
    if status != 200:
        return False
    if REAL:
        # Any turn with a real model writes an agent MessageEvent; a fake
        # reply token does not exist here. FastAPI emits compact JSON, so
        # read it instead of guessing its spacing.
        try:
            data = json.loads(body)
        except Exception:
            return False
        items = data.get("items") if isinstance(data, dict) else []
        return any(
            isinstance(item, dict) and item.get("source") == "agent" for item in items
        )
    return REPLY in body


def chat(port: int, token: str) -> None:
    """A chat with the brain that the install left configured."""
    status, body = ask(
        port,
        "/v1/chat/completions",
        token,
        {"messages": [{"role": "user", "content": "hello"}]},
    )
    expect("chat", status, 200, body)
    if REAL:
        if not _assistant_text(body).strip():
            raise SystemExit(
                f"the configured brain answered with no content: {body[:2000]}"
            )
        return
    if REPLY not in body:
        raise SystemExit(f"the configured brain did not answer: {body[:2000]}")


def converse(port: int, token: str) -> str:
    """A new conversation of the agent, up to the reply of the model."""
    work = Path.home() / "work"
    work.mkdir(exist_ok=True)
    llm = {
        "model": f"openai/{MODEL}",
        "api_key": "x",
        "base_url": f"http://127.0.0.1:{LLM_PORT}/v1",
        "usage_id": "agent",
    }
    text = [{"type": "text", "text": "hello"}]
    status, body = ask(
        port,
        "/api/conversations",
        token,
        {
            "agent": {"llm": llm, "tools": []},
            "workspace": {"working_dir": str(work)},
            "initial_message": {"role": "user", "content": text, "run": True},
        },
    )
    expect("create conversation", status, 201, body)
    conversation = json.loads(body)["id"]
    until("the reply", lambda: replied(port, token, conversation), 120)
    return conversation


def create(mag: str, saved: Path) -> None:
    with server(mag) as (port, token):
        chat(port, token)
        saved.write_text(converse(port, token), encoding="utf-8")


def find(mag: str, saved: Path) -> None:
    conversation = saved.read_text(encoding="utf-8")
    with server(mag) as (port, token):
        status, body = ask(port, f"/api/conversations/{conversation}", token)
        expect("find conversation", status, 200, body)
        if not replied(port, token, conversation):
            raise SystemExit("the conversation came back without its reply")
        chat(port, token)
        converse(port, token)


def files(home: Path) -> set[str]:
    return {
        Path(folder, name).relative_to(home).as_posix()
        for folder, folders, names in os.walk(home)
        for name in [*names, *folders]
    }


def leftovers(home: Path, before: Path, tools: list[str]) -> None:
    """What is new in `home`, other than the folders of the third party tools."""
    known = set(json.loads(before.read_text(encoding="utf-8")))
    left = sorted(
        path
        for path in files(home) - known
        # A tool folder and the parents that lead to it are not leftovers.
        if not any(
            f"{path}/".startswith(f"{tool}/") or tool.startswith(f"{path}/")
            for tool in tools
        )
    )
    if left:
        raise SystemExit("left after uninstall:\n" + "\n".join(left[:60]))
    print("nothing left")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=["llm", "create", "find", "snapshot", "left"])
    parser.add_argument("--mag", default="")
    parser.add_argument("--file", type=Path)
    parser.add_argument("--home", type=Path)
    parser.add_argument("--tool", action="append", default=[])
    args = parser.parse_args()
    match args.what:
        case "llm":
            ThreadingHTTPServer(("127.0.0.1", LLM_PORT), Model).serve_forever()
        case "create":
            create(args.mag, args.file)
        case "find":
            find(args.mag, args.file)
        case "snapshot":
            args.file.write_text(json.dumps(sorted(files(args.home))), "utf-8")
        case "left":
            leftovers(args.home, args.file, args.tool)


if __name__ == "__main__":
    sys.exit(main())
