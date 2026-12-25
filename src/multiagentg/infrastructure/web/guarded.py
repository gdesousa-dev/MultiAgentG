"""Connections of the agent's web requests: only to an address the gate accepts.

`brain_health.destinos` judges a URL before the request, and the connection then
resolves the name AGAIN: a lookup that failed the first time, or a name that
rebinds, answered 127.0.0.1 to the connection and it went there. Here the name is
resolved once, its answers are judged and the socket goes to one of those very
addresses, for the first request and for every redirect.

Through a proxy of the environment the connection is the proxy's and the proxy
resolves the name: there only the gate of before the request applies.

Layer: infrastructure.
"""

import http.client
import socket
import ssl
import urllib.request

from multiagentg.infrastructure.brain_health import destinos, sonda


class RefusedDestination(OSError):
    """The address a connection was about to reach is one the agent does not go to."""


def _connect(
    address: tuple[str, int],
    timeout: float | None,
    deadline: sonda._Plazo | None,
    *,
    judged: bool,
) -> socket.socket:
    """The TCP connection to `address`, each of its addresses in turn.

    With `judged`, one refused answer refuses them all, as in the gate. With a
    `deadline`, each attempt gets the time that is left and the socket is noted so
    the deadline can cut it.
    """
    host, port = address
    answers = destinos._resolver(host, port)
    if judged:
        refusal = destinos.bloqueo_web(destinos.direcciones_de(answers))
        if refusal:
            raise RefusedDestination(refusal)
    last = OSError(f"{host} gave no address")
    for answer in answers:
        # A name here would be resolved once more, past the judgement.
        if not destinos.direcciones_de([answer]):
            continue
        if deadline is not None:
            deadline.comprobar()
            timeout = max(deadline.restante(), sonda._TIMEOUT_MINIMO_S)
        try:
            sock = socket.create_connection((answer, port), timeout=timeout)
        except OSError as exc:
            last = exc
            continue
        if deadline is not None:
            try:
                deadline.registrar(sock)
            except TimeoutError:
                sock.close()
                raise
        return sock
    raise last


def opener(
    *handlers: type[urllib.request.BaseHandler],
    deadline: sonda._Plazo | None = None,
) -> urllib.request.OpenerDirector:
    """`urllib`'s opener, proxies of the environment included, whose connections
    to a destination only reach an address the gate accepts.

    `handlers` are added to it: what a redirect does is the caller's to say. TLS
    still asks for, and checks, the certificate of the name.
    """

    class Plain(http.client.HTTPConnection):
        judged = True

        def connect(self) -> None:
            self._create_connection = self._create
            super().connect()

        def _create(self, address, timeout=None, source_address=None):
            return _connect(address, timeout, deadline, judged=self.judged)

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

    context = ssl.create_default_context()

    class Http(urllib.request.HTTPHandler):
        def http_open(self, req):
            return self.do_open(connection_of(Plain, req), req)

    class Https(urllib.request.HTTPSHandler):
        def https_open(self, req):
            return self.do_open(connection_of(Secure, req), req, context=context)

    return urllib.request.build_opener(*handlers, Http, Https(context=context))
