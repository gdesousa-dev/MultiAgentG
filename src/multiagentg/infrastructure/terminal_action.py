"""The terminal action the product gives its agents, with the parameters of B-27.

Layer: infrastructure. It lives apart from the mounting that uses it
(`agent_server.terminal_params`) because the server is not the only one that
needs it: the events of a conversation name the class of each action, and the
vendored reader only knows the classes that exist in its own process. The run of
an automation reads those events from another process, and `automatizaciones`
does not import `agent_server` (P-103).

The vendor is entered when the class is asked for, so the module loads without it.
"""

import importlib

from multiagentg.application.command_gate import TOPE_DE_TIMEOUT_MS

_ACTION: type | None = None


def extended_terminal_action() -> type:
    """The terminal action with the four parameters declared (built once).

    The vendored action is the base, so every field it already validates keeps
    validating, and the four new ones reach the schema the model reads and the
    validation `Tool.__call__` does before executing.
    """

    global _ACTION
    if _ACTION is not None:
        return _ACTION
    from pydantic import Field

    TerminalAction = importlib.import_module(
        "openhands.tools.terminal.definition"
    ).TerminalAction

    # It is built with `type()` and not with a `class` statement because the
    # vendor is not a dependency of the lock: the class has to be made when the
    # vendor is entered, and a class written inside a function carries
    # `<locals>` in its `__qualname__`, which pydantic refuses to serialise (the
    # tool definition is serialised every time a conversation is answered).
    _ACTION = type(
        "AccionDeTerminal",
        (TerminalAction,),
        {
            "__module__": __name__,
            "__qualname__": "AccionDeTerminal",
            "__doc__": "The terminal action with the four parameters of B-27.",
            "__annotations__": {
                "work_dir": str | None,
                "timeout_ms": int | None,
                "background": bool,
                "output_file": str | None,
            },
            "work_dir": Field(
                default=None,
                description=(
                    "Optional. The directory the command runs in, absolute or "
                    "relative to the conversation's working directory. Whatever is "
                    "outside the working directory follows the permission rules that "
                    "already govern any other path. A directory that only settles "
                    "when the shell expands it is refused."
                ),
            ),
            "timeout_ms": Field(
                default=None,
                ge=1,
                le=TOPE_DE_TIMEOUT_MS,
                description=(
                    "Optional. The maximum time of the command, in MILLISECONDS "
                    f"(1 to {TOPE_DE_TIMEOUT_MS}). The plain `timeout` field is in "
                    "seconds; this one exists so a short cut is not rounded away."
                ),
            ),
            "background": Field(
                default=False,
                description=(
                    "Optional. If true the command does not hold the turn: it starts "
                    "now and, when it finishes, a message in the conversation says "
                    "so with its exit code and the file its output went to. The "
                    "permission rules decide it exactly as a command that holds the "
                    "turn."
                ),
            ),
            "output_file": Field(
                default=None,
                description=(
                    "Optional. Name of the file the complete output goes to, inside "
                    "the directory the terminal already writes its full output to. "
                    "It is a single name: no separators and no traversal."
                ),
            ),
        },
    )
    return _ACTION
