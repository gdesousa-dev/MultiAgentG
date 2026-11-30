"""One provider account: who answers for a provider, and how (B-09).

Pure data and pure rules: no disk, no gate, no clock. Where the credential of
an account lives depends on its method, and that is infrastructure's business
(`infrastructure/cerebros`); what an account IS --its name, its method, the
variable it answers with-- is decided here, once.

Four methods, one per way a provider credential reaches the product:

- ``clave``: an API key the user pastes once. The value goes to the protected
  store (ADR 0061, `infrastructure/clave_secretos`) and is exported under the
  account's variable when the account is the active one.
- ``oauth``: the token a login flow issued. It is a credential like any other,
  so it is kept in the same protected store; the login flow itself belongs to
  the desktop app, and what this layer records is the account that holds the
  token, never the token.
- ``comando``: nothing is stored. A command prints the credential on its
  standard output every time it is needed, and whether that command runs is a
  decision of the execution gate (`agent_server.gate_ejecucion
  .autorizar_comando`), never of this module.
- ``entorno``: nothing is stored either. The credential is already in the
  environment of the process that starts the product, under the account's
  variable, and this layer only names it.

No method puts the credential in a file of this layer, in an argument or in a
log: an account names WHERE the credential comes from, and the value only ever
exists in the process that uses it.
"""

import re
from dataclasses import dataclass

#: An API key pasted once; its value lives in the protected store (ADR 0061).
METODO_CLAVE = "clave"
#: The token a login flow issued; the same protected store holds it.
METODO_OAUTH = "oauth"
#: A command that prints the credential; nothing is stored, the gate decides.
METODO_COMANDO = "comando"
#: A variable already in the environment; nothing is stored, nothing is run.
METODO_ENTORNO = "entorno"

#: The four authentication methods, in the order the guide explains them.
METODOS = (METODO_CLAVE, METODO_OAUTH, METODO_COMANDO, METODO_ENTORNO)

#: The methods whose credential is kept in the protected store. The other two
#: hold nothing: one reads the environment, the other runs a command.
METODOS_GUARDADOS = (METODO_CLAVE, METODO_OAUTH)

#: A provider name and an account name: the shape a brain profile name has
#: (`domain.brain.PROFILE_NAME`), because a provider IS a profile name and an
#: account is one identity of it.
CUENTA_NAME = re.compile(r"[a-z0-9_-]{1,32}")

#: The variable an account answers with: the shape
#: `infrastructure/clave_secretos` accepts for the names it files credentials
#: under, because a stored credential is filed under that very name.
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")


class CuentaError(ValueError):
    """An account that cannot exist, or a registry that cannot be read.

    One error for the whole feature --a malformed name, a method that does not
    exist, a variable that already answers for another account, a corrupt
    registry file-- because every one of them means the same thing to whoever
    asks: this account cannot be used as asked.
    """


@dataclass(frozen=True, slots=True)
class Cuenta:
    """One account of one provider, without its credential.

    `nombre` identifies the account inside its provider (activate, rename and
    delete speak of it). `metodo` is one of `METODOS`. `env` is the variable
    the account answers with: the one the profile declares as `api_key_env`
    points at, the one a stored credential is filed under, and the one the
    runtime exports when this account is the active one. `comando` is the
    command that prints the credential, and only a `comando` account has one.
    """

    nombre: str
    metodo: str
    env: str
    comando: str = ""

    def __post_init__(self) -> None:
        if (
            not isinstance(self.nombre, str)
            or CUENTA_NAME.fullmatch(self.nombre) is None
        ):
            raise CuentaError(
                f"nombre de cuenta no válido: {self.nombre!r} (a-z, 0-9, _ o -, máx 32)"
            )
        if self.metodo not in METODOS:
            raise CuentaError(
                f"método {self.metodo!r} no válido "
                f"(esperado uno de {', '.join(METODOS)})"
            )
        if not isinstance(self.env, str) or ENV_NAME.fullmatch(self.env) is None:
            raise CuentaError(
                f"variable no válida: {self.env!r} (MAYÚSCULAS, dígitos y _, "
                "empieza por letra, 64 como mucho)"
            )
        comando = self.comando.strip() if isinstance(self.comando, str) else ""
        if self.metodo == METODO_COMANDO and not comando:
            raise CuentaError(
                "una cuenta de método comando necesita el comando que imprime "
                "la credencial"
            )
        if self.metodo != METODO_COMANDO and comando:
            raise CuentaError(
                f"solo una cuenta de método {METODO_COMANDO} lleva comando: "
                f"el método {self.metodo!r} no ejecuta nada"
            )
        object.__setattr__(self, "comando", comando)

    def es_guardada(self) -> bool:
        """True when the credential of this account lives in the protected store."""
        return self.metodo in METODOS_GUARDADOS


@dataclass(frozen=True, slots=True)
class ProveedorDeCuentas:
    """The accounts of one provider, and which of them answers.

    `activa` is the name of the account the runtime uses, or `""` when the
    provider has accounts but none answers. `cuentas` is the whole set, in
    the order the registry file holds them.
    """

    proveedor: str
    activa: str
    cuentas: tuple[Cuenta, ...]
