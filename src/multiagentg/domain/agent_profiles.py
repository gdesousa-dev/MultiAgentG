"""The agent profiles the product ships, as raw tables of the agent manifest.

Pure domain: data and nothing else. Each profile is the same table a user writes
in `agents.toml` (`domain.agent_def`), seeded before the user's layers, so a user
declaration with the same id is merged over it like any other override:

| Profile | Invoked as | Execution |
|---|---|---|
| `build` | primary | build |
| `plan` | primary | plan |
| `general` | subagent | build |
| `explore` | subagent | plan |

The policies are written with the action labels the published documentation uses
and emitted with the names the permission rules of this product use (`IDENTITY`).
They are added after the rules in force; what the gate does beyond matching them
(`confirming_rules`, `PLAN_EXEMPT`) is said here too, next to the rules it is for.

A profile names no model and no brain of its own: whoever seeds it passes the
default brain in force, so changing the default changes them all.
"""

import re

from multiagentg.domain.agent_def import AgentInvocation
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.domain.risk.reglas import ANY_TOOL, Regla

BUILD = "build"
PLAN = "plan"
GENERAL = "general"
EXPLORE = "explore"

_AXES: dict[str, tuple[AgentInvocation, AgentMode]] = {
    BUILD: (AgentInvocation.PRIMARY, AgentMode.BUILD),
    PLAN: (AgentInvocation.PRIMARY, AgentMode.PLAN),
    GENERAL: (AgentInvocation.SUBAGENT, AgentMode.BUILD),
    EXPLORE: (AgentInvocation.SUBAGENT, AgentMode.PLAN),
}

#: What the model reads of the profiles it may call as subagents.
PURPOSE = {
    GENERAL: "A subagent for a task of several steps that may change files",
    EXPLORE: "A read-only subagent that searches and reads the code and the web",
}

#: The published action labels that this product's rules call something else.
IDENTITY = {
    "question": "pregunta",
    "shell": "bash",
    "external-directory": "external_directory",
    "websearch": "websearch.use",
}


def _rule(action: str, pattern: str, verdict: str) -> Regla:
    return Regla(IDENTITY.get(action, action), pattern, verdict)


#: Reading an environment file asks, unless it is the example one.
ENVIRONMENT_ASKS = (_rule("read", "*.env", "ask"), _rule("read", "*.env.*", "ask"))
_ENVIRONMENT = (*ENVIRONMENT_ASKS, _rule("read", "*.env.example", "allow"))

#: `plan` edits nothing, except its own files (`_plan_files`).
EDIT_NOTHING = _rule("edit", "*", "deny")

#: What `explore` may use, in the published labels.
EXPLORE_ACTIONS = (
    "shell",
    "read",
    "glob",
    "grep",
    "webfetch",
    "websearch",
    "external-directory",
)

_RULES: dict[str, tuple[Regla, ...]] = {
    BUILD: (_rule("question", "*", "allow"), *_ENVIRONMENT),
    PLAN: (_rule("question", "*", "allow"), EDIT_NOTHING),
    GENERAL: (_rule("question", "*", "deny"), _rule("subagent", "*", "deny")),
    EXPLORE: (
        _rule(ANY_TOOL, "*", "deny"),
        *(_rule(action, "*", "allow") for action in EXPLORE_ACTIONS),
        *_ENVIRONMENT,
    ),
}

#: The tools of `explore`: those its rules let it use. The others take the
#: ordinary set.
_TOOLS: dict[str, tuple[str, ...]] = {
    EXPLORE: ("terminal", "file_editor", "glob", "grep", "webfetch", "websearch"),
}

#: What each profile may do in the `plan` execution although it is not a read.
PLAN_EXEMPT: dict[str, frozenset[str]] = {
    EXPLORE: frozenset({IDENTITY["websearch"]}),
}

#: The ids of the profiles, in the order they are seeded and listed.
BUILTIN_IDS = tuple(_AXES)

#: The profile that governs when the user selects none, by global execution.
FALLBACK = {AgentMode.BUILD: BUILD, AgentMode.PLAN: PLAN}


def is_builtin(agent_id: str) -> bool:
    """Whether an id is the one of a shipped profile, overridden or not."""
    return agent_id in _AXES


def _plan_files(directory: str) -> tuple[Regla, ...]:
    """The rules that open to `plan` what is inside its directory, and no more.

    The directory is a path, not a pattern: what a pattern would read in it is
    escaped, so a state folder with a bracket in its name opens no other.
    """
    inside = re.sub(r"([*?[])", r"[\1]", directory) + "/*"
    return (
        _rule("edit", inside, "allow"),
        _rule("external-directory", inside, "allow"),
    )


def plan_instruction(directory: str) -> str:
    """What the system context of `plan` says about its files."""
    return (
        f"Create or update a plan file under the {directory} directory only when "
        "the user explicitly asks for a plan. For implementation, tell the user to "
        "switch to the build agent."
    )


def _rules_of(name: str, plan_directory: str) -> tuple[Regla, ...]:
    if name == PLAN:
        return (*_RULES[PLAN], *_plan_files(plan_directory))
    return _RULES[name]


def definiciones(default_brain: str, plan_directory: str) -> list[dict]:
    """The raw tables of every profile, fresh ones, for this default brain.

    `plan_directory` is where `plan` keeps its files, absolute and with `/`.
    """
    return [
        {
            "name": name,
            "brain": default_brain,
            "mode": mode.value,
            "execution": execution.value,
            "permission": PermissionMode.PREGUNTAR.value,
            "reglas": [
                {
                    "herramienta": rule.herramienta,
                    "patron": rule.patron,
                    "veredicto": rule.veredicto,
                }
                for rule in _rules_of(name, plan_directory)
            ],
            "tools": list(_TOOLS.get(name, ())),
        }
        for name, (mode, execution) in _AXES.items()
    ]
