"""Connections of the agent's web requests: only to an address the gate accepts.

`brain_health.destinos` judges a URL before the request, and the connection then
resolves the name AGAIN: a lookup that failed the first time, or a name that
rebinds, answered 127.0.0.1 to the connection and it went there. Here the name is
resolved once, its answers are judged and the socket goes to one of those very
addresses, for the first request and for every redirect.

Through a proxy of the environment the connection is the proxy's and the proxy
resolves the name: there only the gate of before the request applies.

It is also the wall deadline of a whole read (`run_within`): the resolution of a
name, the handshake, the headers and the body.

Layer: infrastructure.
"""

import http.client
import socket
import ssl
import threading
import urllib.request
from collections.abc import Callable

from multiagentg.domain.private_destinations import NOTHING, PrivateDestinations
from multiagentg.infrastructure.brain_health import destinos, sonda

#: How long a cut read is given to end. With its sockets cut it ends at once; one
#: still resolving a name is left behind rather than waited for.
_GRACE_S = 1.0
#: How long past the deadline a socket's own timer is set. The wall is what ends a
#: read: a timer for the very same moment may fire first, a few milliseconds early
#: on Windows, and report itself instead of the deadline.
_SOCKET_SLACK_S = 0.25


class RefusedDestination(OSError):
    """The address a connection was about to reach is one the agent does not go to."""


class DeadlineReached(TimeoutError):
    """The whole read did not end in its time."""


#: The wall deadline of one read: the probe's, whose cut also wakes a reader on
#: Windows and over TLS.
Deadline = sonda._Plazo


def run_within[T](seconds: float, work: Callable[[Deadline], T], *, name: str) -> T:
    """What `work` returns, or `DeadlineReached` once `seconds` have passed.

    It runs in a thread the deadline can abandon, and its sockets are cut when it
    does: the resolution of a name has no timeout of its own, and a server that
    drips never trips a socket's. What ends once the time is spent is
    `DeadlineReached` whatever it says, also when the thread ended by itself
    before this one woke to cut it.
    """
    deadline = Deadline(seconds)
    outcome: list[T] = []
    failure: list[Exception] = []
    spent = threading.Event()

    def target() -> None:
        try:
            outcome.append(work(deadline))
        except Exception as exc:
            failure.append(exc)
        # Judged here, when the work ends: the caller may wake much later.
        if deadline.restante() <= 0:
            spent.set()

    thread = threading.Thread(target=target, name=name, daemon=True)
    thread.start()
    thread.join(seconds + sonda._TIMEOUT_MINIMO_S)
    if thread.is_alive():
        deadline.cortar()
        thread.join(_GRACE_S)
        raise DeadlineReached
    if spent.is_set():
        raise DeadlineReached
    if failure:
        raise failure[0]
    if not outcome:
        raise OSError("the read ended without anything")
    return outcome[0]


def _connect(
    address: tuple[str, int],
    deadline: Deadline,
    *,
    judged: bool,
    allowed: PrivateDestinations = NOTHING,
) -> socket.socket:
    """The TCP connection to `address`, each of its addresses in turn.

    With `judged`, one refused answer refuses them all, as in the gate. Each
    attempt gets the time that is left and the socket is noted so the deadline
    can cut it.
    """
    host, port = address
    answers = destinos._resolver(host, port)
    if judged:
        refusal = destinos.bloqueo_web(destinos.direcciones_de(answers), host, allowed)
        if refusal:
            raise RefusedDestination(refusal)
    last = OSError(f"{host} gave no address")
    for answer in answers:
        # A name here would be resolved once more, past the judgement.
        if not destinos.direcciones_de([answer]):
            continue
        deadline.comprobar()
        left = max(deadline.restante(), sonda._TIMEOUT_MINIMO_S)
        try:
            sock = socket.create_connection(
                (answer, port), timeout=left + _SOCKET_SLACK_S
            )
        except OSError as exc:
            last = exc
            continue
        try:
            deadline.registrar(sock)
        except TimeoutError:
            sock.close()
            raise
        return sock
    raise last


def opener(
    *handlers: type[urllib.request.BaseHandler],
    deadline: Deadline,
    allowed: PrivateDestinations = NOTHING,
) -> urllib.request.OpenerDirector:
    """`urllib`'s opener, proxies of the environment included, whose connections
    to a destination only reach an address the gate accepts.

    `handlers` are added to it: what a redirect does is the caller's to say. TLS
    still asks for, and checks, the certificate of the name. `allowed` is what the
    user opens of the private addresses, judged as before the request.
    """

    class Plain(http.client.HTTPConnection):
        judged = True

        def connect(self) -> None:
            self._create_connection = self._create
            super().connect()

        def _create(self, address, timeout=None, source_address=None):
            return _connect(address, deadline, judged=self.judged, allowed=allowed)

    class Secure(Plain, http.client.HTTPSConnection):
        pass

    def connection_of(kind: type[Plain], request: urllib.request.Request):
        # A proxy handler has already replaced the host of a proxied request.
        judged = request.host == urllib.request.Request(request.full_url).host

        def build(host: str, **options) -> Plain:
            connection = kind(host, **options)
            connection.judged = judged
            return connection

        return build

    class Tls(ssl.SSLSocket):
        # `wrap_socket` moves the handle out of the socket `_connect` noted:
        # without this one the cut would reach nothing over https.
        def do_handshake(self, block: bool = False) -> None:
            deadline.registrar(self)
            super().do_handshake(block)

    context = ssl.create_default_context()
    context.sslsocket_class = Tls

    class Http(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(connection_of(Plain, req), req)

    class Https(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(connection_of(Secure, req), req, context=context)

    return urllib.request.build_opener(*handlers, Http, Https(context=context))
