"""Provider accounts: several per provider, over the protected store (B-09).

Layer: infrastructure. The registry lives in `cuentas.toml` of the state
folder --the same folder `brains.toml` and `prefs.toml` live in, with the same
reader and writer shape (`infrastructure/brain_profiles/profiles.py` is the
precedent)-- and the credentials live in the protected store the product
already has for them (ADR 0061, `infrastructure/clave_secretos`), never in
this file.

What an account is is decided in `domain/cuenta.py`. What this module adds is
where the registry is and what each operation does:

- several accounts per provider, each with a name inside it, and one active
  account: `activar` picks it, `renombrar` and `borrar` keep the provider
  consistent (a deleted active account leaves the first of the rest active,
  and an empty provider leaves no table behind).
- where the credential of an account comes from (`credencial_de`): the
  environment for `entorno`, the protected store for `clave` and `oauth`, and
  for `comando` a command that prints it --which does not run until the
  execution gate authorizes it.
- `aplicar_a_entorno`: at `mag server` and `mag run`, the active account of a
  provider answers under the variable its profile declares (`api_key_env`),
  which is the only place `resolve_api_key` reads a key from. What the
  environment already has wins, like `cargar_claves`: the one who starts the
  server decides.

The gate is a PORT this module does not import. That a command runs is the
execution gate's decision (`agent_server.gate_ejecucion.autorizar_comando`,
with `ORIGEN_CEREBRO` so the tray names the surface), and importing it from
here would make a cycle between the two components (R5,
`tooling/layers`): the run and the server already import this module to apply
their accounts. So whoever resolves a `comando` credential passes `autorizar`
in --the one callable that asks the gate-- and the adapter that wires the real
gate to it lives beside the gate itself
(`agent_server/puerta_de_cuentas.py`). Without an `autorizar` a command
account resolves to nothing and says so in the log: the command does not run.
The gate's refusal reaches the caller as `ComandoNoAutorizada`, carrying the
gate's own motive and never the credential.

No operation of this module writes a credential to `cuentas.toml`, to an
argument or to a log: the registry names methods, variables, commands and the
active account, and the value only ever exists in the process that uses it.
"""

import logging
import os
import subprocess
import tomllib
from collections.abc import Callable, MutableMapping
from pathlib import Path

from multiagentg.domain.brain import PROFILE_NAME
from multiagentg.domain.cuenta import (
    METODO_COMANDO,
    METODO_ENTORNO,
    Cuenta,
    CuentaError,
    ProveedorDeCuentas,
)
from multiagentg.domain.secretos import contiene_secreto
from multiagentg.infrastructure import clave_secretos, doctor

log = logging.getLogger(__name__)


class ComandoNoAutorizada(RuntimeError):
    """The gate refused the credential command, so the command did not run.

    The message is the gate's own motive --the rule that denied it, the
    confirmation nobody gave-- and never the credential: an account whose
    command is refused answers as a profile with a missing key, which the
    product already knows how to be.
    """


#: The registry file, in the state folder, next to `brains.toml`. The accounts
#: of every provider live under one `[cuentas.<proveedor>]` table each.
CUENTAS_FILENAME = "cuentas.toml"

#: Seconds a credential command gets to print its value. A command that takes
#: longer than this is not a credential command, and the gate already said the
#: command may run.
SEGUNDOS_DEL_COMANDO = 30.0


def _estado(state_dir: Path | None) -> Path:
    return Path(state_dir) if state_dir is not None else doctor.default_state_dir()


def _ruta(state_dir: Path | None) -> Path:
    return _estado(state_dir) / CUENTAS_FILENAME


def _documento(state_dir: Path | None):
    """The registry as a tomlkit document, or a new one when there is none."""
    import tomlkit

    ruta = _ruta(state_dir)
    try:
        return tomlkit.parse(ruta.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        doc = tomlkit.document()
        doc["cuentas"] = tomlkit.table()
        return doc
    except OSError as exc:
        raise CuentaError(f"no se puede leer {ruta}: {exc}") from exc
    except ValueError as exc:
        raise CuentaError(f"{ruta} no es TOML válido: {exc}") from exc


def _guardar_documento(state_dir: Path | None, doc) -> None:
    import tomlkit

    ruta = _ruta(state_dir)
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(tomlkit.dumps(doc), encoding="utf-8")
    except OSError as exc:
        raise CuentaError(f"no se puede escribir {ruta}: {exc}") from exc


def _tabla_proveedor(doc, proveedor: str):
    """The provider's table, created when the provider has none yet."""
    import tomlkit

    cuentas = doc.get("cuentas")
    if cuentas is None:
        cuentas = tomlkit.table()
        doc["cuentas"] = cuentas
    tabla = cuentas.get(proveedor)
    if tabla is None:
        tabla = tomlkit.table()
        tabla["activa"] = ""
        tabla["cuentas"] = tomlkit.aot()
        cuentas[proveedor] = tabla
    return tabla


def _fila(cuenta: Cuenta):
    import tomlkit

    fila = tomlkit.table()
    fila["nombre"] = cuenta.nombre
    fila["metodo"] = cuenta.metodo
    fila["env"] = cuenta.env
    if cuenta.comando:
        fila["comando"] = cuenta.comando
    return fila


def _parse_cuenta(proveedor: str, raw: object) -> Cuenta:
    if not isinstance(raw, dict):
        raise CuentaError(
            f"cuenta de {proveedor!r} que no es una tabla: {type(raw).__name__}"
        )
    try:
        return Cuenta(
            nombre=str(raw.get("nombre", "")),
            metodo=str(raw.get("metodo", "")),
            env=str(raw.get("env", "")),
            comando=str(raw.get("comando", "") or ""),
        )
    except CuentaError as exc:
        raise CuentaError(f"cuenta de {proveedor!r}: {exc}") from exc


def cargar(state_dir: Path | None = None) -> dict[str, ProveedorDeCuentas]:
    """Every provider with its accounts, or `{}` when there is no registry yet.

    A corrupt file is an error with its path: a registry nobody can read is a
    registry that cannot say which account answers for a provider, and the
    caller decides what that means (`aplicar_a_entorno` leaves every variable
    alone and says so in the log).
    """
    ruta = _ruta(state_dir)
    try:
        texto = ruta.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise CuentaError(f"no se puede leer {ruta}: {exc}") from exc
    try:
        data = tomllib.loads(texto)
    except ValueError as exc:
        raise CuentaError(f"{ruta} no es TOML válido: {exc}") from exc
    bloque = data.get("cuentas", {})
    if not isinstance(bloque, dict):
        raise CuentaError(f"{ruta}: [cuentas] debe ser una tabla de proveedores")
    tienda: dict[str, ProveedorDeCuentas] = {}
    for proveedor, crudo in bloque.items():
        if not isinstance(crudo, dict):
            raise CuentaError(
                f"{ruta}: el proveedor {proveedor!r} no es una tabla "
                f"({type(crudo).__name__})"
            )
        filas = crudo.get("cuentas", [])
        if not isinstance(filas, list):
            raise CuentaError(f"{ruta}: {proveedor!r}: cuentas debe ser una lista")
        activa = crudo.get("activa", "")
        if not isinstance(activa, str):
            raise CuentaError(f"{ruta}: {proveedor!r}: activa debe ser texto")
        cuentas = tuple(_parse_cuenta(proveedor, fila) for fila in filas)
        nombres = [cuenta.nombre for cuenta in cuentas]
        if len(set(nombres)) != len(nombres):
            raise CuentaError(f"{ruta}: {proveedor!r}: nombre de cuenta repetido")
        tienda[proveedor] = ProveedorDeCuentas(
            proveedor=proveedor, activa=activa, cuentas=cuentas
        )
    return tienda


def cuenta_activa(proveedor: ProveedorDeCuentas) -> Cuenta | None:
    """The active account of a provider, or `None` when none answers."""
    if not proveedor.activa:
        return None
    for cuenta in proveedor.cuentas:
        if cuenta.nombre == proveedor.activa:
            return cuenta
    return None


def env_en_uso(
    state_dir: Path | None, env: str, omitir: tuple[str, ...] = ()
) -> str | None:
    """The account that already files its credential under `env`, if any.

    The protected store files credentials by variable name, so two accounts
    that answer with the same variable would overwrite each other's secret.
    The check spans every provider, because the store does. `omitir` is the
    (provider, account) the caller is about to write, so a rename or a re-add
    does not collide with itself.
    """
    for proveedor, bloque in cargar(state_dir).items():
        for cuenta in bloque.cuentas:
            if (
                cuenta.es_guardada()
                and cuenta.env == env
                and (proveedor, cuenta.nombre) != omitir
            ):
                return f"{proveedor}/{cuenta.nombre}"
    return None


def _exigir_cuenta(
    state_dir: Path | None, proveedor: str, nombre: str
) -> tuple[ProveedorDeCuentas, Cuenta]:
    tienda = cargar(state_dir)
    bloque = tienda.get(proveedor)
    if bloque is None:
        raise CuentaError(f"el proveedor {proveedor!r} no tiene cuentas")
    for cuenta in bloque.cuentas:
        if cuenta.nombre == nombre:
            return bloque, cuenta
    raising = sorted(otra.nombre for otra in bloque.cuentas)
    raise CuentaError(
        f"la cuenta {proveedor}/{nombre} no existe (las que hay: {', '.join(raising)})"
    )


def agregar(
    state_dir: Path | None,
    *,
    proveedor: str,
    nombre: str,
    metodo: str,
    env: str,
    comando: str = "",
    secreto: str = "",
) -> Cuenta:
    """Adds one account to a provider. The credential, when the method keeps
    one, goes to the protected store and never to the registry.

    `secreto` is the credential of the stored methods (`clave`, `oauth`) and
    it arrives from whoever calls this: the CLI reads it from the standard
    input, never from an argument (P-092). The first account of a provider
    becomes its active one; the ones added after do not move it.
    """
    estado = _estado(state_dir)
    if PROFILE_NAME.fullmatch(proveedor) is None:
        raise CuentaError(
            f"nombre de proveedor no válido: {proveedor!r} (a-z, 0-9, _ o -, máx 32)"
        )
    cuenta = Cuenta(nombre=nombre, metodo=metodo, env=env, comando=comando)
    if cuenta.metodo == METODO_COMANDO and contiene_secreto(cuenta.comando):
        raise CuentaError(
            "el comando lleva una credencial: una clave viaja por la entrada "
            "estándar con el método clave, nunca por un argumento ni por un "
            "fichero (P-092, ADR 0061)"
        )
    existente = cargar(estado).get(proveedor)
    if existente is not None:
        for otra in existente.cuentas:
            if otra.nombre == cuenta.nombre:
                raise CuentaError(
                    f"la cuenta {proveedor}/{cuenta.nombre} ya existe: "
                    "usa activate, rename o remove"
                )
    valor = secreto.strip() if isinstance(secreto, str) else ""
    if cuenta.es_guardada():
        ocupada = env_en_uso(estado, cuenta.env)
        if ocupada is not None:
            raise CuentaError(
                f"la variable {cuenta.env} ya guarda la credencial de {ocupada}: "
                "cada cuenta guardada responde con su propia variable"
            )
        if not valor:
            raise CuentaError(
                f"la cuenta {proveedor}/{cuenta.nombre} necesita su credencial "
                "por la entrada estándar"
            )
        clave_secretos.guardar_clave(estado, cuenta.env, valor)
    elif valor:
        raise CuentaError(
            f"el método {cuenta.metodo!r} no guarda ninguna credencial: la "
            f"variable {cuenta.env} se lee del entorno o del comando"
        )
    doc = _documento(estado)
    tabla = _tabla_proveedor(doc, proveedor)
    primera = not tabla["cuentas"]
    tabla["cuentas"].append(_fila(cuenta))
    if primera:
        tabla["activa"] = cuenta.nombre
    _guardar_documento(estado, doc)
    return cuenta


def activar(state_dir: Path | None, proveedor: str, nombre: str) -> Cuenta:
    """Make `nombre` the account of `proveedor` that answers."""
    estado = _estado(state_dir)
    _exigir_cuenta(estado, proveedor, nombre)
    doc = _documento(estado)
    _tabla_proveedor(doc, proveedor)["activa"] = nombre
    _guardar_documento(estado, doc)
    return _exigir_cuenta(estado, proveedor, nombre)[1]


def renombrar(
    state_dir: Path | None, proveedor: str, nombre: str, nuevo: str
) -> Cuenta:
    """Rename an account. Its method, its variable and its credential stay.

    A name is an identity, not a credential: renaming moves which account is
    the active one (when it was) and nothing else, so the protected store is
    not touched.
    """
    estado = _estado(state_dir)
    if PROFILE_NAME.fullmatch(nuevo) is None:
        raise CuentaError(
            f"nombre de cuenta no válido: {nuevo!r} (a-z, 0-9, _ o -, máx 32)"
        )
    bloque, cuenta = _exigir_cuenta(estado, proveedor, nombre)
    for otra in bloque.cuentas:
        if otra.nombre == nuevo:
            raise CuentaError(f"la cuenta {proveedor}/{nuevo} ya existe")
    nueva = Cuenta(
        nombre=nuevo, metodo=cuenta.metodo, env=cuenta.env, comando=cuenta.comando
    )
    doc = _documento(estado)
    tabla = _tabla_proveedor(doc, proveedor)
    for fila in tabla["cuentas"]:
        if fila.get("nombre") == nombre:
            fila["nombre"] = nuevo
            break
    if tabla.get("activa") == nombre:
        tabla["activa"] = nuevo
    _guardar_documento(estado, doc)
    return nueva


def borrar(state_dir: Path | None, proveedor: str, nombre: str) -> str:
    """Delete an account, and its credential when the method stored one.

    Returns the name of the account that answers for the provider now: the
    first of the rest when the deleted one was the active account, and `""`
    when the provider is left without accounts --in which case its table
    leaves the registry too.
    """
    import tomlkit

    estado = _estado(state_dir)
    _bloque, cuenta = _exigir_cuenta(estado, proveedor, nombre)
    doc = _documento(estado)
    tabla = _tabla_proveedor(doc, proveedor)
    era_activa = tabla.get("activa") == nombre
    restantes = [fila for fila in tabla["cuentas"] if fila.get("nombre") != nombre]
    if cuenta.es_guardada():
        # The stored credential goes with the account: a secret nobody points
        # at is a secret nobody remembers to delete.
        clave_secretos.quitar_clave(estado, cuenta.env)
    if not restantes:
        doc["cuentas"].pop(proveedor, None)
        _guardar_documento(estado, doc)
        return ""
    lista = tomlkit.aot()
    for fila in restantes:
        lista.append(fila)
    tabla["cuentas"] = lista
    if era_activa:
        tabla["activa"] = str(restantes[0].get("nombre", ""))
    _guardar_documento(estado, doc)
    return str(tabla.get("activa", ""))


def credencial_de(
    state_dir: Path | None,
    cuenta: Cuenta,
    *,
    cwd: str = "",
    autorizar: Callable[[str, str], None] | None = None,
) -> str | None:
    """The credential of one account, from where its method says.

    `entorno` reads the variable of this process. `clave` and `oauth` read the
    protected store with its own reader (`cargar_claves`), so there is no
    second path to the disk the secrets live on. `comando` asks the gate first
    through `autorizar` --the one callable that asks it-- and runs the command
    only after the gate says yes.

    A command the gate refuses does not run: the refusal reaches the caller as
    `ComandoNoAutorizada`, carrying the gate's motive. Without an `autorizar`
    nothing runs either: a `comando` account resolves to nothing and says so in
    the log, because this module never decides over a command by itself. A
    command that runs and prints nothing, or fails, also leaves the account
    without a credential, and says so in the log too.
    """
    estado = _estado(state_dir)
    if cuenta.metodo == METODO_ENTORNO:
        return os.environ.get(cuenta.env) or None
    if cuenta.es_guardada():
        entorno: dict[str, str] = {}
        clave_secretos.cargar_claves(estado, entorno)
        return entorno.get(cuenta.env) or None
    return _credencial_por_comando(cuenta, cwd, autorizar)


def _credencial_por_comando(
    cuenta: Cuenta, cwd: str, autorizar: Callable[[str, str], None] | None
) -> str | None:
    """The credential a command prints, after the gate authorized the command."""
    if autorizar is None:
        log.warning(
            "la cuenta %s es de método comando y esta llamada no trae la puerta "
            "que lo autoriza: no se ejecuta nada",
            cuenta.nombre,
        )
        return None
    autorizar(cuenta.comando, cwd or "")
    try:
        resultado = subprocess.run(
            cuenta.comando,
            shell=True,
            capture_output=True,
            text=True,
            cwd=cwd or None,
            timeout=SEGUNDOS_DEL_COMANDO,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        log.warning(
            "el comando de la cuenta %s no se pudo ejecutar (%s)",
            cuenta.nombre,
            type(exc).__name__,
        )
        return None
    if resultado.returncode != 0:
        log.warning(
            "el comando de la cuenta %s terminó con código %s",
            cuenta.nombre,
            resultado.returncode,
        )
        return None
    valor = resultado.stdout.strip()
    if not valor:
        log.warning(
            "el comando de la cuenta %s no imprimió ninguna credencial", cuenta.nombre
        )
    return valor or None


def _perfiles(state_dir: Path) -> dict:
    from multiagentg.infrastructure.brain_profiles.profiles import (
        BrainProfilesError,
        load_brain_profiles,
    )

    try:
        return load_brain_profiles(state_dir).profiles
    except BrainProfilesError as exc:
        log.warning(
            "brains.toml no da perfiles utilizables (%s): ninguna variable de "
            "cuenta que llenar",
            exc,
        )
        return {}


def aplicar_a_entorno(
    state_dir: Path | None,
    entorno: MutableMapping[str, str],
    perfiles: dict | None = None,
    *,
    cwd: str = "",
    autorizar: Callable[[str, str], None] | None = None,
) -> list[str]:
    """The active account of each provider answers under its profile's variable.

    `entorno` is the mapping the server (or the run) is about to use, and
    `perfiles` the profiles already loaded --`name -> BrainProfile`-- or
    `None` to read them here. A profile is served when it declares
    `api_key_env` and a provider with its name has an active account.
    `autorizar` is the port a `comando` account needs (the gate's decision,
    see `autorizar_comando_de_cuenta` in `agent_server/puerta_de_cuentas.py`);
    without it, a command account answers as a profile with a missing key.

    What the environment already has wins, like `cargar_claves`: the one who
    starts the server decides. A credential the gate refuses to produce
    leaves the variable alone and says so in the log, because a provider
    without a key is a state the product already handles --it does not get a
    key by skipping the gate. A registry that cannot be read leaves every
    variable alone too, for the same reason: an unreadable file must not stop
    the server from starting. Returns the names of the variables it filled.
    """
    estado = _estado(state_dir)
    try:
        tienda = cargar(estado)
    except CuentaError as exc:
        log.warning("%s ilegible (%s): ninguna cuenta responde", CUENTAS_FILENAME, exc)
        return []
    if not tienda:
        return []

    if perfiles is None:
        perfiles = _perfiles(estado)
    aplicadas: list[str] = []
    for proveedor, bloque in tienda.items():
        perfil = perfiles.get(proveedor)
        if perfil is None or not getattr(perfil, "api_key_env", ""):
            continue
        variable = str(perfil.api_key_env)
        if variable in entorno:
            continue
        cuenta = cuenta_activa(bloque)
        if cuenta is None:
            continue
        try:
            valor = credencial_de(estado, cuenta, cwd=cwd, autorizar=autorizar)
        except ComandoNoAutorizada as error:
            log.warning(
                "la cuenta %s/%s no dio su credencial: la puerta no autorizó su "
                "comando (%s)",
                proveedor,
                cuenta.nombre,
                error,
            )
            continue
        if valor:
            entorno[variable] = valor
            aplicadas.append(variable)
    return aplicadas
