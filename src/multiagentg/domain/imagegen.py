"""The image generation policy: the experimental flag, the provider, the edit
references and what one image costs (B-29).

An image generation is an action the product performs in the user's name and
pays for: it goes out to a third party, it writes a file on disk, and it costs
something every time it happens. Those are four decisions —on or off, which
provider, how many edit references, at what price— and this model is those
four knobs as pure data, with the defaults a new experimental surface must
carry: OFF.

`ImageGenPolicy` decides nothing and touches nothing: `from_dict` reads what a
document declares, `payload` answers what a document would say, and every other
module —the provider registry, the pipeline, the accounting— reads this model
instead of reading `prefs.toml` on its own, so a knob keeps one meaning in every
place that applies it (the same reason `media.image` has its own model,
`domain.media`).

Money is declared, never inferred. `cost_per_image` is what the user writes for
ONE image of the chosen provider, and `None` —the default— means "no price
declared": a generation is then counted without money, exactly as a brain
profile that declares no price counts its tokens and says so. This repo holds
no price table and a provider's name says nothing about what it charges today,
so a number nobody wrote is not written here either.

The provider's own name is not the policy's: a policy names a provider, and
`infrastructure.web.imagegen` says what that name answers, where, and which
secret carries its key. The closed list of providers ships EMPTY: the product
has no approved image service, so a policy cannot name one yet and the tool
that would use it is not registered without the flag.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

#: Edit references one generation accepts by default, and the ceiling of one.
MAX_REFERENCES = 4


class ImageGenPolicyError(ValueError):
    """A policy that is not a flag, a provider name, a count or a number."""


@dataclass(frozen=True, slots=True)
class ImageProvider:
    """One provider of image generations: where it answers and which secret is
    its key.

    `endpoint` is the address a generation goes to, validated like every other
    outgoing destination of the product (`brain_health.destinos`, P-055, P-117).
    `secret_name` is the name of the credential in the protected store and in
    the environment: a key is never written in `prefs.toml`, and this is the
    only place the product learns which name to look for.
    """

    name: str
    label: str
    endpoint: str
    secret_name: str


@dataclass(frozen=True, slots=True)
class ImageGenPolicy:
    """The knobs of `image_gen`, with the defaults an experimental surface has.

    `enabled` is the experimental flag and it is the off switch: with it false
    nothing is asked of anyone and the tool is not even registered.
    `provider` names the provider a generation goes to ("" names none, which is
    the default: no provider is approved yet). `max_references` is how many edit
    references one generation may carry. `cost_per_image` is what ONE image of
    that provider costs, or `None` when nobody declared a price.
    """

    enabled: bool = False
    provider: str = ""
    max_references: int = MAX_REFERENCES
    cost_per_image: float | None = None

    @classmethod
    def from_dict(cls, data: Any) -> "ImageGenPolicy":
        """The policy a document declares, with the defaults where it says nothing.

        A missing key takes the default and an unknown key is ignored, as the
        other readers of `prefs.toml` behave. A malformed value is an error that
        names the key and the reason, so a hand-edited file is refused with
        which line is wrong instead of silently keeping half of it.
        """
        if data is None:
            return cls()
        if not isinstance(data, Mapping):
            raise ImageGenPolicyError("image_gen debe ser una tabla")
        return cls(
            enabled=_flag(data),
            provider=_name(data),
            max_references=_count(data),
            cost_per_image=_price(data),
        )

    def payload(self) -> dict[str, object]:
        """The policy as it reads back: one entry per knob, `None` for no price."""
        return {
            "enabled": self.enabled,
            "provider": self.provider,
            "max_references": self.max_references,
            "cost_per_image": self.cost_per_image,
        }


def _flag(data: Mapping, key: str = "enabled") -> bool:
    value = data.get(key, False)
    if not isinstance(value, bool):
        raise ImageGenPolicyError(f"image_gen.{key} debe ser true o false")
    return value


def _name(data: Mapping, key: str = "provider") -> str:
    value = data.get(key, "")
    if not isinstance(value, str):
        raise ImageGenPolicyError(f"image_gen.{key} debe ser un nombre de proveedor")
    return value.strip().lower()


def _count(data: Mapping, key: str = "max_references") -> int:
    value = data.get(key, MAX_REFERENCES)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ImageGenPolicyError(f"image_gen.{key} debe ser un número entero")
    if value < 0:
        raise ImageGenPolicyError(f"image_gen.{key} no puede ser negativo")
    return value


def _price(data: Mapping, key: str = "cost_per_image") -> float | None:
    if key not in data or data[key] is None:
        return None
    value = data[key]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ImageGenPolicyError(f"image_gen.{key} debe ser un número")
    if value < 0:
        raise ImageGenPolicyError(f"image_gen.{key} no puede ser negativo")
    return float(value)
