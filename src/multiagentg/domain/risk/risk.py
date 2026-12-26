"""The scale an action's risk is measured on.

A level is a string, so it travels as its name, but it is ordered by how much
harm it stands for and never by the alphabet. `UNKNOWN` is not a place on that
scale: asking whether it is above or below anything is a programming error.
"""

from enum import StrEnum


class SecurityRisk(StrEnum):
    """How much harm an action can do."""

    UNKNOWN = "UNKNOWN"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"

    @property
    def description(self) -> str:
        """One sentence saying what the level means."""
        return _MEANINGS[self]

    def is_riskier(self, other: SecurityRisk, reflexive: bool = True) -> bool:
        """Whether this level reaches `other`; with `reflexive`, equal counts."""
        distance = _height(self) - _height(other)
        return distance > 0 or (reflexive and distance == 0)

    def __lt__(self, other: str) -> bool:
        if isinstance(other, SecurityRisk):
            return _height(self) < _height(other)
        return super().__lt__(other)

    def __le__(self, other: str) -> bool:
        if isinstance(other, SecurityRisk):
            return _height(self) <= _height(other)
        return super().__le__(other)

    def __gt__(self, other: str) -> bool:
        if isinstance(other, SecurityRisk):
            return _height(self) > _height(other)
        return super().__gt__(other)

    def __ge__(self, other: str) -> bool:
        if isinstance(other, SecurityRisk):
            return _height(self) >= _height(other)
        return super().__ge__(other)


_MEANINGS = {
    SecurityRisk.UNKNOWN: "The risk of this action could not be determined.",
    SecurityRisk.LOW: "Low risk: the action only looks and changes nothing.",
    SecurityRisk.MEDIUM: "Moderate risk: the action changes things that can be put back.",
    SecurityRisk.HIGH: "High risk: the action can destroy data or reach far outside.",
}

#: From the least to the most harmful. `UNKNOWN` is left out on purpose.
_LADDER = (SecurityRisk.LOW, SecurityRisk.MEDIUM, SecurityRisk.HIGH)


def _height(level: SecurityRisk) -> int:
    if level not in _LADDER:
        raise ValueError(f"{level} has no place on the risk scale")
    return _LADDER.index(level)
