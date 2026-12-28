"""An action whose decision errs is never executed, then or in a later run."""

import importlib

import pytest
from pydantic import SecretStr

from multiagentg.infrastructure.agent_server import gate_ejecucion, headless

# The vendor is not an installed package: put it on the path before naming it.
headless._vendor_on_path()

SDK = importlib.import_module("openhands.sdk")
Agent, Conversation = SDK.Agent, SDK.Conversation
ActionEvent = importlib.import_module("openhands.sdk.event").ActionEvent
LLM = importlib.import_module("openhands.sdk.llm")
Message, TextContent = LLM.Message, LLM.TextContent
MessageToolCall = LLM.MessageToolCall
TOOL = importlib.import_module("openhands.sdk.tool")
Action, Observation, Tool = TOOL.Action, TOOL.Observation, TOOL.Tool
ToolDefinition, ToolExecutor = TOOL.ToolDefinition, TOOL.ToolExecutor
register_tool = TOOL.register_tool
HOOKS = importlib.import_module("openhands.sdk.hooks")
HookConfig, HookDefinition = HOOKS.HookConfig, HOOKS.HookDefinition
HookMatcher = HOOKS.HookMatcher
HookManager = importlib.import_module("openhands.sdk.hooks.manager").HookManager
TestLLM = importlib.import_module("openhands.sdk.testing").TestLLM

ran: list[str] = []


class NoteAction(Action):
    note: str


class NoteObservation(Observation):
    pass


class NoteExecutor(ToolExecutor):
    def __call__(self, action, conversation=None):
        ran.append(action.note)
        return NoteObservation.from_text("noted")


class NoteTool(ToolDefinition[NoteAction, NoteObservation]):
    name = "gate_note"

    @classmethod
    def create(cls, conv_state=None, **params):
        return [
            cls(
                description="Keep a note.",
                action_type=NoteAction,
                observation_type=NoteObservation,
                executor=NoteExecutor(),
            )
        ]


register_tool("gate_note", NoteTool)


@pytest.fixture(autouse=True)
def installed(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path / "home"))
    for name in (
        "_requires_user_confirmation",
        "_get_action_event",
        "_execute_action_event",
        "_execute_actions",
        "_aexecute_actions",
    ):
        monkeypatch.setattr(Agent, name, getattr(Agent, name))
    monkeypatch.setattr(HookManager, "run_pre_tool_use", HookManager.run_pre_tool_use)
    ran.clear()


def calls(*notes: str) -> Message:
    return Message(
        role="assistant",
        content=[TextContent(text="")],
        tool_calls=[
            MessageToolCall(
                id=f"call-{note}",
                name="gate_note",
                arguments=f'{{"note": "{note}"}}',
                origin="completion",
            )
            for note in notes
        ],
    )


def fail_once(monkeypatch, owner, name, when=lambda *args: True):
    original = getattr(owner, name)
    failed = []

    def failing(*args, **kwargs):
        if not failed and when(*args):
            failed.append(True)
            raise RuntimeError("broke")
        return original(*args, **kwargs)

    monkeypatch.setattr(owner, name, failing)


def start(tmp_path, *notes, **options):
    llm = TestLLM.from_messages(
        [calls(*notes)]
        + [Message(role="assistant", content=[TextContent(text="done")])] * 3,
        api_key=SecretStr("test"),
    )
    agent = Agent(llm=llm, tools=[Tool(name="gate_note")])
    conversation = Conversation(
        agent=agent, workspace=str(tmp_path), visualizer=None, **options
    )
    conversation.send_message("go")
    return conversation


def run_again(conversation, times=2):
    for _ in range(times):
        conversation.run()


def test_an_action_the_gate_lets_through_runs(tmp_path):
    gate_ejecucion._envolver_agente(Agent)

    run_again(start(tmp_path, "one"))

    assert ran == ["one"]


@pytest.mark.parametrize(
    "owner, name",
    [
        (gate_ejecucion.callers, "believed_tags"),
        (gate_ejecucion, "contexto_de_un_hijo"),
        (gate_ejecucion, "_directorio_de_trabajo"),
        (gate_ejecucion, "leer_contexto_de"),
        (gate_ejecucion, "_contar_paso_de_la_conversacion"),
        (gate_ejecucion, "agente_sin_efectos"),
        (gate_ejecucion.politica_de_corridas, "es_espacio_de_corrida"),
        (gate_ejecucion, "decidir_accion"),
        (Agent, "_requires_user_confirmation"),
    ],
)
def test_a_step_that_errs_leaves_nothing_to_run(tmp_path, monkeypatch, owner, name):
    fail_once(monkeypatch, owner, name)
    gate_ejecucion._envolver_agente(Agent)
    conversation = start(tmp_path, "one")

    with pytest.raises(Exception, match="broke"):
        conversation.run()
    run_again(conversation)

    assert ran == []


def test_an_action_recorded_before_the_gate_is_reached_does_not_run(
    tmp_path, monkeypatch
):
    gate_ejecucion._envolver_agente(Agent)

    def breaks(event):
        if isinstance(event, ActionEvent) and event.tool_call_id == "call-two":
            raise RuntimeError("broke")

    conversation = start(tmp_path, "one", "two", callbacks=[breaks])

    with pytest.raises(Exception, match="broke"):
        conversation.run()
    run_again(conversation)

    assert ran == []


def test_a_refusal_survives_an_execution_that_is_interrupted(tmp_path, monkeypatch):
    original = gate_ejecucion.decidir_accion

    def deny_one(tools, action, *rest):
        decision = original(tools, action, *rest)
        if action.tool_call_id == "call-no":
            return gate_ejecucion.Decision(
                gate_ejecucion.Accion.DENEGAR, decision.riesgo, "not this one"
            )
        return decision

    monkeypatch.setattr(gate_ejecucion, "decidir_accion", deny_one)
    gate_ejecucion._envolver_agente(Agent)
    conversation = start(tmp_path, "no", "yes")
    executor = type(conversation.agent._parallel_executor)
    fail_once(monkeypatch, executor, "execute_batch")

    with pytest.raises(Exception, match="broke"):
        run_again(conversation)
    run_again(conversation)

    assert "no" not in ran


@pytest.mark.parametrize("command", ["sleep 5", "exit 2"])
def test_a_hook_that_reaches_no_verdict_blocks(tmp_path, command):
    gate_ejecucion._envolver_hooks()
    hooks = HookConfig(
        pre_tool_use=[
            HookMatcher(hooks=[HookDefinition(command=command, timeout=1)]),
        ]
    )

    run_again(start(tmp_path, "one", hook_config=hooks))

    assert ran == []
