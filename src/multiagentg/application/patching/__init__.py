"""Parches de texto aplicados sin dejar nada a medias.

Este paquete es la puerta: ata el motor de `patch.py` al disco con las rutas
cerradas.

Tres piezas:

- `patch.py`: el motor de `apply_patch` (el formato de la guía de GPT-5.1 de
  OpenAI). Parsea el texto, calcula **todo** el cambio y solo después escribe:
  un parche imposible no deja un fichero a medio hacer. El I/O entra por
  parámetro, así que el mismo motor sirve en memoria (para probarlo) y en disco.
- `disk.py`: los ficheros del directorio de trabajo — ni rutas absolutas ni `..` que
  se salgan de él —, con todos los cambios hechos o ninguno, también si el disco
  falla a medias. `apply_patch(texto, workspace)` ata el motor a él.
- `replace.py`: el motor de bloques SEARCH/REPLACE que el modelo escribe mal.
  Tolera el contexto mal copiado por dos vías: la indentación que el modelo
  recorta de más, y los `...` con los que elide lo que no cambia. Aquí se
  reexporta su parser y su mejor pista cuando no encuentra el bloque, y se añade
  `apply_search_replace`, que es la puerta: texto entra, texto sale.

Qué aporta al agente: editar ficheros como se edita un diff —añadir, quitar,
cambiar y mover— con el detalle de que, si el parche no cuadra con el fichero, no
se escribe nada.

    from multiagentg.application.patching import apply_patch

    mensaje, fuzz, commit = apply_patch(texto, "/ruta/al/taller")
"""

from pathlib import Path

from multiagentg.application.patching.disk import Workspace
from multiagentg.application.patching.patch import (
    ActionType,
    Commit,
    DiffError,
    FileChange,
    Patch,
    identify_files_needed,
    patch_paths,
    process_patch,
    text_to_patch,
)
from multiagentg.application.patching.replace import (
    DEFAULT_FENCE,
    find_original_update_blocks,
    find_similar_lines,
    replace_most_similar_chunk,
    strip_quoted_wrapping,
)

__all__ = [
    "DEFAULT_FENCE",
    "ActionType",
    "Commit",
    "DiffError",
    "FileChange",
    "Patch",
    "apply_patch",
    "apply_search_replace",
    "find_original_update_blocks",
    "find_similar_lines",
    "identify_files_needed",
    "patch_paths",
    "process_patch",
    "replace_most_similar_chunk",
    "strip_quoted_wrapping",
    "text_to_patch",
]


def apply_patch(text: str, workspace: str | Path) -> tuple[str, int, Commit]:
    """Apply `text` inside `workspace`: (message, fuzz, commit).

    `fuzz` adds up what had to be forgiven to place the hunks (0 is exact). A patch
    that is not valid, or that the disk does not let finish, raises `DiffError`
    and the folder stays as it was: the engine computes the whole change first,
    and `disk.py` undoes what it had done.
    """
    disk = Workspace(workspace)

    def later(*_: str) -> None:
        """The commit is applied as a whole, once it is known to be good."""

    message, fuzz, commit = process_patch(text, disk.read, later, later)
    disk.apply(commit)
    return message, fuzz, commit


def apply_search_replace(
    content: str,
    search: str,
    replace: str,
    *,
    fname: str | None = None,
    fence: tuple[str, str] = DEFAULT_FENCE,
) -> str | None:
    """Aplica un bloque SEARCH/REPLACE sobre `content`; None si no lo encuentra.

    Es la puerta del motor difuso, y es **de texto**: recibe el contenido del
    fichero y devuelve el contenido nuevo, sin tocar el disco — quien escribe es
    `apply_patch` (o el llamante). Tres caminos, en este orden:

    1. `search` vacío: se pega `replace` al final (crear o ampliar un fichero).
    2. coincidencia literal o con la indentación que el modelo recortó.
    3. `...` en el bloque, para lo que el modelo elidió.

    Si ninguno cuadra devuelve `None`, nunca un fichero a medias: lo que no se
    encuentra, no se escribe.
    """
    wanted = strip_quoted_wrapping(search, fname, fence)
    wording = strip_quoted_wrapping(replace, fname, fence)
    if wanted.strip():
        return replace_most_similar_chunk(content, wanted, wording)
    # Nothing to look for: the new text goes right after what is there.
    return content + wording
