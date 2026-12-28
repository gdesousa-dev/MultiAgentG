"""The tools a conversation is offered by default, and how that set is narrowed.

Layer: domain. Pure names: whoever mounts the server says what can answer.
"""

from collections.abc import Collection, Sequence

#: What every agent had, and what a subagent without declared tools still gets.
BASE = ("terminal", "file_editor", "task_tracker")

#: The default set of a conversation (spec 043).
DEFAULT = (
    *BASE,
    "glob",
    "grep",
    "webfetch",
    "websearch",
    "pregunta",
    "execute",
)

#: The names a declaration or a flag can narrow. Anything else in a request
#: (delegation, client and MCP tools) is offered as before.
NARROWABLE = frozenset(DEFAULT)

#: The conversation tag with the set its entry chose. It can only narrow.
TAG = "magtools"


class UnknownTool(ValueError):
    """A name that is not one of the default set."""


def offered(*, attended: bool, search: bool, node: bool) -> tuple[str, ...]:
    """The default set, without what could not work here."""
    missing = {
        name
        for name, available in (
            ("websearch", search),
            ("pregunta", attended),
            ("execute", node),
        )
        if not available
    }
    return tuple(name for name in DEFAULT if name not in missing)


def complete(requested: Sequence[str], extras: Collection[str]) -> list[str]:
    """A request for the base tools gets the rest of the set; others are kept."""
    names = list(requested)
    if set(BASE) <= set(names):
        names += [name for name in extras if name not in names]
    return names


def narrow(names: Sequence[str], allowed: Collection[str]) -> list[str]:
    """`names` without the narrowable tools that `allowed` leaves out."""
    return [name for name in names if name not in NARROWABLE or name in allowed]


def parse_choice(text: str) -> tuple[str, ...]:
    """The names of a `--tools a,b` flag."""
    names = tuple(dict.fromkeys(part.strip() for part in text.split(",")))
    unknown = [name for name in names if name not in DEFAULT]
    if unknown:
        raise UnknownTool(
            f"unknown tool {', '.join(repr(name) for name in unknown)}: "
            f"choose among {', '.join(DEFAULT)}"
        )
    return names
