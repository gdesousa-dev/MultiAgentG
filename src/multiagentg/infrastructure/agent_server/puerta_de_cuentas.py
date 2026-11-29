"""The port the provider accounts need, wired to the real execution gate (B-09).

Layer: infrastructure. `infrastructure/cerebros` decides what a credential
command needs --the execution gate's yes, with `ORIGEN_CEREBRO` as the surface
that asks-- without importing the gate: that import would make a cycle between
the two components (R5, `tooling/layers`), and the run and the server already
import `cerebros` to apply their accounts. This module is the one place where
the two meet.

`autorizar_comando_de_cuenta` is what the account manager receives as its
`autorizar`: it asks the gate with the origin of the surface, in the terms of
the workspace it is given --an unsupervised run space gets the policy's own
refusal instead of a confirmation nobody will answer-- and translates the
gate's `EjecucionNoAutorizada` into `cerebros.ComandoNoAutorizada`, which
carries the gate's motive and never the credential.
"""


def autorizar_comando_de_cuenta(comando: str, cwd: str = "") -> None:
    """Ask the execution gate about the credential command of an account.

    Returns when the command may run. Raises `ComandoNoAutorizada` --with the
    gate's own motive-- when it may not, which is the only thing a caller
    needs to know: the command did not run, and the account answers as a
    profile with a missing key.
    """
    from multiagentg.infrastructure.agent_server.gate_ejecucion import (
        ORIGEN_CEREBRO,
        EjecucionNoAutorizada,
        autorizar_comando,
    )
    from multiagentg.infrastructure.automatizaciones import politica
    from multiagentg.infrastructure.cerebros.cuentas import ComandoNoAutorizada

    try:
        autorizar_comando(
            comando,
            cwd,
            sin_supervision=politica.es_espacio_de_corrida(cwd or None),
            origen=ORIGEN_CEREBRO,
        )
    except EjecucionNoAutorizada as error:
        detalle = error.detalle if isinstance(error.detalle, dict) else {}
        raise ComandoNoAutorizada(str(detalle.get("motivo", ""))) from None
