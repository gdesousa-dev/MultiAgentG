"""Puertos del loop post-PR: los pide application, los cumple infrastructure."""

from typing import Protocol


class DiffError(Exception):
    """El diff pedido no se puede calcular (ref inexistente, no es un repo...).

    Lo lanza quien cumple `DiffPort` con un mensaje listo para mostrar: es un
    error del usuario o de su repositorio, no un fallo interno.
    """


class DiffPort(Protocol):
    def diferencias(self, base: str, head: str) -> list[str]:
        """Ficheros que cambió `head` respecto a `base`.

        `base` y `head` vacíos piden los cambios sin commitear. Uno solo de los
        dos es un error (`DiffError`): no hay manera de adivinar la otra punta.
        """
        ...


class CheckPort(Protocol):
    def ejecutar(self, nombre: str, comando: list[str]) -> tuple[bool, str]: ...


class TasksPort(Protocol):
    def pendientes(self, extra: str) -> list[str]: ...
