"""Puertos del loop post-PR: los pide application, los cumple infrastructure."""

from typing import Protocol


class DiffPort(Protocol):
    def diferencias(self, base: str, head: str) -> list[str]: ...


class CheckPort(Protocol):
    def ejecutar(self, nombre: str, comando: list[str]) -> tuple[bool, str]: ...


class TasksPort(Protocol):
    def pendientes(self, extra: str) -> list[str]: ...
