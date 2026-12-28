"""The ordered controls that turn plugins on and off (spec 033).

One grammar and one matcher for both plugin families: `id`, `*` and `prefix.*`,
each optionally negated by a leading `-`. The last entry that matches a plugin
decides it. Pure: no I/O and no policy about where a control comes from.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_PREFIX = re.compile(r"[a-z0-9][a-z0-9_.-]{0,62}\.\*")


@dataclass(frozen=True, slots=True)
class Control:
    """One entry: `text` as written, `pattern` without the `-`.

    `origin` is what the reader says of the document it came from.
    """

    text: str
    pattern: str
    disabled: bool
    origin: str


@dataclass(frozen=True, slots=True)
class SelectionDecision:
    """Whether a plugin is on, and the control that says so (None: the default)."""

    enabled: bool
    deciding: Control | None


def is_plugin_id(text: str) -> bool:
    """True for a plugin id: 1 to 64 of `a-z0-9_.-`, starting with a letter or digit."""
    return _ID.fullmatch(text) is not None


def parse_control(text: str, *, origin: str) -> Control:
    """The control `text` writes. Nothing is trimmed; the reason never quotes it."""
    if not isinstance(text, str):
        raise ValueError(f"un control es un texto, no {type(text).__name__}")
    pattern = text.removeprefix("-")
    if not (pattern == "*" or is_plugin_id(pattern) or _PREFIX.fullmatch(pattern)):
        raise ValueError(
            "control mal formado: se espera un id, '*' o 'prefijo.*', con un "
            "solo '-' delante para apagar, y sin espacios"
        )
    return Control(text, pattern, pattern != text, origin)


def matches(pattern: str, plugin_id: str) -> bool:
    """True when `pattern` names `plugin_id`."""
    if pattern == "*":
        return True
    if pattern.endswith(".*"):
        return plugin_id.startswith(pattern[:-1])
    return pattern == plugin_id


def select(
    plugin_id: str, controls: Iterable[Control], *, default_enabled: bool
) -> SelectionDecision:
    """What the last control that matches `plugin_id` leaves it in."""
    deciding = None
    for control in controls:
        if matches(control.pattern, plugin_id):
            deciding = control
    enabled = default_enabled if deciding is None else not deciding.disabled
    return SelectionDecision(enabled, deciding)
