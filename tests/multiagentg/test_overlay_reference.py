"""A reference to a `request` overlay only works where this server meant it to.

It is stored with a conversation and shown by its API, so it can be copied or
written by hand: only one this server signed is read, and its values only leave
towards the brain the agent is declared for. An error that repeats them is covered
in each attempt, before anybody logs it.

The vendor is not a dependency of the suite, so this runs in a process of its own.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.multiagentg.plazos import PLAZO_PROCESO_S

ROOT = Path(__file__).resolve().parents[2]

PROBE = r"""
import asyncio
import json
import logging
import os
from pathlib import Path

home = Path(os.environ["MULTIAGENTG_HOME"])
DECLARED = "http://127.0.0.1:9101/v1"
OWN = "http://127.0.0.1:9102/v1"
(home / "brains.toml").write_text(
    'default_profile = "first"\n[[profiles]]\nname = "first"\nkind = "local"\n'
    f'band = "B"\nbase_url = "{DECLARED}"\nmodel = "first-model"\napi_key_env = ""\n',
    encoding="utf-8",
)
(home / "agents.toml").write_text(
    '[[agents]]\nname = "boss"\nbrain = "first"\npermission = "bypass"\n'
    '[agents.request.headers]\nX-Key = "header-SECRET-boss"\n',
    encoding="utf-8",
)

from litellm.exceptions import APIConnectionError
import openhands.sdk.agent
from openhands.sdk import LLM, Message, TextContent
from openhands.sdk.llm import llm as vendor

from multiagentg.infrastructure.agent_server import mag_api, request_overlay

request_overlay.install()
request_overlay.own_v1(OWN)
defn = mag_api.eligible_agent("boss", "primary")
signed = request_overlay.sealed(request_overlay.reference_to(defn, "primary", None))
out = {}


def leaves(stored, base_url=DECLARED, provider="openai", **more):
    llm = LLM(model=f"{provider}/first-model", base_url=base_url, api_key="k")
    call = {
        "api_base": base_url,
        "extra_body": {"mag_request_overlay": stored},
        **more,
    }
    try:
        sent = request_overlay.carried(llm, call)
    except request_overlay.OverlayRefused:
        return "refused"
    return "values" if "SECRET" in json.dumps(sent) else "nothing"


unsigned = {k: v for k, v in signed.items() if k != "signature"}
out["declared"] = leaves(signed)
out["unsigned"] = leaves(unsigned)
out["altered"] = leaves({**signed, "cwd": str(home)})
out["elsewhere"] = leaves(signed, "http://127.0.0.1:9103/v1")
out["nowhere"] = leaves(signed, None)
out["another provider"] = leaves(signed, provider="anthropic")
out["another endpoint"] = leaves(signed, aws_bedrock_runtime_endpoint=OWN)
out["own v1"] = leaves(signed, OWN)


class Seen(logging.Handler):
    lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


for name in ["", *logging.Logger.manager.loggerDict]:
    logging.getLogger(name).addHandler(Seen())


def failure():
    return APIConnectionError(
        message="refused header-SECRET-boss", llm_provider="openai", model="m"
    )


def failing(**kwargs):
    raise failure()


def broken_stream(**kwargs):
    def events():
        raise failure()
        yield

    return events()


async def afailing(**kwargs):
    raise failure()


async def abroken_stream(**kwargs):
    async def events():
        raise failure()
        yield

    return events()


def ask(stream, sync, asynchronous):
    vendor.litellm_responses, vendor.litellm_aresponses = sync, asynchronous
    llm = LLM(
        model="openai/first-model",
        base_url=DECLARED,
        api_key="k",
        num_retries=2,
        retry_min_wait=0,
        retry_max_wait=0,
        stream=stream,
        litellm_extra_body={"mag_request_overlay": signed},
    )
    messages = [Message(role="user", content=[TextContent(text="hi")])]
    heard = lambda chunk: None
    said = []
    for call in (
        lambda: llm.responses(messages, on_token=heard),
        lambda: asyncio.run(llm.aresponses(messages, on_token=heard)),
    ):
        try:
            call()
        except Exception as exc:
            said.append(str(exc))
    return len(said)


out["failed"] = [
    ask(False, failing, afailing),
    ask(True, broken_stream, abroken_stream),
]
out["retries logged"] = sum("refused" in line for line in Seen.lines)
out["leaked"] = [line[:200] for line in Seen.lines if "SECRET" in line]
print("RESULT " + json.dumps(out), flush=True)
"""


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    home = tmp_path_factory.mktemp("overlay-reference")
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "src"), str(ROOT / "vendor")])
    for name in ("MULTIAGENTG_HOME", "HOME", "USERPROFILE"):
        env[name] = str(home)
    process = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=home,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=PLAZO_PROCESO_S,
    )
    lines = [x for x in process.stdout.splitlines() if x.startswith("RESULT ")]
    assert lines, process.stdout[-3000:] + process.stderr[-6000:]
    return json.loads(lines[-1][len("RESULT ") :])


def test_only_the_declared_brain_is_sent_the_values(result):
    assert result["declared"] == "values"
    for where in ("elsewhere", "nowhere", "another provider", "another endpoint"):
        assert result[where] == "refused", where
    # Our own `/v1` adds them by itself, to the brain the agent is declared for.
    assert result["own v1"] == "nothing"


def test_a_reference_the_server_did_not_write_is_refused(result):
    assert result["unsigned"] == "refused"
    assert result["altered"] == "refused"


def test_no_attempt_of_the_responses_path_logs_a_value(result):
    assert result["failed"] == [2, 2]
    assert result["retries logged"]
    assert result["leaked"] == []
