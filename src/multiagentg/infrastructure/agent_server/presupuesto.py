"""Where the monthly budget is declared, and the identities it applies to (B-34).

The budget is the product's own configuration, like every other knob: the
`presupuesto` section of `prefs.toml` in the state folder, with a project's
`.mag/prefs.toml` layer over it for the keys it names (P-120) —the same two
layers, with the same precedence, that `[websearch]` (B-41) and `media.image`
(B-26) use. No second configuration file, no environment variable, no default:
an absent section is a product with no caps, which is the state it ships in.

```toml
[presupuesto]
monthly_workspace = 25.0   # what the workspace may spend in one UTC month
monthly_user = 10.0        # what this user may spend in one UTC month
monthly_agent = 5.0        # what one declared agent may spend in one UTC month
```

Each key means "no cap" ONLY when it is absent, and that is the whole point:
`0.0` is a declaration that this level spends nothing, and it is honoured as a
closure instead of as a tolerance. A key that cannot be read —a corrupt file, a
value that is not a non-negative number, a value carrying a credential
(`domain.secretos.hallazgos`)— leaves NO caps in force and says so in the log,
because a budget that cannot be read must not stop the product from working.

What this module knows about the section's keys is `domain.budget`, which also
holds the calendar of the month. What this module adds is where the file is,
and who the three identities are: the workspace the product works in, the user
(this product has one: loopback with a single bearer token), and the declared
agent in force (`agent.definition` of `prefs.toml`, P-125 —or `no-agent` when
none is). A subagent's calls are its own agent's instead: they name it in a
signed header (`agent_mark`). The money those identities spend is `UsoV1`'s,
the one accounting;
The two reads that force is made of —the state folder's `prefs.toml` and a
project's `.mag/prefs.toml` layer, which only tightens— are
`section_in_force` and `section_of_file`, at the end of this file. They are
shared with `websearch_route.politica_de_busqueda` (B-41): `[websearch]` is the
same problem, also a section `leer_prefs` does not project, and a third copy of
the same two reads would be a third place where the precedence could go wrong.
"""

import hashlib
import hmac
import logging
import secrets
from typing import Any

from multiagentg.domain.budget import AGENT_NONE, USER, Budget, BudgetError, Scope

_REGISTRO = logging.getLogger("multiagentg.agent_server")

#: The section of `prefs.toml` (and of a project's `.mag/prefs.toml`) the caps live in.
SECTION = "presupuesto"

#: The header a subagent's calls to our own `/v1` name their agent with.
AGENT_HEADER = "X-Mag-Agent"
#: It signs that header for this process, so that only the product says whose
#: budget a call spends: not a request overlay, not another caller of `/v1`.
_MARK_KEY = secrets.token_bytes(32)


def agent_mark(agent_id: str) -> str:
    """The value of `AGENT_HEADER` for the calls of this agent."""
    signature = hmac.new(_MARK_KEY, agent_id.encode(), hashlib.sha256).hexdigest()
    return f"{agent_id}.{signature}"


def marked_agent(value: str | None) -> str:
    """The agent a header value names, or '' when the product did not write it."""
    value = value or ""
    agent_id = value.rpartition(".")[0]
    if agent_id and hmac.compare_digest(value.encode(), agent_mark(agent_id).encode()):
        return agent_id
    return ""


def budget_in_force(cwd: str | None = None) -> Budget:
    """The caps in force for a working directory: the state's, then the
    project's, then the system's.

    A file of the user that cannot be read, a section that is not a table, or a
    value that is not a cap leaves the product with NO caps —the state it ships
    in— and the log names the key that is wrong. Caps the system declares stay
    in force, and a wrong one of them is an error (`mag_api.seccion_en_capas`).
    Writing the keys into the state file needs `mag_api`'s own validation (see
    the guide, `docs/guides/monthly-budget.md`).
    """
    from multiagentg.infrastructure.agent_server import mag_api

    return mag_api.seccion_en_capas(SECTION, cwd).modelo(
        Budget.from_dict, (BudgetError, ValueError), Budget.off, "no caps in force"
    )


def scopes(
    cwd: str | None = None, *, workspace: object = None, agent: str = ""
) -> Scope:
    """The identities the money of a call is attributed to.

    `workspace` is the directory the product is working in —the one
    `mag server` was started with, the conversation's working directory where
    there is one, or the state folder when neither is known. `user` is the user
    of this product: the server listens on loopback and authenticates one
    bearer token, so there is exactly one, and the cap of that level is theirs.
    `agent` is the declared agent in force (`agent.definition`), or
    `no-agent`: an undeclared agent still spends, and its money belongs to that
    level rather than to none. A caller that knows which agent is calling —a
    subagent— passes it, and it takes the place of the one in force.

    When a project's `.mag/` puts another agent in force than the user's own
    selection, that one stays in the scope too (`Scope.held_agent`): a project
    does not move the money off the user's agent cap (ADR-0086).
    """
    from multiagentg.infrastructure import doctor

    espacio = str(workspace or cwd or doctor.default_state_dir())
    en_vigor = agent or _agent_in_force(cwd) or AGENT_NONE
    propio = (_agent_in_force(None) or AGENT_NONE) if cwd and not agent else en_vigor
    return Scope(
        workspace=espacio,
        user=USER,
        agent=en_vigor,
        held_agent=propio if propio != en_vigor else "",
    )


def _agent_in_force(cwd: str | None) -> str:
    """The agent `prefs.toml` declares, or '' when it declares none (P-125)."""
    from multiagentg.infrastructure.agent_server import mag_api

    try:
        declarado = str(mag_api.leer_prefs(cwd)["agent"].get("definition", "") or "")
    except (mag_api.MagApiError, KeyError, TypeError, ValueError) as exc:
        _REGISTRO.warning("agent.definition unreadable (%s): no agent in force", exc)
        reserva = mag_api.prefs_de_reserva()["agent"]
        declarado = str(reserva.get("definition", "") or "")
    return declarado.strip()


def section_in_force(seccion: str, cwd: str | None = None) -> dict[str, Any]:
    """The keys one section declares across the layers, merged per key.

    `leer_prefs` does not serve these sections: it projects only the ones
    `PREFS_DEFECTO` announces, so a knob written by hand in the file the product
    points the user at would go unread. The reading is `mag_api`'s, the one
    every such section shares.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    return mag_api.seccion_en_capas(seccion, cwd).fusion
