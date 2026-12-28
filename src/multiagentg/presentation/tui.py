"""`mag tui`: the terminal interface of the agent (P-112).

Layer: presentation. It draws, in a terminal, the same product the canvas
draws in a browser: the conversations of the server, their transcript, the
message box and the confirmation tray. It invents nothing: every line of the
screen is a route of the server `mag server` already raises, read and written
through `infrastructure.agent_server.tui_client`:

- the conversation list and the transcript are the vendored routes
  (`/api/conversations/search`, `/api/conversations/{id}/events/search`);
- the message is a `POST` to the conversation's `events`, the same one the
  canvas sends through its session socket;
- the tray is the single list of pending confirmations (`/api/confirmaciones`,
  P-044), approved and denied with the same routes an API client resolves its
  409 with —there is no second mechanism, so what the terminal approves is
  what the gate spends;
- the confirmation the open conversation is waiting for is answered with the
  vendor's own `respond_to_confirmation`, the route of the accept/reject
  buttons;
- a question of the agent with options (P-123) is ONE more entry of that same
  tray, with its options, and it is answered with the chosen option through
  the tray's own route —the one the canvas answers its buttons with—, never
  with an approval without an option;
- the MCP servers (P-126) are the server's own configuration: the list is
  `GET /api/mcp`, connecting and disconnecting one are `POST /api/mcp` and
  `DELETE /api/mcp/{nombre}` —the single writer of that manifest
  (`infrastructure/mcp/configuracion.py`), the same door the canvas and
  `mag mcp` write through— and authenticating one is the vendored probe
  (`POST /api/mcp/test`) and the vendored OAuth routes, read for their state.

There is ONE list on the screen that is not a route: the terminal plugins
(B-33). They are the terminal's own configuration, declared in
`plugins_terminal.toml` of the state directory and apart from `plugins.toml`,
so they are read from here and never from the server —a server that runs
somewhere else, or one that does not answer, leaves the list exactly as it is
declared. The list paints the order that decides them, the options each one
carries, and what is off too, with the entry that turned it off. The MCP
servers are NOT that exception: they are the server's configuration, so they
are a route like everything else.

What governs is the gate, in the server (P-021): the terminal only reads,
sends and answers. Nothing here executes a command, edits a file or answers
the model. And nothing of this leaves the machine: the client refuses any
destination that is not loopback before opening a socket (`tui_client`).

The keys are the ones a person expects from a chat in a terminal: type and
Enter to send, the arrows and Enter on the list to open a conversation,
`ctrl+r` to refresh, `ctrl+n` for a new conversation, `ctrl+a` to approve and
`ctrl+d` to deny, and `ctrl+q` to leave. The three `ctrl+`
keys of the tray go with `priority=True` because the message box consumes
`ctrl+a` and `ctrl+d` for its own cursor movement: approving a confirmation
cannot be a thing of where the cursor happens to be. The number keys 1 to 8
answer the options of a question in view, and they do NOT go with priority: a
number typed in the message box is part of the message, so a question is
answered when the tray has the focus, not while writing. The keys of the MCP
list (`p` to probe, `o` to authenticate, `x` to disconnect, `a` to connect)
are the same kind: a letter typed in the message box is part of the message,
so they act on the server the MCP list has selected. The screen refreshes
from the server every second on its own, so the agent's answer and a new tray
entry appear without touching anything.

The theme and the keybind map are configuration this terminal READS (`prefs.toml`,
read with the product's own reader, the same one the gate and the interface's
Preferences sections read and write): `appearance.theme` says which palette the
screen is drawn with —`dark`, `light` or `auto`, the terminal's own background—
and `shortcuts` says which key opens the command menu and which one toggles the
theme, so the combo that answers is the one written in the file and not the one
this revision happened to hardcode. Both are read ONCE, when the terminal opens:
a key the terminal is already listening on cannot be re-keyed in the middle of a
turn, and a map read again on every refresh would leave a key half-bound while a
conversation is being answered. The keybind map governs the actions the schema
publishes (`domain/config.py`, B-18); the terminal's own keys —send, open, approve,
deny, option— are the ones a chat in a terminal has always had, and the map
re-keys them only when the schema publishes them, which today it does not.
"""

import asyncio
import contextlib
import os
import threading
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from shlex import split as separar
from typing import Any, ClassVar

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingsMap
from textual.containers import Horizontal, Vertical
from textual.css.query import NoMatches
from textual.widgets import Footer, Header, Input, OptionList, RichLog, Static

from multiagentg.infrastructure.agent_server import tui_client
from multiagentg.infrastructure.mcp import configuracion
from multiagentg.infrastructure.plugins import terminal
from multiagentg.infrastructure.plugins.descubrimiento import legible
from multiagentg.infrastructure.plugins.terminal import PluginTerminal

#: How often the screen is refreshed from the server, in seconds. The agent's
#: answer and a new pending confirmation appear without touching anything.
REFRESCO_S = 1.0

#: What the message box says when it is the message box.
PLACEHOLDER_ENTRADA = (
    "Escribe un mensaje y pulsa Enter (ctrl+a aprobar, ctrl+d denegar, "
    "ctrl+n nueva, ctrl+r refrescar)"
)
#: What it says while it is being typed into for a new MCP server (P-126).
PLACEHOLDER_MCP = (
    "Servidor MCP: nombre destino [estrategia] y Enter para conectarlo; escape cancela"
)

#: The history commands of ordinary message mode (spec 017), and the direction
#: each one asks the backend for. Matching is exact and case-sensitive after
#: trimming: anything else, `/undo anything` included, is still a message.
COMANDOS_DE_HISTORIAL = {"/undo": "deshacer", "/redo": "rehacer"}

#: The status of a conversation stopped on an action the person has to answer.
ESPERA_RESPUESTA = "waiting_for_confirmation"


@dataclass
class _Nueva:
    """A conversation the person asked for: its id once the server answers."""

    contestada: asyncio.Event = field(default_factory=asyncio.Event)
    conversacion: str = ""


@dataclass(frozen=True)
class _Visto:
    """What was on screen when a key that answers was pressed."""

    #: The entry of the tray that was chosen, if one was.
    entrada: Mapping[str, Any] | None = None
    hay_bandeja: bool = False
    bandeja_leida: bool = False
    #: Whether that entry, as it was then, had been written whole.
    entrada_dicha: bool = False
    #: The open conversation when it was waiting, and for which actions.
    conversacion: str = ""
    acciones: tuple[tui_client.AccionPendiente, ...] = ()


def _sin_retener_la_salida[T](
    llamada: Callable[..., T], *argumentos: object
) -> asyncio.Future[T]:
    """`llamada` in a thread that nobody waits for when the terminal is closed.

    The loop's own pool is joined on the way out, so leaving would wait for a
    server that may take minutes to answer.
    """
    bucle = asyncio.get_running_loop()
    futuro: asyncio.Future[T] = bucle.create_future()

    def entregar(dar: Callable[[], None]) -> None:
        if not futuro.done():
            dar()

    def correr() -> None:
        try:
            dar = partial(futuro.set_result, llamada(*argumentos))
        except Exception as e:
            dar = partial(futuro.set_exception, e)
        # A closed loop is a closed terminal: there is nobody left to tell.
        with contextlib.suppress(RuntimeError):
            bucle.call_soon_threadsafe(entregar, dar)

    threading.Thread(target=correr, daemon=True).start()
    return futuro


def _linea_de_conversacion(info: Mapping[str, Any]) -> str:
    """One line for the conversation list: its title, or its id if it has none."""
    titulo = str(info.get("title") or "").strip()
    identificador = str(info.get("id") or "")
    estado = str(info.get("execution_status") or "")
    base = titulo or identificador[:8]
    return f"{base} [{estado}]" if estado else base


def _linea_de_terminal(plugin: PluginTerminal) -> str:
    """One line for the terminal plugin list: its name, its state, its options.

    The state is the one the last entry of the manifest left and the options
    the object form gave it, and both travel with the plugin: whoever mounts
    it receives the entry, not only the name.
    """
    situacion = "activo" if plugin.activo else "apagado"
    partes = [f"{plugin.nombre} [{situacion}]"]
    if plugin.opciones:
        partes.append(legible(plugin.opciones_a_la_vista()))
    if plugin.motivo:
        partes.append(f"({legible(plugin.motivo)})")
    partes.extend(legible(campo) for campo in plugin.etiquetas())
    return " ".join(partes)


def _visible(texto: str) -> str:
    """`texto` with nothing that could move, erase or reorder what is read."""
    return "".join(
        caracter
        if caracter.isprintable() or caracter == "\n"
        else caracter.encode("unicode_escape").decode("ascii")
        for caracter in texto
    )


def _linea_de_accion(accion: tui_client.AccionPendiente) -> str:
    """An action as it is read before it is allowed: the tool and every one of
    its arguments, whole and as they are.

    Nothing is covered or cut: a span taken for a secret, or the middle of a
    long argument, may be what would run.
    """
    # Indented, so that no line of the action passes for one of the screen.
    lineas = [f"  {_visible(accion.herramienta)}".replace("\n", "\n      ")]
    for nombre, valor in accion.argumentos:
        linea = f"    {_visible(nombre)}: {_visible(valor)}"
        lineas.append(linea.replace("\n", "\n      "))
    return "\n".join(lineas)


#: How much of the text of an entry its row carries. The rest is not lost: the
#: chosen entry is written whole to the transcript before a key answers it.
TOPE_FILA = 70
SIGUE = " … (entera en la transcripción al elegirla)"


def _resumen(texto: str) -> str:
    """`texto` as a row of the tray holds it, saying when there is more."""
    visible = _visible(texto).replace("\n", " ")
    if len(visible) <= TOPE_FILA and "\n" not in texto:
        return visible
    return visible[:TOPE_FILA] + SIGUE


def _texto_de_entrada(pendiente: Mapping[str, Any]) -> tuple[str, str, str]:
    """What the transcript says of a tray entry: its id, a heading, and the
    operation and options whole. The countdown is left out: it changes by
    itself and what a key allows does not."""
    partes = [str(pendiente.get(campo) or "") for campo in ("origen", "riesgo")]
    origen = ", ".join(parte for parte in partes if parte)
    cabecera = f"(la bandeja pide respuesta{f' · {origen}' if origen else ''}:)"
    lineas = [("  ", str(pendiente.get("operacion") or "(sin operación)"))]
    lineas += [
        (f"  [{numero}] ", opcion)
        for numero, opcion in enumerate(_opciones_de(pendiente), 1)
    ]
    cuerpo = "\n".join(
        margen + _visible(texto).replace("\n", "\n      ") for margen, texto in lineas
    )
    return str(pendiente.get("id") or ""), _visible(cabecera), cuerpo


def _linea_de_bandeja(pendiente: Mapping[str, Any]) -> str:
    """One line for the tray: what is being confirmed, and from where.

    A question of the agent (P-123) is not a yes/no: it carries its options,
    so the line ends with one number per option —the key that answers it—
    instead of the origin a gate confirmation carries. A long one is cut and
    says so.
    """
    operacion = str(pendiente.get("operacion") or "")
    origen = str(pendiente.get("origen") or "")
    riesgo = str(pendiente.get("riesgo") or "")
    queda = pendiente.get("caduca_en_s")
    partes = [parte for parte in (origen, riesgo) if parte]
    if queda is not None:
        partes.append(f"{queda}s")
    opciones = [str(opcion) for opcion in pendiente.get("opciones") or []]
    if opciones:
        teclas = "  ".join(f"[{i + 1}] {opcion}" for i, opcion in enumerate(opciones))
        return _resumen(f"? {operacion or '(sin pregunta)'} — {teclas}")
    origen_y_plazo = _visible(", ".join(partes))
    return f"{_resumen(operacion or '(sin operación)')} ({origen_y_plazo})"


def _opciones_de(pendiente: Mapping[str, Any] | None) -> list[str]:
    """The options of a question, empty for anything that is not one."""
    if pendiente is None:
        return []
    return [str(opcion) for opcion in pendiente.get("opciones") or []]


#: The theme the screen is drawn with for each value `appearance.theme` declares
#: (`domain/config.py`, B-18). `auto` is the terminal's own palette: the same
#: decision the interface makes with the system's light/dark preference, and a
#: terminal says its background the long-standing way —`COLORFGBG`, written
#: "foreground;background", the last value the background—. A terminal that
#: says nothing keeps the product's own default, which is the dark one.
TEMA_OSCURO = "textual-dark"
TEMA_CLARO = "textual-light"

#: How a light background is written in `COLORFGBG`: the ANSI indices 7 (white)
#: and 15 (bright white), with the names a terminal may use instead. Every
#: other value is a dark background, which is the side a terminal is on by
#: default.
FONDOS_CLAROS = frozenset({"7", "15", "white", "brightwhite"})

#: The actions the keybind map publishes (`shortcuts`, B-18) and what the
#: terminal runs for each one. The map is a contract and not "whatever keys the
#: file has", so a name this revision does not know is IGNORED instead of being
#: bound to nothing: an unknown action must not look like a key that works.
ACCIONES_DEL_MAPA = {
    "command_menu": ("command_palette", "Menú de comandos"),
    "toggle_theme": ("toggle_theme", "Tema"),
}


@dataclass(frozen=True)
class ConfigTui:
    """What the terminal reads of the product's configuration for itself.

    The theme it draws with and the keybind map it answers to, read with the
    product's own reader so `appearance.theme` and `shortcuts.*` keep ONE
    meaning in the whole product.
    """

    tema: str
    atajos: Mapping[str, str]


def _fondo_claro(declarado: str) -> bool:
    """Is the background this terminal declares a light one?

    The last value of `COLORFGBG` is the background, and an index or a name from
    the light side of the palette (`FONDOS_CLAROS`) means light. Anything else
    —including a value that is neither a number nor a known name— is dark,
    because saying "light" needs evidence.
    """
    valores = [v.strip().lower() for v in declarado.split(";") if v.strip()]
    return bool(valores) and valores[-1] in FONDOS_CLAROS


def tema_de_textual(declarado: str, entorno: Mapping[str, str]) -> str:
    """The theme the screen is drawn with, for what the configuration says."""
    if declarado == "light":
        return TEMA_CLARO
    if declarado == "auto":
        return TEMA_CLARO if _fondo_claro(entorno.get("COLORFGBG", "")) else TEMA_OSCURO
    return TEMA_OSCURO


def config_de_tui(
    directorio: str, entorno: Mapping[str, str] | None = None
) -> ConfigTui:
    """The theme and the map, read from `prefs.toml` with the product's reader.

    The state folder's file with a project's own layer over it (the reader the
    gate and the interface already use, `mag_api.leer_prefs`), so a theme
    declared for a project governs that project's terminal too —and a file that
    cannot be read leaves the defaults in force with a line on the screen
    instead of closing the terminal, which is the same side the plugins list
    takes: the terminal's own configuration has to survive what a file says.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    entorno = os.environ if entorno is None else entorno
    try:
        prefs = mag_api.leer_prefs(str(directorio) or None)
        return ConfigTui(
            tema=str(prefs["appearance"]["theme"]),
            atajos={
                str(clave): str(valor) for clave, valor in prefs["shortcuts"].items()
            },
        )
    except mag_api.MagApiError, OSError:
        reserva = mag_api.prefs_de_reserva()
        return ConfigTui(
            tema=str(reserva["appearance"]["theme"]),
            atajos=dict(reserva["shortcuts"]),
        )


def _ligaduras_del_mapa(
    atajos: Mapping[str, str], propias: Sequence[Binding]
) -> list[Binding]:
    """The map's combos, as bindings over the ones the terminal already has.

    Two decisions, both from what a keybind map means:

    - a combo the terminal already binds is left alone. The map may re-key an
      action, and it cannot unset one a conversation needs in the middle of a
      turn;
    - the framework adds a key of its own for the command palette
      (`COMMAND_PALETTE_BINDING`), and the terminal REPLACES it with the
      configured one, so there is ONE key for the menu and it is the
      configuration's —the default `ctrl+p` stops answering for it.
    """
    en_uso = {ligadura.key for ligadura in propias}
    del_mapa = []
    for accion, tecla in atajos.items():
        publicada = ACCIONES_DEL_MAPA.get(accion)
        if publicada is None or not tecla or tecla in en_uso:
            continue
        correr, descripcion = publicada
        # The menu goes with priority, the way the framework's own palette key
        # does: the message box consumes combos for its cursor, and opening the
        # menu cannot be a thing of where the cursor happens to be.
        del_mapa.append(
            Binding(
                tecla,
                correr,
                descripcion,
                priority=correr == "command_palette",
            )
        )
    return [*propias, *del_mapa]


def _linea_de_mcp(servidor: Mapping[str, Any]) -> str:
    """One line for the MCP list: name, transport, destination and strategy.

    The line is built field by field out of what the route publishes and out
    of nothing else: a manifest that carried something more —a header, a
    credential, a path of the workspace— could not paint it even by accident,
    because the fields are the only thing read. What is off is on the list
    too, the way the plugins' list paints what is off (B-33): an MCP server
    nobody can see is one nobody can check.
    """
    nombre = str(servidor.get("nombre") or "").strip() or "(sin nombre)"
    transporte = str(servidor.get("transporte") or "").strip() or "?"
    destino = str(servidor.get("destino") or "").strip() or "(sin destino)"
    estrategia = str(servidor.get("autorizacion") or "").strip() or "none"
    situacion = "activo" if servidor.get("activo") else "apagado"
    return f"{nombre} [{transporte}] {destino} · {estrategia} · {situacion}"


def _dividir_destino(destino: str, *, windows: bool) -> list[str]:
    """Split a LEGACY destination without applying POSIX rules to Windows.

    Current API views carry `comando` and `args`, so no parsing happens for
    them. This fallback keeps old destination-only views usable: POSIX uses
    the existing shell lexer; Windows keeps backslashes and removes matching
    outer double quotes. Unclosed quotes are a reported input error, never a
    worker-ending exception with an implementation-specific message.
    """
    try:
        if not windows:
            return separar(destino)
        abierta = False
        barras = 0
        for caracter in destino:
            if caracter == "\\":
                barras += 1
                continue
            if caracter == '"' and barras % 2 == 0:
                abierta = not abierta
            barras = 0
        if abierta:
            raise ValueError("comillas sin cerrar")
        return [
            palabra[1:-1]
            if len(palabra) >= 2 and palabra.startswith('"') and palabra.endswith('"')
            else palabra
            for palabra in separar(destino, posix=False)
        ]
    except ValueError:
        raise ValueError("el comando stdio tiene comillas sin cerrar") from None


def _cuerpo_de_prueba(servidor: Mapping[str, Any]) -> dict[str, Any]:
    """The vendored probe's body for a configured server: what it is, no secret.

    The probe's own shape (`name` and `server`). A destination that is a URL
    is a remote server and it keeps the transport the manifest declares. A
    stdio view carries the manifest's structured `comando` and `args`, which
    travel byte for byte instead of being reconstructed from its display
    string. Only a legacy destination-only view uses the platform fallback.
    No credential travels with it: this surface never has one, so a server
    that needs one answers with its reason, and that is what is painted.
    """
    nombre = str(servidor.get("nombre") or "").strip()
    destino = str(servidor.get("destino") or "").strip()
    transporte = str(servidor.get("transporte") or "").strip()
    especificacion: dict[str, Any]
    if destino.startswith(("http://", "https://")):
        tipo = transporte if transporte in configuracion.TRANSPORTES_REMOTOS else "http"
        especificacion = {"type": tipo, "url": destino}
    else:
        comando = str(servidor.get("comando") or "")
        crudos = servidor.get("args")
        if comando and isinstance(crudos, list | tuple):
            args = [str(argumento) for argumento in crudos]
        else:
            palabras = _dividir_destino(destino, windows=os.name == "nt")
            comando = palabras[0] if palabras else destino
            args = palabras[1:]
        especificacion = {
            "type": configuracion.TRANSPORTE_STDIO,
            "command": comando,
            "args": args,
        }
    return {"name": nombre or "mcp", "server": especificacion}


def _razon_de_prueba(respuesta: Mapping[str, Any]) -> str:
    """Why a probe failed, as the vendored route classifies and words it."""
    motivo = str(respuesta.get("error") or "").strip()
    clase = str(respuesta.get("error_kind") or "").strip()
    if motivo and clase:
        return f"{clase}: {motivo}"
    return motivo or clase or "sin razón"


def _linea_de_oauth(nombre: str, estado: Mapping[str, Any]) -> str:
    """The state the vendored OAuth route reports, as that state and no more.

    The word is the vendor's (`pending`, `authorizing`, `succeeded`,
    `failed`): this surface reads it and paints it, and never invents a second
    authentication flow to hurry it. What is NOT painted is the state the
    probe accumulates to persist (`oauth_state`), because that is where the
    tokens live.
    """
    trabajo = str(estado.get("job_id") or "")
    situacion = str(estado.get("status") or "").strip() or "sin estado"
    texto = f"OAuth de {nombre}: {situacion}"
    if trabajo:
        texto += f" (tarea {trabajo[:8]})"
    if estado.get("ok"):
        return texto
    return f"{texto} · {_razon_de_prueba(estado)}"


def _peticion_mcp(linea: str) -> dict[str, Any]:
    """What the typed line asks to configure: name, destination and strategy.

    There are two destinations, the two the manifest has: one that is a
    `http(s)://` URL is a remote server, and any other one is a stdio command
    whose words after the first are its arguments. The strategy is the last
    word when it is one of the strategies the manifest admits and the
    destination is a URL; it is never guessed. A secret is never typed here:
    the line cannot carry one, and the answer says where it is configured.
    """
    palabras = linea.split()
    if len(palabras) < 2:
        raise ValueError(
            "un servidor MCP se escribe «nombre destino [estrategia]»: el "
            "nombre, la URL o el comando, y la estrategia si la tiene"
        )
    nombre, destino, *resto = palabras
    cuerpo: dict[str, Any] = {"nombre": nombre}
    if destino.startswith(("http://", "https://")):
        if resto and resto[-1] in configuracion.AUTORIZACIONES:
            cuerpo["autorizacion"] = resto[-1]
            resto = resto[:-1]
        cuerpo["url"] = destino
    else:
        cuerpo["transporte"] = configuracion.TRANSPORTE_STDIO
        cuerpo["comando"] = destino
        cuerpo["args"] = list(resto)
    return cuerpo


class TuiApp(App):
    """The terminal interface: the canvas's product, drawn in a terminal."""

    TITLE = "MultiAgentG"

    CSS = """
    #lateral { width: 46; border-right: solid $primary; }
    #conversaciones { height: 1fr; }
    #bandeja { height: 12; }
    #mcps { height: 9; }
    #plugins { height: 1fr; }
    #centro { width: 1fr; }
    #transcripcion { height: 1fr; padding: 0 1; }
    #estado { height: 1; padding: 0 1; color: $text-muted; }
    #entrada { border: round $secondary; }
    .etiqueta { padding: 0 1; color: $text-muted; text-style: bold; }
    """

    BINDINGS: ClassVar[list[Binding]] = [
        Binding("ctrl+q", "salir", "Salir", priority=True),
        Binding("ctrl+r", "refrescar", "Refrescar"),
        Binding("ctrl+n", "nueva", "Nueva conversación"),
        Binding("ctrl+a", "aprobar", "Aprobar", priority=True),
        Binding("ctrl+s", "siempre", "Permitir siempre", priority=True),
        Binding("ctrl+d", "denegar", "Denegar", priority=True),
        # The options of a question of the agent (P-123): one key per option
        # of the tray entry in view. They go WITHOUT priority on purpose: a
        # number typed in the message box belongs to the message, and it only
        # answers a question when the tray has the focus.
        Binding("1", "opcion('1')", "Opción 1"),
        Binding("2", "opcion('2')", "Opción 2"),
        Binding("3", "opcion('3')", "Opción 3"),
        Binding("4", "opcion('4')", "Opción 4"),
        Binding("5", "opcion('5')", "Opción 5"),
        Binding("6", "opcion('6')", "Opción 6"),
        Binding("7", "opcion('7')", "Opción 7"),
        Binding("8", "opcion('8')", "Opción 8"),
        # The MCP servers (P-126), on the one the list has selected. They go
        # WITHOUT priority for the same reason the numbers do: `a`, `p`, `o`
        # and `x` typed in the message box are part of the message, so the
        # server is acted on from its own list and never while writing.
        Binding("p", "probar_mcp", "Probar MCP"),
        Binding("o", "oauth_mcp", "Autenticar MCP"),
        Binding("x", "quitar_mcp", "Desconectar MCP"),
        Binding("a", "conectar_mcp", "Conectar MCP"),
        # Leaving the typed line of a new server (P-126) without sending it.
        Binding("escape", "cancelar_mcp", "Cancelar", show=False),
    ]

    def __init__(
        self,
        cliente: tui_client.ClienteTui,
        *,
        directorio: str = ".",
    ) -> None:
        super().__init__()
        self.cliente = cliente
        self.directorio = str(directorio)
        # The theme and the keybind map, read once when the terminal opens: the
        # screen is drawn with the palette the configuration declares and the
        # map's combos replace the framework's own key for the command menu.
        self.config = config_de_tui(self.directorio)
        self._bindings = BindingsMap(
            _ligaduras_del_mapa(self.config.atajos, list(self.BINDINGS))
        )
        self.theme = tema_de_textual(self.config.tema, os.environ)
        # The conversation in view, what the tray shows and its status.
        self.abierta = ""
        self.conversaciones: Sequence[Mapping[str, Any]] = ()
        self.pendientes: Sequence[Mapping[str, Any]] = ()
        # The MCP servers the server has configured (P-126), as the route
        # answers them, and the OAuth job the vendored route is following.
        self.mcps: Sequence[Mapping[str, Any]] = ()
        self._tarea_oauth = ""
        self._oauth_servidor = ""
        # Which typed line the message box is taking: "" for a message,
        # "agregar" for the one that connects an MCP server.
        self._linea_pedida = ""
        self._estado_de_abierta = ""
        # How many messages are already on screen: the refresh appends what is
        # new instead of redrawing the whole transcript on every second.
        self._mensajes_en_pantalla = 0
        # What is asked of the server leaves the loop, so the screen keeps
        # drawing and reading keys. The messages and history of a conversation
        # keep their order by taking turns; `_creacion` is the conversation on
        # its way while the person has not chosen another one.
        self._turnos: dict[str, asyncio.Lock] = {}
        self._creacion: _Nueva | None = None
        # One paint at a time: another asked for meanwhile is made after it.
        self._pintando = False
        self._repintar = False
        # The confirmation gate (P-021). What waits in the open conversation as
        # read for the screen; the answers on their way, by tray id or by
        # conversation; and the conversations that take no other answer until
        # read again, with how many answers each has had and what was answered.
        self._acciones: tuple[tui_client.AccionPendiente, ...] = ()
        self._en_vuelo: set[str] = set()
        self._releer: set[str] = set()
        self._generacion: dict[str, int] = {}
        self._contestado: dict[str, tuple[tui_client.AccionPendiente, ...]] = {}
        #: Whether the last read of the tray succeeded: until one does, no key
        #: answers anything.
        self._bandeja_leida = False
        #: The tray entry last written to the transcript, as it was then.
        self._entrada_dicha: tuple[str, str, str] | None = None
        self._escritos: list[Callable[[], Coroutine[Any, Any, None]]] = []
        self._pedidos: set[asyncio.Future[list[None]]] = set()
        #: The messages the server has not confirmed yet: `run` says them when
        #: the terminal is closed with some left.
        self.sin_confirmar: list[str] = []

    # --- The screen -------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="cuerpo"):
            with Vertical(id="lateral"):
                yield Static("Conversaciones", classes="etiqueta")
                yield OptionList(id="conversaciones")
                yield Static("Bandeja de confirmaciones", classes="etiqueta")
                yield OptionList(id="bandeja", markup=False)
                # The MCP servers are the server's own configuration (P-126):
                # this list is a route of the server, like every other line.
                yield Static("Servidores MCP", classes="etiqueta")
                yield OptionList(id="mcps")
                # The terminal plugins are the terminal's own (B-33): this list
                # is not a route of the server and is painted even when the
                # server does not answer.
                yield Static("Plugins de terminal", classes="etiqueta")
                yield OptionList(id="plugins")
            with Vertical(id="centro"):
                yield RichLog(id="transcripcion", markup=False, wrap=True)
                yield Static("", id="estado")
                yield Input(id="entrada", placeholder=PLACEHOLDER_ENTRADA)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#entrada", Input).focus()
        self.set_interval(REFRESCO_S, self.action_refrescar)
        # Every worker names its group: `exclusive` cancels the whole group, and
        # in the shared default one the refresh of the timer —always due on a
        # loaded machine— cancelled a key the person had just pressed.
        self.action_refrescar()

    # --- Reading the server ------------------------------------------------------

    async def _refrescar(self) -> None:
        """Read the server and leave the screen as it is now.

        A failure of one call (the server stopped, a route answered 404) is a
        line in the transcript, never a dead screen. The refresh timer can
        fire once more while the screen is being unmounted: that paint is
        wrapped below, because painting over a screen that is going away is
        nothing and dying there would be a worker error with nobody left to
        read it.
        """
        if self._pintando:
            # The one under way is not cancelled to start over: with a server
            # slower than the timer the screen would never be painted.
            self._repintar = True
            return
        self._pintando = True
        try:
            await self._pintar()
        except NoMatches:
            return
        finally:
            self._pintando = False
        if self._repintar:
            self._repintar = False
            self.action_refrescar()

    async def _pintar(self) -> None:
        """The paint itself: read the server and leave the screen as it is.

        Every list of the screen is queried here, so a paint that runs with
        the widgets gone raises `NoMatches`; `_refrescar` is the one that
        knows what that means.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        # The terminal plugins first, and before the server is asked at all:
        # the list is the terminal's own, so a server that does not answer
        # must not leave it unpainted.
        self._ver_plugins()
        # What is in view as the reading starts. Each answer takes a while, and
        # one about another conversation is not applied to the one the person,
        # or a creation, put there meanwhile.
        antes = self.abierta
        try:
            info = await _sin_retener_la_salida(self.cliente.informacion)
            version = str(info.get("version") or "")
            self.sub_title = self.cliente.base + (f" · {version}" if version else "")
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(el servidor no contesta: {e.detalle})")
            return
        await self._ver_conversaciones(transcripcion, antes)
        await self._ver_transcripcion(transcripcion)
        await self._ver_estado()
        await self._ver_bandeja()
        await self._ver_mcps()

    async def _ver_conversaciones(self, transcripcion: RichLog, antes: str) -> None:
        """The list of conversations, and which one is open: `antes`, the one in
        view as the reading started, unless the whole list says it is gone.

        A list that could not be read says nothing: the last one stays and the
        person stays where they were, so that what is typed goes there.
        """
        try:
            conversaciones = await _sin_retener_la_salida(
                self.cliente.conversaciones, antes
            )
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(no se pudo leer la lista: {e.detalle})")
            return
        self.conversaciones = conversaciones
        lista = self.query_one("#conversaciones", OptionList)
        seleccion = lista.highlighted
        lista.clear_options()
        for info_conv in conversaciones:
            lista.add_option(_linea_de_conversacion(info_conv))
        if conversaciones:
            lista.highlighted = min(seleccion or 0, len(conversaciones) - 1)

        if self.abierta == antes and (
            not antes or not any(str(c.get("id")) == antes for c in conversaciones)
        ):
            elegida = await self._elegir_abierta(conversaciones)
            if self.abierta == antes:
                self._abrir(elegida)

    def _abrir(self, conversacion: str) -> None:
        """Put `conversacion` in view: nothing read of the one before is its."""
        self.abierta = conversacion
        self._mensajes_en_pantalla = 0
        self._estado_de_abierta = ""
        self._acciones = ()

    async def _ver_mcps(self) -> None:
        """The MCP servers the server has configured, as the surfaces show them.

        Read through `GET /api/mcp` and never from a file of ours: the manifest
        is the vendor's own settings store, and the ONE writer of it is
        `infrastructure/mcp/configuracion.py`. A route that does not answer
        leaves the last good list on screen with its reason —the same
        discipline the tray follows— because an empty screen would be a lie
        about what is configured.
        """
        try:
            servidores = await _sin_retener_la_salida(self.cliente.servidores_mcp)
        except tui_client.ErrorTui as e:
            self.query_one("#transcripcion", RichLog).write(
                f"(no se pudo leer la lista de servidores MCP: {e.detalle})"
            )
            return
        lista = self.query_one("#mcps", OptionList)
        seleccion = lista.highlighted
        lista.clear_options()
        for servidor in servidores:
            lista.add_option(_linea_de_mcp(servidor))
        self.mcps = servidores
        if servidores:
            lista.highlighted = min(seleccion or 0, len(servidores) - 1)

    def _servidor_elegido(self) -> Mapping[str, Any] | None:
        """The MCP server the list has selected, or none with nothing to act on."""
        lista = self.query_one("#mcps", OptionList)
        indice = lista.highlighted
        if indice is None or not 0 <= indice < len(self.mcps):
            return None
        return self.mcps[indice]

    def _ver_plugins(self) -> None:
        """The terminal plugins, in the order that decides them (B-33).

        Read from the state directory of this machine and never from the
        server: the terminal's own configuration has to survive a server that
        runs somewhere else, or one that does not answer. What is off is on
        the list too, with the entry that turned it off, because an ordered
        enable/disable nobody can see is an ordered enable/disable nobody can
        check.
        """
        lista = self.query_one("#plugins", OptionList)
        lista.clear_options()
        resultado = terminal.resolver()
        # `Text`: a line carries brackets, which markup would take for tags.
        for plugin in resultado.plugins:
            lista.add_option(Text(_linea_de_terminal(plugin)))
        for entrada, motivo in resultado.rechazados:
            lista.add_option(Text(f"rechazado: {legible(entrada)} — {legible(motivo)}"))

    def on_option_list_option_selected(self, evento: OptionList.OptionSelected) -> None:
        """Open the conversation the person chose from the list.

        The list is the server's own order; choosing a row opens that
        conversation of the server. Without this the list would be a
        read-only screen and nobody could move to another conversation.
        """
        if evento.option_list.id != "conversaciones":
            return
        indice = evento.option_index
        if not 0 <= indice < len(self.conversaciones):
            return
        elegida = str(self.conversaciones[indice].get("id") or "")
        if not elegida:
            return
        # The person chose: a conversation still on its way no longer takes the
        # screen, nor what is written from here on.
        self._creacion = None
        if elegida == self.abierta:
            return
        self._abrir(elegida)
        self.action_refrescar()

    async def _elegir_abierta(self, conversaciones: Sequence[Mapping[str, Any]]) -> str:
        """Which conversation opens: the live one, or the most recent one.

        `/api/sesion` (P-118) says where the server left the user, which is
        what the canvas resumes too. Without a live one, the first of the
        list —the most recent, the server's own order.
        """
        viva = ""
        try:
            sesion = await _sin_retener_la_salida(self.cliente.sesion_viva)
            conversacion = sesion.get("conversation")
            if isinstance(conversacion, Mapping):
                viva = str(conversacion.get("id") or "")
        except tui_client.ErrorTui:
            viva = ""
        for info in conversaciones:
            if str(info.get("id")) == viva:
                return viva
        return str(conversaciones[0].get("id") or "") if conversaciones else ""

    async def _ver_transcripcion(self, transcripcion: RichLog) -> None:
        """The transcript of the open conversation, appending what is new."""
        conversacion = self.abierta
        if not conversacion:
            return
        try:
            mensajes = await _sin_retener_la_salida(
                self.cliente.transcripcion, conversacion
            )
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(no se pudo leer la conversación: {e.detalle})")
            return
        if conversacion != self.abierta:
            return
        if len(mensajes) < self._mensajes_en_pantalla:
            # The conversation changed under our feet (navigated or compacted):
            # redraw it whole instead of leaving half of another one there.
            transcripcion.clear()
            self._mensajes_en_pantalla = 0
            # What was said to be waiting went with it.
            self._acciones = ()
            self._entrada_dicha = None
        for mensaje in mensajes[self._mensajes_en_pantalla :]:
            quien = "tú" if mensaje["role"] == "user" else "agente"
            transcripcion.write(f"{quien}: {mensaje['text']}")
        self._mensajes_en_pantalla = len(mensajes)

    async def _ver_estado(self) -> None:
        """The status of the open conversation, with what it is waiting for."""
        estado = self.query_one("#estado", Static)
        conversacion = self.abierta
        if not conversacion:
            estado.update(
                "creando la conversación…"
                if self._creacion
                else "sin conversación abierta · ctrl+n crea una"
            )
            self._estado_de_abierta = ""
            return
        generacion = self._generacion.get(conversacion, 0)
        acciones: tuple[tui_client.AccionPendiente, ...] = ()
        permisos: list[dict[str, str]] = []
        try:
            info = await _sin_retener_la_salida(self.cliente.conversacion, conversacion)
            leido = str(info.get("execution_status") or "")
            if leido == ESPERA_RESPUESTA:
                acciones = await _sin_retener_la_salida(
                    self.cliente.acciones_pendientes, conversacion
                )
                with contextlib.suppress(tui_client.ErrorTui):
                    permisos = await _sin_retener_la_salida(
                        self.cliente.permisos_ofrecidos, conversacion
                    )
        except tui_client.ErrorTui as e:
            if conversacion == self.abierta:
                # Without knowing what waits, no key answers it.
                self._estado_de_abierta = ""
                estado.update(f"conversación {conversacion[:8]}: {e.detalle}")
            return
        if (
            conversacion != self.abierta
            or conversacion in self._en_vuelo
            or generacion != self._generacion.get(conversacion, 0)
        ):
            # Another one is in view, or this was read before an answer of the
            # person had been applied.
            return
        if acciones and acciones == self._contestado.get(conversacion):
            # The agent is not running yet: what waits is what was answered.
            self._estado_de_abierta = ""
            estado.update(f"conversación {conversacion[:8]} · respuesta enviada")
            return
        self._releer.discard(conversacion)
        self._contestado.pop(conversacion, None)
        if leido == ESPERA_RESPUESTA and not acciones:
            # Nothing to show, so nothing a key may answer.
            self._estado_de_abierta = ""
            estado.update(
                f"conversación {conversacion[:8]} · {leido}: sin acciones que mostrar"
            )
            return
        if leido == ESPERA_RESPUESTA and acciones != self._acciones:
            self._anunciar(conversacion, acciones)
        self._estado_de_abierta = leido
        self._acciones = acciones
        texto = f"conversación {conversacion[:8]} · {leido}"
        if leido == ESPERA_RESPUESTA:
            siempre = "ctrl+s permitir siempre, " if permisos else ""
            texto += (
                f" · esperando tu respuesta: ctrl+a aceptar, {siempre}ctrl+d rechazar"
            )
        estado.update(texto)

    def _anunciar(
        self, conversacion: str, acciones: Sequence[tui_client.AccionPendiente]
    ) -> None:
        """Say what a key would allow before any key may allow it."""
        self._escribir_a_la_vista(
            f"(la conversación {conversacion[:8]} espera tu respuesta para:)",
            *map(_linea_de_accion, acciones),
        )

    def _escribir_a_la_vista(self, *textos: str) -> None:
        """Write what has to be read before a key allows it."""
        transcripcion = self.query_one("#transcripcion", RichLog)
        # Wrapped to what is in view, not to the log's minimum width: a line
        # that runs off the side is one not read.
        ancho = transcripcion.scrollable_content_region.width or None
        for texto in textos:
            transcripcion.write(texto, width=ancho)

    def _entrada_elegida(self) -> Mapping[str, Any] | None:
        """The entry of the tray that is highlighted, if one is."""
        indice = self.query_one("#bandeja", OptionList).highlighted
        if indice is None or not 0 <= indice < len(self.pendientes):
            return None
        return self.pendientes[indice]

    def _anunciar_entrada(self) -> None:
        """Write the chosen entry whole, unless that is what was last written."""
        entrada = self._entrada_elegida()
        if entrada is None:
            return
        texto = _texto_de_entrada(entrada)
        if texto != self._entrada_dicha:
            self._escribir_a_la_vista(*texto[1:])
            self._entrada_dicha = texto

    def on_option_list_option_highlighted(
        self, evento: OptionList.OptionHighlighted
    ) -> None:
        if evento.option_list.id == "bandeja":
            self._anunciar_entrada()

    def _sin_escribir(self, visto: _Visto) -> bool:
        """Whether the key was pressed on an entry not yet written whole; it is
        written now, and nothing is answered."""
        if visto.entrada_dicha:
            return False
        self.query_one("#transcripcion", RichLog).write(
            "(esa entrada aún no estaba entera en la transcripción: "
            "léela y vuelve a pulsar)"
        )
        self._anunciar_entrada()
        return True

    async def _ver_bandeja(self) -> None:
        """The single tray, with each pending one and its seconds left."""
        try:
            pendientes = await _sin_retener_la_salida(self.cliente.bandeja)
        except tui_client.ErrorTui as e:
            # What waits there is not known: the last read stays on screen, and
            # no key answers anything until one succeeds.
            self._bandeja_leida = False
            self.query_one("#transcripcion", RichLog).write(
                f"(no se pudo leer la bandeja: {e.detalle})"
            )
            return
        self._bandeja_leida = True
        # Cleared only once there is something to put: a key pressed while it
        # was read acts on what is still on screen.
        bandeja = self.query_one("#bandeja", OptionList)
        indice = bandeja.highlighted
        elegida = (
            str(self.pendientes[indice].get("id"))
            if indice is not None and 0 <= indice < len(self.pendientes)
            else None
        )
        habia = bool(self.pendientes)
        filas = [_linea_de_bandeja(pendiente) for pendiente in pendientes]
        if bandeja.option_count == len(filas) and [
            str(pendiente.get("id")) for pendiente in pendientes
        ] == [str(pendiente.get("id")) for pendiente in self.pendientes]:
            # The same entries: rebuilding the list would lose where it was
            # scrolled to. Only the rows that read differently are replaced.
            for posicion, fila in enumerate(filas):
                if bandeja.get_option_at_index(posicion).prompt != fila:
                    bandeja.replace_option_prompt_at_index(posicion, fila)
            self.pendientes = pendientes
            self._anunciar_entrada()
            return
        bandeja.clear_options()
        bandeja.add_options(filas)
        self.pendientes = pendientes
        # The selection stays on its entry, wherever it moved. When that one is
        # gone nothing is chosen in its place: the next key would answer what
        # the person has not looked at.
        if elegida is not None:
            bandeja.highlighted = next(
                (
                    posicion
                    for posicion, pendiente in enumerate(pendientes)
                    if str(pendiente.get("id")) == elegida
                ),
                None,
            )
        elif pendientes and not habia:
            bandeja.highlighted = 0
        self._anunciar_entrada()

    # --- What the person does ------------------------------------------------------

    # The MCP servers (P-126). What each key does is the route that already
    # exists: nothing here opens a connection of its own, writes a manifest of
    # its own or walks the OAuth exchange by itself.

    def action_probar_mcp(self) -> None:
        self.run_worker(self._probar_mcp, name="mcp", group="mcp", exclusive=True)

    def action_oauth_mcp(self) -> None:
        self.run_worker(self._oauth_mcp, name="mcp", group="mcp", exclusive=True)

    def action_quitar_mcp(self) -> None:
        self.run_worker(self._quitar_mcp, name="mcp", group="mcp", exclusive=True)

    def action_conectar_mcp(self) -> None:
        self._pedir_linea_mcp()

    def action_cancelar_mcp(self) -> None:
        self._cerrar_linea_mcp()

    def _pedir_linea_mcp(self) -> None:
        """The message box becomes the line that connects a new server.

        The typed line is not a new surface of configuration: it becomes the
        body of `POST /api/mcp`, the same one the canvas posts. A secret is
        never typed here —the manifest keeps the strategy and the store keeps
        the value—, and `escape` leaves without writing anything.
        """
        self._linea_pedida = "agregar"
        entrada = self.query_one("#entrada", Input)
        entrada.placeholder = PLACEHOLDER_MCP
        entrada.focus()
        self.query_one("#transcripcion", RichLog).write(
            "(servidor MCP: escribe «nombre destino [estrategia]» y Enter; "
            "escape cancela. La credencial no se escribe aquí: se configura "
            "con el CLI o con el API, que la guardan cifrada)"
        )

    def _cerrar_linea_mcp(self) -> None:
        """Back to being the message box, with nothing written."""
        self._linea_pedida = ""
        self.query_one("#entrada", Input).placeholder = PLACEHOLDER_ENTRADA

    async def _agregar_mcp(self, linea: str) -> None:
        """Connect one: the typed line, through `POST /api/mcp` and nowhere else."""
        transcripcion = self.query_one("#transcripcion", RichLog)
        try:
            cuerpo = _peticion_mcp(linea)
        except ValueError as e:
            transcripcion.write(f"(el servidor no se pudo conectar: {e})")
            return
        try:
            servidor = self.cliente.agregar_mcp(cuerpo)
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(el servidor no se pudo conectar: {e.detalle})")
            return
        nombre = str(servidor.get("nombre") or cuerpo["nombre"])
        if servidor:
            transcripcion.write(f"(servidor MCP conectado: {_linea_de_mcp(servidor)})")
        else:
            transcripcion.write(f"(servidor MCP conectado: {nombre})")
        await self._refrescar()

    async def _quitar_mcp(self) -> None:
        """Disconnect one: `DELETE /api/mcp/{nombre}`, the writer's own delete."""
        transcripcion = self.query_one("#transcripcion", RichLog)
        servidor = self._servidor_elegido()
        if servidor is None:
            transcripcion.write(
                "(ningún servidor MCP elegido: marca uno en la lista de servidores)"
            )
            return
        nombre = str(servidor.get("nombre") or "")
        try:
            self.cliente.quitar_mcp(nombre)
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(el servidor no se pudo desconectar: {e.detalle})")
            return
        transcripcion.write(f"(servidor MCP desconectado: {nombre})")
        await self._refrescar()

    async def _probar_mcp(self) -> None:
        """Authenticate one by probing it: the VENDORED `/api/mcp/test`.

        The probe answers with its tools or with its reason, and that is what
        is painted —the terminal does not judge what the route said. A probe
        that fails leaves the list exactly as it is: a server that does not
        answer is a reason on screen, not an empty list.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        servidor = self._servidor_elegido()
        if servidor is None:
            transcripcion.write(
                "(ningún servidor MCP elegido: marca uno en la lista de servidores)"
            )
            return
        nombre = str(servidor.get("nombre") or "")
        try:
            respuesta = self.cliente.probar_mcp(_cuerpo_de_prueba(servidor))
        except tui_client.ErrorTui as e:
            transcripcion.write(
                f"(la prueba de {nombre} no se pudo hacer: {e.detalle})"
            )
            return
        except ValueError as e:
            transcripcion.write(f"(la prueba de {nombre} no se pudo hacer: {e})")
            return
        if respuesta.get("ok"):
            herramientas = [str(h) for h in respuesta.get("tools") or []]
            listado = ", ".join(herramientas) or "ninguna"
            transcripcion.write(
                f"(prueba de {nombre}: conecta y publica {len(herramientas)} "
                f"herramientas: {listado})"
            )
            if respuesta.get("oauth_state") is not None:
                # The state the probe accumulates to PERSIST is where the
                # tokens live: this surface only says that it is there.
                transcripcion.write(
                    f"(la prueba de {nombre} trajo estado de OAuth: lo guarda "
                    "el manifiesto, este terminal no lo pinta ni lo persiste)"
                )
            return
        transcripcion.write(
            f"(la prueba de {nombre} falló: {_razon_de_prueba(respuesta)})"
        )

    def _olvidar_oauth(self) -> None:
        """Forget the job AND its server together, so neither can label the other."""
        self._tarea_oauth = ""
        self._oauth_servidor = ""

    async def _oauth_mcp(self) -> None:
        """Authenticate one through the vendored OAuth routes, reading their state.

        The job is the vendored one (`POST /api/mcp/oauth/start`), and what is
        painted is the state the vendored status route reports, as that word.
        There is no second flow here: the exchange belongs to those routes, and
        this surface only starts the job and shows where it is. What is NOT
        painted is the state with the tokens (`oauth_state`). A job belongs to
        the server that started it: another server, a terminal status or any
        error/cancellation forgets it before another job can begin.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        servidor = self._servidor_elegido()
        if servidor is None:
            self._olvidar_oauth()
            transcripcion.write(
                "(ningún servidor MCP elegido: marca uno en la lista de servidores)"
            )
            return
        nombre = str(servidor.get("nombre") or "")
        try:
            if self._tarea_oauth and self._oauth_servidor != nombre:
                self._olvidar_oauth()
            if not self._tarea_oauth:
                try:
                    arranque = self.cliente.empezar_oauth_mcp(
                        _cuerpo_de_prueba(servidor)
                    )
                except tui_client.ErrorTui as e:
                    self._olvidar_oauth()
                    transcripcion.write(
                        f"(la autenticación de {nombre} no pudo empezar: {e.detalle})"
                    )
                    return
                except ValueError as e:
                    self._olvidar_oauth()
                    transcripcion.write(
                        f"(la autenticación de {nombre} no pudo empezar: {e})"
                    )
                    return
                if not arranque.get("ok"):
                    self._olvidar_oauth()
                    transcripcion.write(
                        f"(la autenticación de {nombre} no pudo empezar: "
                        f"{_razon_de_prueba(arranque)})"
                    )
                    return
                self._tarea_oauth = str(arranque.get("job_id") or "")
                if not self._tarea_oauth:
                    transcripcion.write(
                        f"(la autenticación de {nombre} no pudo empezar: "
                        "la ruta no devolvió una tarea)"
                    )
                    return
                self._oauth_servidor = nombre
                autorizacion = str(arranque.get("authorization_url") or "")
                transcripcion.write(
                    f"(autenticación de {nombre}: abre {autorizacion} en el "
                    "navegador para autorizarla)"
                )
            try:
                estado = self.cliente.estado_oauth_mcp(self._tarea_oauth)
            except tui_client.ErrorTui as e:
                self._olvidar_oauth()
                transcripcion.write(
                    f"(el estado de la autenticación de {nombre} no se pudo leer: "
                    f"{e.detalle})"
                )
                return
            transcripcion.write(_linea_de_oauth(nombre, estado))
            if str(estado.get("status") or "") in ("succeeded", "failed"):
                self._olvidar_oauth()
        except BaseException:
            # Cancellation and unexpected worker failures must not leave a job
            # bound to the next invocation. The original exception still flies.
            self._olvidar_oauth()
            raise

    def action_salir(self) -> None:
        self.exit()

    def action_toggle_theme(self) -> None:
        """The key the map publishes as `toggle_theme`: dark and light, in turn.

        The palette in force changes, exactly as the interface's own key does.
        What does NOT change is the declared configuration: a toggle in the
        middle of a conversation is a decision for this run, and writing the
        state file from the screen would make the product's configuration
        depend on which terminal happened to be open —and would be invisible
        under a project's own layer (P-120), which would look like a key that
        works until the terminal is opened again.
        """
        self.theme = TEMA_CLARO if self.theme == TEMA_OSCURO else TEMA_OSCURO

    def action_refrescar(self) -> None:
        self.run_worker(self._refrescar, name="refresco", group="refresco")

    def action_nueva(self) -> None:
        """A new conversation in `--repo`, over the brain the server has."""
        # Noted here and not when the worker starts: a line written right after
        # the key belongs to this conversation. Not exclusive, so that every
        # one asked for is answered and nothing waits on it for ever.
        self._creacion = _Nueva()
        self.run_worker(
            partial(self._crear, self._creacion), name="crear", group="crear"
        )

    async def _crear(self, nueva: _Nueva) -> None:
        # Cancelled only when the terminal is closed: then nothing is said to
        # those waiting, and their lines stay unconfirmed.
        nueva.conversacion = await self._pedir_conversacion()
        nueva.contestada.set()
        vigente = self._creacion is nueva
        if vigente:
            self._creacion = None
        if vigente and nueva.conversacion not in ("", self.abierta):
            self._abrir(nueva.conversacion)
            await self._refrescar()

    async def _pedir_conversacion(self) -> str:
        """The id of a new conversation, or "" once the screen has said why not."""
        transcripcion = self.query_one("#transcripcion", RichLog)
        directorio = Path(self.directorio).expanduser()
        if not directorio.is_dir():
            transcripcion.write(
                f"(no se puede crear la conversación: {directorio} no es un "
                "directorio; arranca `mag tui --repo <carpeta>`)"
            )
            return ""
        try:
            conversacion = await _sin_retener_la_salida(
                self.cliente.crear, str(directorio.resolve())
            )
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(no se pudo crear la conversación: {e.detalle})")
            return ""
        transcripcion.write(f"(conversación nueva en {directorio.resolve()})")
        return conversacion

    # Not exclusive: a second key must not cancel the wait for the first answer,
    # whose outcome would then never be said.

    def _lo_visto(self) -> _Visto:
        """What is on screen as a key is pressed. The key answers that and
        nothing that arrives between the press and the send."""
        if not self.screen_stack:
            return _Visto()
        entrada = self._entrada_elegida()
        espera = (
            self._estado_de_abierta == ESPERA_RESPUESTA or self.abierta in self._releer
        )
        return _Visto(
            entrada=entrada,
            entrada_dicha=(
                entrada is not None
                and _texto_de_entrada(entrada) == self._entrada_dicha
            ),
            hay_bandeja=bool(self.pendientes),
            bandeja_leida=self._bandeja_leida,
            conversacion=self.abierta if espera else "",
            acciones=self._acciones,
        )

    def action_aprobar(self) -> None:
        self.run_worker(
            partial(self._resolver, True, self._lo_visto()),
            name="resolver",
            group="resolver",
        )

    def action_siempre(self) -> None:
        self.run_worker(
            partial(self._resolver, True, self._lo_visto(), siempre=True),
            name="resolver",
            group="resolver",
        )

    def action_denegar(self) -> None:
        self.run_worker(
            partial(self._resolver, False, self._lo_visto()),
            name="resolver",
            group="resolver",
        )

    def _reclamar(self, clave: str) -> bool:
        """One answer at a time for what `clave` names; a second one is said."""
        if clave in self._en_vuelo:
            self.query_one("#transcripcion", RichLog).write(
                "(la respuesta anterior aún no ha llegado)"
            )
            return False
        self._en_vuelo.add(clave)
        return True

    async def _resolver(
        self, aceptar: bool, visto: _Visto, *, siempre: bool = False
    ) -> None:
        """Approve or deny: the tray entry in view, or the open turn's ask.

        The tray entry is the confirmation a route got a 409 with: approving
        spends that one approval on the request that asked for it. The
        conversation's own ask (the gate stopped an action of the agent) is
        the vendor's confirmation, answered the way the canvas answers its
        buttons. Both are the gate's machinery: one list, one id, one use.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        if not visto.bandeja_leida:
            transcripcion.write("(nada que resolver: la bandeja no se pudo leer)")
            return
        entrada = visto.entrada
        if entrada is not None:
            if self._sin_escribir(visto):
                return
            clave = str(entrada.get("id") or "")
            operacion = str(entrada.get("operacion") or "")
            if aceptar and _opciones_de(entrada):
                # A question is not approved: it is answered with one of its
                # options, and an approval with no option is refused by the
                # server (P-123). Saying so is the honest answer to ctrl+a.
                transcripcion.write(
                    "(una pregunta se responde con una de sus opciones: "
                    "pulsa el número de la opción elegida)"
                )
                return
            if siempre and not entrada.get("permisos"):
                transcripcion.write("(esto se pregunta cada vez: ctrl+a o ctrl+d)")
                return
            if not self._reclamar(clave):
                return
            resolver = self.cliente.aprobar if aceptar else self.cliente.denegar
            if siempre:
                resolver = partial(self.cliente.aprobar, recordar=True)
            try:
                await _sin_retener_la_salida(resolver, clave)
            except tui_client.ErrorTui as e:
                transcripcion.write(
                    f"(la confirmación no se pudo resolver: {e.detalle})"
                )
                return
            finally:
                self._en_vuelo.discard(clave)
            transcripcion.write(
                f"(confirmación {'aprobada' if aceptar else 'denegada'}: "
                f"{_visible(operacion)})"
            )
            await self._refrescar()
            return
        # With entries in the tray and none chosen, the key is not taken as an
        # answer to the conversation instead.
        if not visto.hay_bandeja and visto.conversacion:
            await self._contestar(
                visto.conversacion, visto.acciones, aceptar, siempre=siempre
            )
            return
        transcripcion.write(
            "(nada que resolver: elige una entrada de la bandeja con el ratón "
            "o las flechas, o espera a que una conversación pida confirmación)"
        )

    async def _contestar(
        self,
        conversacion: str,
        acciones: tuple[tui_client.AccionPendiente, ...],
        aceptar: bool,
        *,
        siempre: bool = False,
    ) -> None:
        """Answer what `conversacion` waited for when the key was pressed.

        The route takes no id, so what waits is compared just before sending.
        After it the conversation takes no other answer until a read started
        once this one was applied says what it waits for now.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        if conversacion in self._releer:
            transcripcion.write(
                "(la respuesta anterior aún no ha llegado o no se ha aplicado)"
            )
            return
        self._releer.add(conversacion)
        self._en_vuelo.add(conversacion)
        self._generacion[conversacion] = self._generacion.get(conversacion, 0) + 1
        if conversacion == self.abierta:
            # Said again when read again: what was shown is being answered.
            self._estado_de_abierta = ""
            self._acciones = ()
        try:
            ahora = await _sin_retener_la_salida(
                self.cliente.acciones_pendientes, conversacion
            )
            if not acciones or ahora != acciones:
                dicho = (
                    "(lo que esperaba tu respuesta ha cambiado: no se ha enviado nada)"
                )
            else:
                if siempre:
                    # Refused when this question has no "always": nothing is sent.
                    await _sin_retener_la_salida(
                        self.cliente.permitir_siempre, conversacion
                    )
                await _sin_retener_la_salida(
                    self.cliente.responder, conversacion, aceptar
                )
                self._contestado[conversacion] = acciones
                dicho = f"(respuesta {'aceptada' if aceptar else 'rechazada'})"
        except tui_client.ErrorTui as e:
            dicho = f"(la respuesta no se pudo enviar: {e.detalle})"
        finally:
            self._en_vuelo.discard(conversacion)
            self._generacion[conversacion] += 1
        transcripcion.write(dicho)
        await self._refrescar()

    def action_opcion(self, indice: str) -> None:
        """Answer the question in view with its option number `indice` (P-123)."""
        self.run_worker(
            partial(self._responder_opcion, int(indice), self._lo_visto()),
            name="resolver",
            group="resolver",
        )

    async def _responder_opcion(self, numero: int, visto: _Visto) -> None:
        """The chosen option travels through the SAME tray (P-123).

        The route is the one the canvas answers its buttons with
        (`POST /api/confirmaciones/<id>` with the option in the body): there
        is no second mechanism, so what the terminal chooses is what the
        agent that asked reads afterwards.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        if not visto.bandeja_leida:
            transcripcion.write("(nada que responder: la bandeja no se pudo leer)")
            return
        pendiente = visto.entrada
        if pendiente is None:
            transcripcion.write(
                "(nada que responder: elige una pregunta de la bandeja)"
            )
            return
        opciones = _opciones_de(pendiente)
        if not opciones or not 1 <= numero <= len(opciones):
            transcripcion.write("(ese número no es una opción de la pregunta en vista)")
            return
        if self._sin_escribir(visto):
            return
        clave = str(pendiente.get("id") or "")
        if not self._reclamar(clave):
            return
        try:
            await _sin_retener_la_salida(
                self.cliente.responder_pregunta, clave, opciones[numero - 1]
            )
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(la respuesta no se pudo enviar: {e.detalle})")
            return
        finally:
            self._en_vuelo.discard(clave)
        transcripcion.write(
            _visible(
                f"(respondido «{opciones[numero - 1]}» a: {pendiente.get('operacion')})"
            )
        )
        await self._refrescar()

    def on_input_submitted(self, evento: Input.Submitted) -> None:
        """The typed line: the one the app asked for, or a message.

        A message is the same POST the canvas sends, with the run on. When
        the box was taken to connect an MCP server (P-126) the line is that
        one instead —never a message— and the box goes back to being the
        message box even if the line came empty, so a stray Enter cannot
        leave it stuck taking MCP lines.
        """
        texto = evento.value.strip()
        pedida = self._linea_pedida
        if pedida:
            evento.input.value = ""
            self._cerrar_linea_mcp()
            if texto and pedida == "agregar":
                # A group of its own and not exclusive: a typed line is not
                # given up for a key that arrives behind it.
                self.run_worker(
                    partial(self._agregar_mcp, texto), name="mcp", group="mcp-agregar"
                )
            return
        if not texto:
            return
        sentido = COMANDOS_DE_HISTORIAL.get(texto)
        if sentido is not None:
            # A history command of the product, not a message: the box is
            # cleared at once and the operation never waits in the composer.
            evento.input.value = ""
            if not self.abierta and self._creacion is None:
                self.query_one("#transcripcion", RichLog).write(
                    "(sin conversación abierta: ctrl+n crea una)"
                )
                return
            # The conversation is captured HERE, at submission: a selection
            # change while the worker runs cannot retarget the operation. One
            # being created at this moment is the one written to, so the one
            # still on screen is never rolled back in its place.
            conversacion = self.abierta
            self.sin_confirmar.append(texto)
            self._escritos.append(
                partial(
                    self._mover_historial,
                    sentido,
                    conversacion,
                    texto,
                    self._creacion,
                )
            )
            self.run_worker(
                partial(self._historial, sentido, conversacion),
                name="enviar",
                group="enviar",
                exclusive=True,
            )
            return
        if not self.abierta and self._creacion is None:
            self.query_one("#transcripcion", RichLog).write(
                "(sin conversación abierta: ctrl+n crea una)"
            )
            return
        evento.input.value = ""
        self.sin_confirmar.append(texto)
        self._escritos.append(
            partial(self._entregar, texto, self.abierta, self._creacion)
        )
        self.run_worker(
            partial(self._enviar, texto), name="enviar", group="enviar", exclusive=True
        )

    async def _historial(self, sentido: str, conversacion: str) -> None:
        """Undo or redo one step of the conversation the command was written to.

        The backend owns the pointer, the tree and the record (P-114): this
        terminal only names the conversation and paints the validated answer.
        What is painted is its safe part: the direction, the id of the step,
        the pointer, the stash entry with what was set aside and the message
        for the person. The whole step is never painted, because its
        snapshots are internal names of the history.
        """
        await self._salir(partial(self._mover_historial, sentido, conversacion))

    async def _salir(self, propio: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Run what was written and has not left yet, in the order written.

        The group is exclusive (spec 017): a newer line cancels the worker of
        the one before, which may not have had its first turn, so the worker
        that does run takes them all. Once taken they are not given up: the
        cancellation reaches the wait, not the requests.
        """
        pendientes, self._escritos = self._escritos or [propio], []
        salida = asyncio.gather(*(pedido() for pedido in pendientes))
        self._pedidos.add(salida)
        salida.add_done_callback(self._pedidos.discard)
        await asyncio.shield(salida)

    def _turno_de(self, conversacion: str) -> asyncio.Lock:
        """The turn of one conversation: nothing waits for another one's."""
        return self._turnos.setdefault(conversacion, asyncio.Lock())

    def _dar_por_dicho(self, escrito: str) -> None:
        """The screen said what became of it: nothing to say on the way out."""
        with contextlib.suppress(ValueError):
            self.sin_confirmar.remove(escrito)

    async def _mover_historial(
        self,
        sentido: str,
        conversacion: str,
        escrito: str = "",
        creacion: _Nueva | None = None,
    ) -> None:
        transcripcion = self.query_one("#transcripcion", RichLog)
        if creacion:
            await creacion.contestada.wait()
            conversacion = creacion.conversacion
        if not conversacion:
            transcripcion.write(f"(no se pudo {sentido}: la conversación no se creó)")
            self._dar_por_dicho(escrito)
            return
        mover = self.cliente.deshacer if sentido == "deshacer" else self.cliente.rehacer
        try:
            async with self._turno_de(conversacion):
                respuesta = await _sin_retener_la_salida(mover, conversacion)
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(no se pudo {sentido}: {e.detalle})")
            self._dar_por_dicho(escrito)
            return
        paso = respuesta["paso"]
        resguardo = (
            f" · resguardo {respuesta['resguardo']}" if respuesta["resguardo"] else ""
        )
        transcripcion.write(
            f"(historial: {respuesta['sentido']} · paso {paso['id']} · "
            f"punto {respuesta['punto']}{resguardo} · {respuesta['aviso']})"
        )
        self._dar_por_dicho(escrito)
        await self._refrescar()

    async def _enviar(self, texto: str) -> None:
        """Send it and let the refresh paint the answer: no echo of our own.

        Writing the line here would show it twice, because the next refresh
        appends the message the server already has. The screen reads the
        server every second, so the message and its answer are what the
        server says, not what this client hopes it said.
        """
        await self._salir(partial(self._entregar, texto, self.abierta, self._creacion))

    async def _entregar(
        self, texto: str, abierta: str, creacion: _Nueva | None
    ) -> None:
        """Send one message where it was written to, or say that it did not go.

        `abierta` and `creacion` are what was there when the line was written:
        the open conversation, or the one being created at that moment.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        destino = abierta
        if creacion:
            # Waited for outside any turn, which is the conversation's own.
            await creacion.contestada.wait()
            destino = creacion.conversacion
        if not destino:
            # The one it was written to does not exist: the one that was open
            # is not where the person meant to say it.
            transcripcion.write(
                f"(el mensaje no se pudo enviar, la conversación no se creó: {texto})"
            )
        else:
            async with self._turno_de(destino):
                try:
                    await _sin_retener_la_salida(self.cliente.enviar, destino, texto)
                except tui_client.ErrorTui as e:
                    transcripcion.write(f"(el mensaje no se pudo enviar: {e.detalle})")
        # A wait cut by closing the terminal never gets here, and the line stays
        # to be said on the way out.
        self._dar_por_dicho(texto)


def run(
    base_url: str, token: str, carpeta: str = ".", tools: tuple[str, ...] = ()
) -> int:
    """Open the terminal interface. It returns 0 when the user leaves it."""
    cliente = tui_client.ClienteTui(base_url, token)
    cliente.tools = tools
    app = TuiApp(cliente, directorio=carpeta)
    try:
        app.run()
    finally:
        cliente.close()
    for texto in app.sin_confirmar:
        print(f"(mensaje sin confirmar al salir: {texto})")
    return 0
