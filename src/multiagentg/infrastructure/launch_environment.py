"""Which variables the user started `mag` with, and which ones `mag` added.

Layer: infrastructure, a loose module: it imports nothing of the project.

At start-up `mag` fills its own environment: the keys of the protected store,
the active account of each provider, the `[server]` section. From then on nothing
tells those variables from the ones the user exported, and for some of them the
difference is a decision: a key the user exported for another program is a
choice, and the same key read from the store for a brain is not.

The names of what was added travel in the environment itself, in `ADDED`. That
is why a server that replaces itself (`agent_server/relevo.py`) does not lose
them, nor a `mag` started from the terminal of a conversation: the child
inherits the variables and, with them, the list. Names only, no
value: the list says nothing a process that reads the environment did not know.
"""

import contextlib
from collections.abc import Iterator, Mapping, MutableMapping

#: The names `mag` added or changed after it was started, separated by commas.
#: It does not start with `MAG_`: the agent's commands lose every variable that
#: does and keep the others, so a `mag` started from a conversation's terminal
#: would find the keys without the list that says whose they are.
ADDED = "MULTIAGENTG_ADDED_VARIABLES"


def _added(environ: Mapping[str, str]) -> set[str]:
    return {name for name in environ.get(ADDED, "").split(",") if name}


@contextlib.contextmanager
def recording(environ: MutableMapping[str, str]) -> Iterator[None]:
    """Note every variable the block adds to `environ` or changes in it.

    What was noted before stays noted, and a block that fails half way still
    notes what it had added.
    """
    before = dict(environ)
    try:
        yield
    finally:
        changed = {
            name
            for name, value in dict(environ).items()
            if name != ADDED and before.get(name) != value
        }
        names = _added(environ) | changed
        if names:
            environ[ADDED] = ",".join(sorted(names))


def given_by_the_user(name: str, environ: Mapping[str, str]) -> bool:
    """True when `environ` has the variable and it was there when `mag` started."""
    return name in environ and name not in _added(environ)
