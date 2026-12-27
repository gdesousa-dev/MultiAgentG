"""Names for the shapes that decoded JSON takes."""

from typing import Any, TypeAlias

JsonValue: TypeAlias = Any
JsonObject: TypeAlias = dict[str, JsonValue]
JsonScalar: TypeAlias = bool | int | float | str | None
