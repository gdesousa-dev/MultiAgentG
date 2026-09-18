"""Shared JSON value vocabulary for wire and persistence boundaries."""

from typing import Any, TypeAlias

JsonScalar: TypeAlias = bool | int | float | str | None
JsonValue: TypeAlias = Any
JsonObject: TypeAlias = dict[str, JsonValue]
