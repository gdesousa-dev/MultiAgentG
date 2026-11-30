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
  with an approval without an option.

There is ONE list on the screen that is not a route: the terminal plugins
(B-33). They are the terminal's own configuration, declared in
`plugins_terminal.toml` of the state directory and apart from `plugins.toml`,
so they are read from here and never from the server —a server that runs
somewhere else, or one that does not answer, leaves the list exactly as it is
declared. The list paints the order that decides them, the options each one
carries, and what is off too, with the entry that turned it off.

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
answered when the tray has the focus, not while writing. The screen refreshes
from the server every second on its own, so the agent's answer and a new tray
entry appear without touching anything.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, ClassVar

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Header, Input, OptionList, RichLog, Static

from multiagentg.infrastructure.agent_server import tui_client
from multiagentg.infrastructure.plugins import terminal
from multiagentg.infrastructure.plugins.terminal import PluginTerminal

#: How often the screen is refreshed from the server, in seconds. The agent's
#: answer and a new pending confirmation appear without touching anything.
REFRESCO_S = 1.0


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
    if plugin.opciones:
        opciones = ", ".join(
            f"{clave}={valor!r}" for clave, valor in plugin.opciones.items()
        )
        return f"{plugin.nombre} [{situacion}] {opciones}"
    return f"{plugin.nombre} [{situacion}]"


def _linea_de_bandeja(pendiente: Mapping[str, Any]) -> str:
    """One line for the tray: what is being confirmed, and from where.

    A question of the agent (P-123) is not a yes/no: it carries its options,
    so the line ends with one number per option —the key that answers it—
    instead of the origin a gate confirmation carries.
    """
    operacion = str(pendiente.get("operacion") or "").strip()
    if len(operacion) > 70:
        operacion = operacion[:67] + "..."
    origen = str(pendiente.get("origen") or "")
    riesgo = str(pendiente.get("riesgo") or "")
    queda = pendiente.get("caduca_en_s")
    partes = [parte for parte in (origen, riesgo) if parte]
    if queda is not None:
        partes.append(f"{queda}s")
    opciones = [str(opcion) for opcion in pendiente.get("opciones") or []]
    if opciones:
        teclas = "  ".join(f"[{i + 1}] {opcion}" for i, opcion in enumerate(opciones))
        return f"? {operacion or '(sin pregunta)'} — {teclas}"
    return f"{operacion or '(sin operación)'} ({', '.join(partes)})"


def _opciones_de(pendiente: Mapping[str, Any] | None) -> list[str]:
    """The options of a question, empty for anything that is not one."""
    if pendiente is None:
        return []
    return [str(opcion) for opcion in pendiente.get("opciones") or []]


class TuiApp(App):
    """The terminal interface: the canvas's product, drawn in a terminal."""

    TITLE = "MultiAgentG"

    CSS = """
    #lateral { width: 46; border-right: solid $primary; }
    #conversaciones { height: 1fr; }
    #bandeja { height: 12; }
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
        # The conversation in view, what the tray shows and its status.
        self.abierta = ""
        self.conversaciones: Sequence[Mapping[str, Any]] = ()
        self.pendientes: Sequence[Mapping[str, Any]] = ()
        self._estado_de_abierta = ""
        # How many messages are already on screen: the refresh appends what is
        # new instead of redrawing the whole transcript on every second.
        self._mensajes_en_pantalla = 0

    # --- The screen -------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="cuerpo"):
            with Vertical(id="lateral"):
                yield Static("Conversaciones", classes="etiqueta")
                yield OptionList(id="conversaciones")
                yield Static("Bandeja de confirmaciones", classes="etiqueta")
                yield OptionList(id="bandeja")
                # The terminal plugins are the terminal's own (B-33): this list
                # is not a route of the server and is painted even when the
                # server does not answer.
                yield Static("Plugins de terminal", classes="etiqueta")
                yield OptionList(id="plugins")
            with Vertical(id="centro"):
                yield RichLog(id="transcripcion", markup=False, wrap=True)
                yield Static("", id="estado")
                yield Input(
                    id="entrada",
                    placeholder="Escribe un mensaje y pulsa Enter (ctrl+a aprobar, "
                    "ctrl+d denegar, ctrl+n nueva, ctrl+r refrescar)",
                )
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#entrada", Input).focus()
        self.set_interval(REFRESCO_S, self.action_refrescar)
        self.run_worker(self._refrescar(), name="refresco", exclusive=True)

    # --- Reading the server ------------------------------------------------------

    async def _refrescar(self) -> None:
        """Read the server and leave the screen as it is now.

        A failure of one call (the server stopped, a route answered 404) is a
        line in the transcript, never a dead screen.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        # The terminal plugins first, and before the server is asked at all:
        # the list is the terminal's own, so a server that does not answer
        # must not leave it unpainted.
        self._ver_plugins()
        try:
            info = self.cliente.informacion()
            version = str(info.get("version") or "")
            self.sub_title = self.cliente.base + (f" · {version}" if version else "")
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(el servidor no contesta: {e.detalle})")
            return
        try:
            conversaciones = self.cliente.conversaciones()
        except tui_client.ErrorTui as e:
            conversaciones = []
            transcripcion.write(f"(no se pudo leer la lista: {e.detalle})")
        self.conversaciones = conversaciones
        lista = self.query_one("#conversaciones", OptionList)
        seleccion = lista.highlighted
        lista.clear_options()
        for info_conv in conversaciones:
            lista.add_option(_linea_de_conversacion(info_conv))
        if conversaciones:
            lista.highlighted = min(seleccion or 0, len(conversaciones) - 1)

        if not self.abierta or not any(
            str(c.get("id")) == self.abierta for c in conversaciones
        ):
            self.abierta = await self._elegir_abierta(conversaciones)
            self._mensajes_en_pantalla = 0
        await self._ver_transcripcion(transcripcion)
        await self._ver_estado()
        self._ver_bandeja()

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
        for plugin in terminal.resolver().plugins:
            lista.add_option(_linea_de_terminal(plugin))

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
        if not elegida or elegida == self.abierta:
            return
        self.abierta = elegida
        self._mensajes_en_pantalla = 0
        self.run_worker(self._refrescar(), name="refresco", exclusive=True)

    async def _elegir_abierta(self, conversaciones: Sequence[Mapping[str, Any]]) -> str:
        """Which conversation opens: the live one, or the most recent one.

        `/api/sesion` (P-118) says where the server left the user, which is
        what the canvas resumes too. Without a live one, the first of the
        list —the most recent, the server's own order.
        """
        viva = ""
        try:
            sesion = self.cliente.sesion_viva()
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
        if not self.abierta:
            return
        try:
            mensajes = self.cliente.transcripcion(self.abierta)
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(no se pudo leer la conversación: {e.detalle})")
            return
        if len(mensajes) < self._mensajes_en_pantalla:
            # The conversation changed under our feet (navigated or compacted):
            # redraw it whole instead of leaving half of another one there.
            transcripcion.clear()
            self._mensajes_en_pantalla = 0
        for mensaje in mensajes[self._mensajes_en_pantalla :]:
            quien = "tú" if mensaje["role"] == "user" else "agente"
            transcripcion.write(f"{quien}: {mensaje['text']}")
        self._mensajes_en_pantalla = len(mensajes)

    async def _ver_estado(self) -> None:
        """The status of the open conversation, with what it is waiting for."""
        estado = self.query_one("#estado", Static)
        if not self.abierta:
            estado.update("sin conversación abierta · ctrl+n crea una")
            self._estado_de_abierta = ""
            return
        try:
            info = self.cliente.conversacion(self.abierta)
        except tui_client.ErrorTui as e:
            estado.update(f"conversación {self.abierta[:8]}: {e.detalle}")
            return
        self._estado_de_abierta = str(info.get("execution_status") or "")
        texto = f"conversación {self.abierta[:8]} · {self._estado_de_abierta}"
        if self._estado_de_abierta == "waiting_for_confirmation":
            texto += " · esperando tu respuesta: ctrl+a aceptar, ctrl+d rechazar"
        estado.update(texto)

    def _ver_bandeja(self) -> None:
        """The single tray, with each pending one and its seconds left."""
        bandeja = self.query_one("#bandeja", OptionList)
        seleccion = bandeja.highlighted
        bandeja.clear_options()
        try:
            pendientes = self.cliente.bandeja()
        except tui_client.ErrorTui as e:
            pendientes = []
            self.query_one("#transcripcion", RichLog).write(
                f"(no se pudo leer la bandeja: {e.detalle})"
            )
        for pendiente in pendientes:
            bandeja.add_option(_linea_de_bandeja(pendiente))
        self.pendientes = pendientes
        if pendientes:
            bandeja.highlighted = min(seleccion or 0, len(pendientes) - 1)

    # --- What the person does ------------------------------------------------------

    def action_salir(self) -> None:
        self.exit()

    def action_refrescar(self) -> None:
        self.run_worker(self._refrescar(), name="refresco", exclusive=True)

    def action_nueva(self) -> None:
        """A new conversation in `--repo`, over the brain the server has."""
        self.run_worker(self._crear(), name="crear", exclusive=True)

    async def _crear(self) -> None:
        transcripcion = self.query_one("#transcripcion", RichLog)
        directorio = Path(self.directorio).expanduser()
        if not directorio.is_dir():
            transcripcion.write(
                f"(no se puede crear la conversación: {directorio} no es un "
                "directorio; arranca `mag tui --repo <carpeta>`)"
            )
            return
        try:
            conversacion = self.cliente.crear(str(directorio.resolve()))
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(no se pudo crear la conversación: {e.detalle})")
            return
        self.abierta = conversacion
        self._mensajes_en_pantalla = 0
        transcripcion.write(f"(conversación nueva en {directorio.resolve()})")
        await self._refrescar()

    def action_aprobar(self) -> None:
        self.run_worker(self._resolver(True), name="resolver", exclusive=True)

    def action_denegar(self) -> None:
        self.run_worker(self._resolver(False), name="resolver", exclusive=True)

    async def _resolver(self, aceptar: bool) -> None:
        """Approve or deny: the tray entry in view, or the open turn's ask.

        The tray entry is the confirmation a route got a 409 with: approving
        spends that one approval on the request that asked for it. The
        conversation's own ask (the gate stopped an action of the agent) is
        the vendor's confirmation, answered the way the canvas answers its
        buttons. Both are the gate's machinery: one list, one id, one use.
        """
        bandeja = self.query_one("#bandeja", OptionList)
        indice = bandeja.highlighted
        transcripcion = self.query_one("#transcripcion", RichLog)
        if indice is not None and 0 <= indice < len(self.pendientes):
            clave = str(self.pendientes[indice].get("id") or "")
            operacion = str(self.pendientes[indice].get("operacion") or "")
            if aceptar and _opciones_de(self.pendientes[indice]):
                # A question is not approved: it is answered with one of its
                # options, and an approval with no option is refused by the
                # server (P-123). Saying so is the honest answer to ctrl+a.
                transcripcion.write(
                    "(una pregunta se responde con una de sus opciones: "
                    "pulsa el número de la opción elegida)"
                )
                return
            try:
                if aceptar:
                    self.cliente.aprobar(clave)
                else:
                    self.cliente.denegar(clave)
            except tui_client.ErrorTui as e:
                transcripcion.write(
                    f"(la confirmación no se pudo resolver: {e.detalle})"
                )
                return
            transcripcion.write(
                f"(confirmación {'aprobada' if aceptar else 'denegada'}: {operacion})"
            )
            await self._refrescar()
            return
        if self.abierta and self._estado_de_abierta == "waiting_for_confirmation":
            try:
                self.cliente.responder(self.abierta, aceptar)
            except tui_client.ErrorTui as e:
                transcripcion.write(f"(la respuesta no se pudo enviar: {e.detalle})")
                return
            transcripcion.write(f"(respuesta {'aceptada' if aceptar else 'rechazada'})")
            await self._refrescar()
            return
        transcripcion.write(
            "(nada que resolver: elige una entrada de la bandeja con el ratón "
            "o las flechas, o espera a que una conversación pida confirmación)"
        )

    def action_opcion(self, indice: str) -> None:
        """Answer the question in view with its option number `indice` (P-123)."""
        self.run_worker(
            self._responder_opcion(int(indice)), name="resolver", exclusive=True
        )

    async def _responder_opcion(self, numero: int) -> None:
        """The chosen option travels through the SAME tray (P-123).

        The route is the one the canvas answers its buttons with
        (`POST /api/confirmaciones/<id>` with the option in the body): there
        is no second mechanism, so what the terminal chooses is what the
        agent that asked reads afterwards.
        """
        bandeja = self.query_one("#bandeja", OptionList)
        indice = bandeja.highlighted
        transcripcion = self.query_one("#transcripcion", RichLog)
        if indice is None or not 0 <= indice < len(self.pendientes):
            transcripcion.write(
                "(nada que responder: elige una pregunta de la bandeja)"
            )
            return
        pendiente = self.pendientes[indice]
        opciones = _opciones_de(pendiente)
        if not opciones or not 1 <= numero <= len(opciones):
            transcripcion.write("(ese número no es una opción de la pregunta en vista)")
            return
        try:
            self.cliente.responder_pregunta(
                str(pendiente.get("id") or ""), opciones[numero - 1]
            )
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(la respuesta no se pudo enviar: {e.detalle})")
            return
        transcripcion.write(
            f"(respondido «{opciones[numero - 1]}» a: {pendiente.get('operacion')})"
        )
        await self._refrescar()

    def on_input_submitted(self, evento: Input.Submitted) -> None:
        """A message: the same POST the canvas sends, with the run on."""
        texto = evento.value.strip()
        if not texto:
            return
        if not self.abierta:
            self.query_one("#transcripcion", RichLog).write(
                "(sin conversación abierta: ctrl+n crea una)"
            )
            return
        evento.input.value = ""
        self.run_worker(self._enviar(texto), name="enviar", exclusive=True)

    async def _enviar(self, texto: str) -> None:
        """Send it and let the refresh paint the answer: no echo of our own.

        Writing the line here would show it twice, because the next refresh
        appends the message the server already has. The screen reads the
        server every second, so the message and its answer are what the
        server says, not what this client hopes it said.
        """
        transcripcion = self.query_one("#transcripcion", RichLog)
        try:
            self.cliente.enviar(self.abierta, texto)
        except tui_client.ErrorTui as e:
            transcripcion.write(f"(el mensaje no se pudo enviar: {e.detalle})")


def run(base_url: str, token: str, carpeta: str = ".") -> int:
    """Open the terminal interface. It returns 0 when the user leaves it."""
    cliente = tui_client.ClienteTui(base_url, token)
    app = TuiApp(cliente, directorio=carpeta)
    try:
        app.run()
    finally:
        cliente.close()
    return 0
