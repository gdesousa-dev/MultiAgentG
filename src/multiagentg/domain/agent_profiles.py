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

A profile names no model and no brain of its own: whoever seeds it passes the
default brain in force, so changing the default changes them all.
"""

from multiagentg.domain.agent_def import AgentInvocation
from multiagentg.domain.risk.modes import AgentMode, PermissionMode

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

#: The ids of the profiles, in the order they are seeded and listed.
BUILTIN_IDS = tuple(_AXES)

#: The profile that governs when the user selects none, by global execution.
FALLBACK = {AgentMode.BUILD: BUILD, AgentMode.PLAN: PLAN}


def is_builtin(agent_id: str) -> bool:
    """Whether an id is the one of a shipped profile, overridden or not."""
    return agent_id in _AXES


def definiciones(default_brain: str) -> list[dict]:
    """The raw tables of every profile, fresh ones, for this default brain."""
    return [
        {
            "name": name,
            "brain": default_brain,
            "mode": mode.value,
            "execution": execution.value,
            "permission": PermissionMode.PREGUNTAR.value,
        }
        for name, (mode, execution) in _AXES.items()
    ]
