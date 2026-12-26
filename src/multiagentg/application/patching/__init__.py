"""Parches de texto aplicados sin dejar nada a medias.

Este paquete es la puerta: ata el motor de `patch.py` al disco con las rutas
cerradas.

Dos piezas:

- `patch.py`: el motor de `apply_patch` (el formato de la guía de GPT-5.1 de
  OpenAI). Parsea el texto, calcula **todo** el cambio y solo después escribe:
  un parche imposible no deja un fichero a medio hacer. El I/O entra por
  parámetro, así que el mismo motor sirve en memoria (para probarlo) y en disco.
- esto de aquí: `apply_patch(texto, workspace)`, que ata ese motor a un
  directorio de trabajo — ni rutas absolutas ni `..` que se salgan del taller. Los
  nombres del motor se reexportan.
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


def _resolve_within(workspace: Path, path: str) -> Path:
    """Resolve `path` inside the workspace; outside of it there is no path.

    An absolute path is not relative to the workspace, and a relative one with
    `..` may leave it even if it starts well. Links are resolved before deciding.
    """
    candidate = (workspace / path) if not path.startswith("/") else Path(path)
    candidate = candidate.resolve()
    if not candidate.is_relative_to(workspace):
        raise DiffError("Absolute or escaping paths are not allowed")
    return candidate


def apply_patch(text: str, workspace: str | Path) -> tuple[str, int, Commit]:
    """Aplica `text` dentro de `workspace`: devuelve (mensaje, fuzz, commit).

    `fuzz` son las líneas de contexto que hubo que cuadrar sin ser exactas (0 es
    exacto). Si el parche no es válido lanza `DiffError` y no ha escrito nada: el
    motor calcula el cambio entero antes de tocar el disco.
    """
    root = Path(workspace).resolve()
    #: What the engine asks for, held back until the whole patch is accepted:
    #: (path, new content), or (path, None) for a removal.
    pending: list[tuple[str, str | None]] = []

    def open_file(path: str) -> str:
        return _resolve_within(root, path).read_text(encoding="utf-8")

    def write_file(path: str, content: str) -> None:
        _resolve_within(root, path)
        pending.append((path, content))

    def remove_file(path: str) -> None:
        _resolve_within(root, path)
        pending.append((path, None))

    message, fuzz, commit = process_patch(text, open_file, write_file, remove_file)

    for path, content in pending:
        target = _resolve_within(root, path)
        if content is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            continue
        moved_to = commit.changes[path].move_path
        if moved_to and target.samefile(_resolve_within(root, moved_to)):
            # Both names are one file (they differ only in case, or through a
            # link): removing the source would remove what was just written.
            target.replace(root / moved_to)
        else:
            target.unlink()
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
    before_text = strip_quoted_wrapping(search, fname, fence)
    after_text = strip_quoted_wrapping(replace, fname, fence)

    if not before_text.strip():
        return content + after_text

    return replace_most_similar_chunk(content, before_text, after_text)
