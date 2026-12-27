"""The `[diagnostics]` section: whether aggregate diagnostics may be captured.

Layer: domain. Pure: it reads no file.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

#: The section of `prefs.toml` and its one key.
SECTION = "diagnostics"
KEY = "enabled"


@dataclass(frozen=True, slots=True)
class DiagnosticsPolicy:
    """Off unless somebody declares it: a capture is opt-in."""

    enabled: bool = False

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DiagnosticsPolicy:
        unknown = sorted(set(data) - {KEY})
        if unknown:
            raise ValueError(f"unknown key: {SECTION}.{unknown[0]}")
        value = data.get(KEY, False)
        if not isinstance(value, bool):
            raise ValueError(f"{SECTION}.{KEY} must be a Boolean")
        return cls(value)

    def payload(self) -> dict[str, object]:
        return {KEY: self.enabled}
