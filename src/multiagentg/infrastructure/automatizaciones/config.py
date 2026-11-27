"""Los topes y la configuración del servicio de automatizaciones en modo local.

El servicio vendido se configura con variables de entorno con prefijo
`AUTOMATION_` (modelos de `pydantic-settings`). Aquí no se usa el entorno para lo
que importa, por dos razones:

- el puerto y el token del servidor solo se conocen al arrancar (la ventana de
  escritorio elige un puerto libre y un token al azar), así que la configuración
  se deriva de ellos en tiempo de ejecución;
- lo que se pone en `os.environ` lo hereda cada proceso que el servidor lanza,
  entre ellos la terminal del agente: el token jamás va ahí (P-075). Los
  modelos de configuración del servicio admiten sus valores por constructor, que
  gana al entorno, y eso es lo que usa `servicio.preparar_configuracion`.

Los topes (`Topes`) son lo único que el usuario puede cambiar, por variables
`MAG_AUTOMATIZACIONES_*`. Cada uno tiene un valor por defecto prudente y un
mínimo y un máximo: un valor fuera de rango es un error, no se corrige solo.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

PREFIJO = "MAG_AUTOMATIZACIONES_"
#: `MAG_AUTOMATIZACIONES=0` apaga el servicio entero (no se monta nada).
INTERRUPTOR = "MAG_AUTOMATIZACIONES"
LOOPBACK = "127.0.0.1"
#: Una dirección que no responde nunca: donde el servicio vendido apuntaría a la
#: API de su nube. Con ella no hay camino a un tercero ni por un descuido.
DIRECCION_NULA = "http://127.0.0.1:9"

_NO = frozenset({"0", "false", "no", "off"})


class ConfiguracionInvalida(ValueError):
    """Un tope con un valor que no es un número dentro de su rango."""


@dataclass(frozen=True)
class Topes:
    """Lo que acota a un agente que corre solo.

    El tope en dinero o en tokens sigue abierto (P-053): estos acotan el tiempo,
    la concurrencia y el número de automatizaciones, que es lo que el servicio
    puede medir sin hablar con el proveedor del modelo.
    """

    #: Duración de una corrida cuando la automatización no dice otra (segundos).
    duracion_defecto_s: int = 600
    #: Lo máximo que una automatización puede pedir (segundos); pasado el plazo
    #: de la corrida, el proceso se mata.
    duracion_maxima_s: int = 1800
    #: Corridas a la vez. Un modelo local atiende una petición cada vez: más de
    #: dos solo hacen cola en el modelo y alargan todas.
    corridas_a_la_vez: int = 2
    #: Cuánto espera una corrida a que se libere un hueco antes de saltarse.
    espera_de_hueco_s: int = 120
    #: Automatizaciones activas (habilitadas y no borradas) que se admiten.
    automatizaciones_activas: int = 20
    #: Fallos seguidos que desactivan una automatización sola.
    fallos_seguidos: int = 3
    #: Si en esta ventana (horas) no hubo ningún acierto, los fallos seguidos la
    #: desactivan; una caída del modelo más corta que la ventana no cuenta.
    ventana_de_fallos_h: float = 1.0
    #: Cuánto se conserva la carpeta de una corrida terminada (segundos).
    retencion_del_espacio_s: int = 7 * 24 * 3600

    def __post_init__(self) -> None:
        _en_rango("duracion_defecto_s", self.duracion_defecto_s, 30, 24 * 3600)
        _en_rango("duracion_maxima_s", self.duracion_maxima_s, 30, 24 * 3600)
        if self.duracion_defecto_s > self.duracion_maxima_s:
            raise ConfiguracionInvalida(
                "duracion_defecto_s no puede pasar de duracion_maxima_s "
                f"({self.duracion_defecto_s} > {self.duracion_maxima_s})"
            )
        _en_rango("corridas_a_la_vez", self.corridas_a_la_vez, 1, 16)
        _en_rango("espera_de_hueco_s", self.espera_de_hueco_s, 1, 3600)
        _en_rango("automatizaciones_activas", self.automatizaciones_activas, 1, 500)
        _en_rango("fallos_seguidos", self.fallos_seguidos, 1, 100)
        _en_rango("ventana_de_fallos_h", self.ventana_de_fallos_h, 0.01, 24 * 30)
        _en_rango("retencion_del_espacio_s", self.retencion_del_espacio_s, 0, 10**8)

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str] | None = None) -> "Topes":
        """Los topes por defecto con lo que diga `MAG_AUTOMATIZACIONES_*`."""
        entorno = os.environ if entorno is None else entorno
        defecto = cls()
        return cls(
            duracion_defecto_s=_entero(
                entorno, "DURACION_S", defecto.duracion_defecto_s
            ),
            duracion_maxima_s=_entero(
                entorno, "DURACION_MAX_S", defecto.duracion_maxima_s
            ),
            corridas_a_la_vez=_entero(
                entorno, "CORRIDAS_A_LA_VEZ", defecto.corridas_a_la_vez
            ),
            espera_de_hueco_s=_entero(
                entorno, "ESPERA_DE_HUECO_S", defecto.espera_de_hueco_s
            ),
            automatizaciones_activas=_entero(
                entorno, "AUTOMATIZACIONES_ACTIVAS", defecto.automatizaciones_activas
            ),
            fallos_seguidos=_entero(
                entorno, "FALLOS_SEGUIDOS", defecto.fallos_seguidos
            ),
            ventana_de_fallos_h=_real(
                entorno, "VENTANA_DE_FALLOS_H", defecto.ventana_de_fallos_h
            ),
            retencion_del_espacio_s=_entero(
                entorno, "RETENCION_S", defecto.retencion_del_espacio_s
            ),
        )


def _en_rango(nombre: str, valor: float, minimo: float, maximo: float) -> None:
    if isinstance(valor, bool) or not minimo <= valor <= maximo:
        raise ConfiguracionInvalida(
            f"{nombre}={valor!r} fuera de rango (entre {minimo} y {maximo})"
        )


def _entero(entorno: Mapping[str, str], nombre: str, defecto: int) -> int:
    crudo = entorno.get(PREFIJO + nombre)
    if crudo is None or not crudo.strip():
        return defecto
    try:
        return int(crudo.strip())
    except ValueError as e:
        raise ConfiguracionInvalida(
            f"{PREFIJO}{nombre}={crudo!r} no es un número entero"
        ) from e


def _real(entorno: Mapping[str, str], nombre: str, defecto: float) -> float:
    crudo = entorno.get(PREFIJO + nombre)
    if crudo is None or not crudo.strip():
        return defecto
    try:
        return float(crudo.strip())
    except ValueError as e:
        raise ConfiguracionInvalida(
            f"{PREFIJO}{nombre}={crudo!r} no es un número"
        ) from e


def activado(entorno: Mapping[str, str] | None = None) -> bool:
    """False solo si `MAG_AUTOMATIZACIONES` dice que no (0, false, no, off)."""
    entorno = os.environ if entorno is None else entorno
    return entorno.get(INTERRUPTOR, "1").strip().lower() not in _NO


#: The values that switch the warming ON (`MAG_AUTOMATIZACIONES_CALENTAMIENTO`).
#: Unlike `INTERRUPTOR`, which mounts the whole service unless someone turns it
#: off, warming spends money: it says nothing, it stays off. A value that is
#: neither an explicit yes nor an explicit no is an error, never a guess.
_SI = frozenset({"1", "true", "on", "yes", "si", "sí"})


@dataclass(frozen=True)
class WarmingConfig:
    """Warming: transient keep-alive requests before the cache expires (B-16).

    Off by default (`enabled=False`): nobody spends money without asking for it.
    The bounds are the point, as in `Topes`: a value out of range is a
    configuration error seen at startup, not something silently corrected.

    - `interval_s`: the window counted from the last contact (a real call or a
      warming) to the moment the provider's cache would expire. The keep-alive
      goes out `lead_s` BEFORE that expiry, never after: late, the first real
      request would already have paid the cold start it was meant to avoid.
    - `lead_s`: that lead over the expiry.
    - `duration_s`: how long a profile keeps being warmed from its last real
      call. A profile nobody uses is never warmed, and one that stopped being
      used stops being warmed even with the switch on.
    - `prompt`: the content of the transient request, as small as its prompt.
    """

    enabled: bool = False
    interval_s: float = 300.0
    lead_s: float = 30.0
    duration_s: float = 3600.0
    prompt: str = "ping"

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ConfiguracionInvalida("enabled debe ser un booleano")
        _en_rango("interval_s", self.interval_s, 30, 24 * 3600)
        _en_rango("lead_s", self.lead_s, 1, 3600)
        _en_rango("duration_s", self.duration_s, 60, 7 * 24 * 3600)
        if self.lead_s >= self.interval_s:
            raise ConfiguracionInvalida(
                "lead_s debe quedarse corta respecto de interval_s "
                f"({self.lead_s} >= {self.interval_s}): el calentamiento sale "
                "antes de la caducidad o no sirve"
            )
        if self.duration_s < self.interval_s:
            raise ConfiguracionInvalida(
                "duration_s no puede ser más corta que interval_s "
                f"({self.duration_s} < {self.interval_s}): el perfil se dejaría "
                "de calentar antes del primer calentamiento"
            )
        if not isinstance(self.prompt, str) or not self.prompt.strip():
            raise ConfiguracionInvalida("prompt no puede estar vacío")
        if len(self.prompt) > 200:
            raise ConfiguracionInvalida("prompt no puede pasar de 200 caracteres")

    @classmethod
    def desde_entorno(cls, entorno: Mapping[str, str] | None = None) -> "WarmingConfig":
        """The defaults with what `MAG_AUTOMATIZACIONES_CALENTAMIENTO*` says."""
        entorno = os.environ if entorno is None else entorno
        return cls(
            enabled=_encendido(entorno),
            interval_s=_real(entorno, "CALENTAMIENTO_INTERVALO_S", 300.0),
            lead_s=_real(entorno, "CALENTAMIENTO_ANTICIPACION_S", 30.0),
            duration_s=_real(entorno, "CALENTAMIENTO_DURACION_S", 3600.0),
            prompt=_prompt(entorno),
        )


def _encendido(entorno: Mapping[str, str]) -> bool:
    """Whether warming is on: only with an explicit yes."""
    crudo = entorno.get(PREFIJO + "CALENTAMIENTO")
    if crudo is None or not crudo.strip():
        return False
    valor = crudo.strip().lower()
    if valor in _SI:
        return True
    if valor in _NO:
        return False
    raise ConfiguracionInvalida(
        f"{PREFIJO}CALENTAMIENTO={crudo!r} no se entiende: se enciende con "
        "1/true/on/yes/si y se apaga con 0/false/no/off"
    )


def _prompt(entorno: Mapping[str, str]) -> str:
    """El prompt transitorio del entorno, o `ping` si nadie escribió otro."""
    crudo = entorno.get(PREFIJO + "CALENTAMIENTO_PROMPT")
    if crudo is None or not crudo.strip():
        return "ping"
    return crudo.strip()


@dataclass(frozen=True)
class ConfigAutomatizaciones:
    """Lo que el servicio necesita saber del servidor en que se monta.

    `token` es el del servidor (el mismo que pide `X-Session-API-Key`): con él se
    autentican las peticiones al servicio, las llamadas del servicio al servidor
    de agentes y las devoluciones de llamada de cada corrida. Es un secreto: no
    aparece en `repr` ni en los registros.
    """

    carpeta: Path
    puerto: int
    token: str
    topes: Topes = Topes()
    host: str = LOOPBACK

    def __post_init__(self) -> None:
        if not self.token or not self.token.strip():
            raise ConfiguracionInvalida(
                "el servicio de automatizaciones exige el token del servidor"
            )
        if self.host != LOOPBACK:
            raise ConfiguracionInvalida(
                f"el servicio solo se monta en {LOOPBACK}, no en {self.host!r}"
            )
        if not 1 <= self.puerto <= 65535:
            raise ConfiguracionInvalida(f"puerto fuera de rango: {self.puerto}")

    def __repr__(self) -> str:
        return (
            f"ConfigAutomatizaciones(carpeta={str(self.carpeta)!r}, "
            f"puerto={self.puerto}, token=<oculto>, topes={self.topes!r})"
        )

    @property
    def url(self) -> str:
        """La URL del propio servidor: el servidor de agentes y el servicio son uno."""
        return f"http://{self.host}:{self.puerto}"

    @property
    def base_de_datos(self) -> Path:
        return self.carpeta / "automatizaciones.db"

    @property
    def almacen(self) -> Path:
        """Donde el servicio guarda los guiones empaquetados de cada automatización."""
        return self.carpeta / "almacen"

    @property
    def espacio(self) -> Path:
        """Base de las carpetas de trabajo: una por corrida, en `automation-runs/`."""
        return self.carpeta / "espacio"

    @property
    def raiz_de_corridas(self) -> Path:
        return self.espacio / "automation-runs"

    @property
    def registros(self) -> Path:
        """El registro de salida de cada corrida; fuera de la carpeta del agente."""
        return self.carpeta / "registros"

    def url_de_base_de_datos(self) -> str:
        """`sqlite+aiosqlite:///<ruta>` con la ruta tal cual, en Windows y en POSIX."""
        from sqlalchemy.engine import URL

        return URL.create(
            "sqlite+aiosqlite", database=str(self.base_de_datos)
        ).render_as_string(hide_password=False)


_ID_DE_CORRIDA = re.compile(r"^[0-9a-fA-F-]{8,64}$")


def es_id_de_corrida(texto: str) -> bool:
    """Un UUID (con o sin guiones): lo único que puede ser nombre de carpeta de corrida."""
    return bool(_ID_DE_CORRIDA.fullmatch(texto))
