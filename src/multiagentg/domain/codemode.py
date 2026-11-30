"""The Code Mode policy: what one `execute` run costs and how big it can be (B-24).

Code Mode runs the JavaScript the model writes, calls the agent's own tools from
inside it and fetches pages through the product's only egress. What is decided
here is the frame, not the action: the size of the code, how long the run may
take and what ONE run costs. What the run may DO is decided where every other
action of the agent is decided —the execution gate (`gate_ejecucion`) and the
rules of `permisos.toml`— and not by any knob of this model.

`CodeModePolicy` decides nothing and touches nothing: `from_dict` reads what a
document declares, `payload` answers what a document would say, and the body
that runs the code (`agent_server/codemode_body`) reads this model instead of
reading `prefs.toml` on its own, the same reason `image_gen` has `domain.imagegen`
and `media.image` has `domain.media`.

Money is declared, never inferred. `cost_per_execution` is what the owner writes
for ONE executed script, and `None` —the default— means "no price declared": the
run is then counted without money, exactly as a brain profile that declares no
price counts its tokens and says so. This repo holds no price table and nothing
here deduces a number from the fact that a script ran.

The caps have ceilings instead of trusting any value: a hand-edited file can
lower a timeout to seconds or raise a size to megabytes, but a negative or
absurd number is refused with the key that is wrong, the same way the knobs of
`automatizaciones` range-check their environment (B-16).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

#: How much code one call accepts by default, and the ceiling of one.
MAX_CODE_BYTES = 64_000
MAX_CODE_BYTES_CEILING = 1_048_576

#: How long one run may take by default (seconds), and its ceiling.
TIMEOUT_S = 60
TIMEOUT_S_CEILING = 900


class CodeModePolicyError(ValueError):
    """A policy that is not a size, a number of seconds or a price."""


@dataclass(frozen=True, slots=True)
class CodeModePolicy:
    """The knobs of `code_mode`, with the defaults a run of code carries.

    `max_code_bytes` is the largest script one call accepts: over it the answer
    says so and nothing runs. `timeout_s` is how long the run may take before it
    is killed and reported, and `cost_per_execution` is what ONE executed script
    costs, or `None` when nobody declared a price.
    """

    max_code_bytes: int = MAX_CODE_BYTES
    timeout_s: int = TIMEOUT_S
    cost_per_execution: float | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "CodeModePolicy":
        """The policy a document declares, with the defaults where it says nothing.

        A missing key takes the default and an unknown key is ignored, as the
        other readers of `prefs.toml` behave. A malformed value is an error that
        names the key and the reason, so a hand-edited file is refused with
        which line is wrong instead of silently keeping half of it.
        """
        if data is None:
            return cls()
        if not isinstance(data, Mapping):
            raise CodeModePolicyError("code_mode debe ser una tabla")
        return cls(
            max_code_bytes=_bytes(data),
            timeout_s=_seconds(data),
            cost_per_execution=_price(data),
        )

    def payload(self) -> dict[str, object]:
        """The policy as it reads back: one entry per knob, `None` for no price."""
        return {
            "max_code_bytes": self.max_code_bytes,
            "timeout_s": self.timeout_s,
            "cost_per_execution": self.cost_per_execution,
        }


def _bytes(data: Mapping, key: str = "max_code_bytes") -> int:
    value = data.get(key, MAX_CODE_BYTES)
    if isinstance(value, bool) or not isinstance(value, int):
        raise CodeModePolicyError(f"code_mode.{key} debe ser un número entero")
    if value <= 0:
        raise CodeModePolicyError(f"code_mode.{key} debe ser mayor que cero")
    if value > MAX_CODE_BYTES_CEILING:
        raise CodeModePolicyError(
            f"code_mode.{key} no puede pasar de {MAX_CODE_BYTES_CEILING}"
        )
    return value


def _seconds(data: Mapping, key: str = "timeout_s") -> int:
    value = data.get(key, TIMEOUT_S)
    if isinstance(value, bool) or not isinstance(value, int):
        raise CodeModePolicyError(f"code_mode.{key} debe ser un número entero")
    if value <= 0:
        raise CodeModePolicyError(f"code_mode.{key} debe ser mayor que cero")
    if value > TIMEOUT_S_CEILING:
        raise CodeModePolicyError(
            f"code_mode.{key} no puede pasar de {TIMEOUT_S_CEILING}"
        )
    return value


def _price(data: Mapping, key: str = "cost_per_execution") -> float | None:
    if key not in data or data[key] is None:
        return None
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise CodeModePolicyError(f"code_mode.{key} debe ser un número")
    if value < 0:
        raise CodeModePolicyError(f"code_mode.{key} no puede ser negativo")
    return float(value)
