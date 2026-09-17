"""Shared JSON value vocabulary for wire and persistence boundaries."""

from collections.abc import Mapping, Sequence
from typing import Any, TypeAlias

JsonScalar: TypeAlias = bool | int | float | str | None
JsonValue: TypeAlias = Any
JsonObject: TypeAlias = dict[str, JsonValue]
