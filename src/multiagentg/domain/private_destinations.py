"""The private destinations a user lets the reads made for the model reach.

What the agent reads from the web goes to public addresses only. The URL of an MCP
server is judged by a looser rule, whoever hands it
(`brain_health.destinos.motivo_de_bloqueo`): this machine and the local network are
reached. The exception to the web rule is the user's to write, in the `prefs.toml`
of the state folder:

    [web]
    private_destinations = ["192.168.1.20", "10.8.0.0/24", "nas.home.arpa"]

An entry is an address, a network or the name of a host, and it opens no more
than it says:

- a name opens the private addresses it resolves to, and never this machine or a
  metadata service: whoever answers for that name could point it there;
- this machine, the link-local addresses and the metadata services are opened by
  writing their own address, or a network inside theirs. `0.0.0.0/0` does not
  open them;
- `localhost` is this machine, written by its name.

Which addresses are private is not decided here (`brain_health.destinos`), and
neither is which file may carry the section (`agent_server.web_destinations`).

Layer: domain. Pure: it reads no file and resolves no name.
"""

import ipaddress
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

#: The section of `prefs.toml` and its one key.
SECTION = "web"
KEY = "private_destinations"

#: More entries than these are not a list somebody wrote by hand.
MAX_ENTRIES = 256

Address = ipaddress.IPv4Address | ipaddress.IPv6Address
Network = ipaddress.IPv4Network | ipaddress.IPv6Network

#: What `localhost` stands for as an entry.
_THIS_MACHINE: tuple[Network, ...] = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
)

_LABEL = r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?"
_NAME = re.compile(rf"{_LABEL}(?:\.{_LABEL})*")
#: A last label that a resolver reads as a number: the text is an address written
#: in another base, not a name.
_NUMBER = re.compile(r"[0-9]+|0x[0-9a-f]*")


class PrivateDestinationsError(ValueError):
    """Why the section cannot be honoured."""


def normal_name(host: str) -> str:
    """A host name as it is compared: lower case, without the final dot, and an
    international name in the ASCII form a resolver is asked for."""
    name = unicodedata.normalize("NFKC", host).replace("\u3002", ".")
    name = name.strip().lower().removesuffix(".")
    if name.isascii():
        return name
    try:
        return name.encode("idna").decode("ascii")
    except UnicodeError:
        return name


@dataclass(frozen=True, slots=True)
class PrivateDestinations:
    """What a user allows; empty, which is the default, allows nothing."""

    hosts: frozenset[str] = frozenset()
    networks: tuple[Network, ...] = ()
    #: What the machine's administrator lets a user allow, or None when they say
    #: nothing. It takes away and never adds.
    cap: "PrivateDestinations | None" = None

    @classmethod
    def from_dict(cls, section: Mapping[str, Any]) -> "PrivateDestinations":
        """The section as declared; `PrivateDestinationsError` when it is not one."""
        unknown = sorted(str(key) for key in section if key != KEY)
        if unknown:
            raise PrivateDestinationsError(f"unknown key: {SECTION}.{unknown[0]}")
        entries = section.get(KEY, [])
        if not isinstance(entries, list | tuple):
            raise PrivateDestinationsError(f"{SECTION}.{KEY} must be a list of texts")
        if len(entries) > MAX_ENTRIES:
            raise PrivateDestinationsError(
                f"{SECTION}.{KEY} has more than {MAX_ENTRIES} entries"
            )
        hosts: set[str] = set()
        networks: list[Network] = []
        for entry in entries:
            if not isinstance(entry, str) or not entry.strip():
                raise PrivateDestinationsError(
                    f"{SECTION}.{KEY} must be a list of texts"
                )
            text = entry.strip()
            if normal_name(text) == "localhost":
                networks += _THIS_MACHINE
                continue
            network = _network_of(text)
            if network is not None:
                networks.append(network)
                continue
            hosts.add(_name_of(text))
        return cls(frozenset(hosts), tuple(networks))

    def capped_by(self, cap: "PrivateDestinations") -> "PrivateDestinations":
        """The same, taking away what `cap` does not allow too."""
        return replace(self, cap=cap)

    def allows(
        self, address: Address, host: str = "", *, sensitive: Network | None = None
    ) -> bool:
        """Whether a read of `host`, which resolved to `address`, may go there.

        `sensitive` is the network of this machine, of the link or of a metadata
        service the address belongs to, None for any other private one: there only
        an entry inside that very network counts.
        """
        if self.cap is not None and not self.cap.allows(
            address, host, sensitive=sensitive
        ):
            return False
        if sensitive is None and host and normal_name(host) in self.hosts:
            return True
        return any(
            address in network and (sensitive is None or _inside(network, sensitive))
            for network in self.networks
        )


#: Nothing private: what a read gets when nobody says otherwise.
NOTHING = PrivateDestinations()


def _inside(network: Network, other: Network) -> bool:
    """Whether every address of `network` is one of `other`."""
    return (
        network.network_address in other
        and network.broadcast_address in other
        and network.prefixlen >= other.prefixlen
    )


def _network_of(text: str) -> Network | None:
    """The address or network an entry writes, or None when it is not one."""
    try:
        network = ipaddress.ip_network(text)
    except ValueError:
        if "/" not in text and ":" not in text:
            return None
        raise PrivateDestinationsError(
            f"{SECTION}.{KEY}: {text!r} is not a host, an address or a network: it "
            "takes no scheme, port or path, and a network has no host bits"
        ) from None
    if isinstance(network, ipaddress.IPv6Network) and (
        network.network_address.ipv4_mapped is not None
    ):
        raise PrivateDestinationsError(
            f"{SECTION}.{KEY}: write {text!r} as the IPv4 address it carries"
        )
    return network


def _name_of(text: str) -> str:
    """The host name an entry writes, or why it is not one."""
    name = normal_name(text)
    if len(name) > 253 or not _NAME.fullmatch(name):
        raise PrivateDestinationsError(
            f"{SECTION}.{KEY}: {text!r} is not a host, an address or a network: a "
            "name is written whole, with no wildcard"
        )
    if _NUMBER.fullmatch(name.rpartition(".")[2]):
        raise PrivateDestinationsError(
            f"{SECTION}.{KEY}: write the address {text!r} as four decimal numbers"
        )
    return name
