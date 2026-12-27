"""The private destinations in force: what the user's own file allows.

The `[web]` section is read from ONE file, the `prefs.toml` of the state folder.
There is no working directory to pass here, on purpose: a repository, a plugin, an
agent definition or the model cannot be the one that opens the user's network, and
a project that declares the section is refused where its layer is read
(`mag_api`). The machine's administrator can only take away: what the system file
declares caps the user's list and allows nothing by itself.

It never raises. A list that cannot be honoured, in either file, allows nothing
and says so in the log, which is the strictest answer there is.

Layer: infrastructure.
"""

import logging

from multiagentg.domain.private_destinations import (
    NOTHING,
    SECTION,
    PrivateDestinations,
    PrivateDestinationsError,
)
from multiagentg.infrastructure import doctor, managed_config
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.managed_config import ManagedConfigError

_LOG = logging.getLogger("multiagentg.agent_server")


def of_the_user() -> PrivateDestinations:
    """What the user allows now. It is read on every use, like the other knobs."""
    path = doctor.default_state_dir() / "prefs.toml"
    try:
        section = mag_api.seccion_de_fichero(managed_config.STATE, path, SECTION)
        allowed = PrivateDestinations.from_dict(section)
        if allowed == NOTHING:
            return NOTHING
        system = mag_api.seccion_en_capas(SECTION).sistema
        if system:
            allowed = allowed.capped_by(PrivateDestinations.from_dict(system))
    except (PrivateDestinationsError, ManagedConfigError, mag_api.MagApiError) as exc:
        _LOG.warning("[%s] cannot be honoured, nothing is allowed: %s", SECTION, exc)
        return NOTHING
    return allowed
