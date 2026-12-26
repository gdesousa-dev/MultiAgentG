"""Whether an action of a given risk waits for the user's yes.

A policy only answers the question; asking the user and running the action
belong to whoever consults it.
"""

from abc import ABC, abstractmethod

from pydantic import BaseModel, field_validator

from multiagentg.domain.risk.risk import SecurityRisk


class ConfirmationPolicyBase(BaseModel, ABC):
    """What every confirmation policy can be asked."""

    @abstractmethod
    def should_confirm(self, risk: SecurityRisk = SecurityRisk.UNKNOWN) -> bool:
        """True when the user has to approve an action of this risk."""


class AlwaysConfirm(ConfirmationPolicyBase):
    """Every action is asked about."""

    def should_confirm(self, risk: SecurityRisk = SecurityRisk.UNKNOWN) -> bool:
        return True


class NeverConfirm(ConfirmationPolicyBase):
    """No action is asked about."""

    def should_confirm(self, risk: SecurityRisk = SecurityRisk.UNKNOWN) -> bool:
        return False


class ConfirmRisky(ConfirmationPolicyBase):
    """Ask from a level upwards; an unrated action follows its own switch."""

    threshold: SecurityRisk = SecurityRisk.HIGH
    confirm_unknown: bool = True

    @field_validator("threshold")
    @classmethod
    def _threshold_is_on_the_scale(cls, level: SecurityRisk) -> SecurityRisk:
        if level == SecurityRisk.UNKNOWN:
            raise ValueError("the threshold cannot be UNKNOWN: nothing compares to it")
        return level

    def should_confirm(self, risk: SecurityRisk = SecurityRisk.UNKNOWN) -> bool:
        if risk == SecurityRisk.UNKNOWN:
            return self.confirm_unknown
        return risk.is_riskier(self.threshold)
