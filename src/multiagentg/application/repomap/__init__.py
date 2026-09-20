# Puerta del paquete repomap (nuestra): reexporta el mapa creado de aider,
# el trozo de `special.py` y los puertos propios. Ver NOTICES.md.

"""El mapa del repo: símbolos y PageRank bajo un presupuesto de tokens.

Nació como corte de `aider/repomap.py` (Apache-2.0, commit 5dc9490b) y vive aquí
adaptado: sin `aider.*` a la vista, sin el `tqdm` ni el `Spinner` de su CLI, y
con lo que toca el mundo detrás de tres puertos (`RepoIO`, `TokenCounter`,
`TagCache`) cuyos adaptadores están en `infrastructure/repomap/`. El corte está
declarado en `scripts/tool` (module C9) y se puede rehacer:
`python3 scripts/tool C9`.

Qué aporta al agente: decirle qué hay en un repositorio sin leerlo entero. De
cada fichero saca los símbolos con tree-sitter, construye el grafo
«quién referencia a quién», lo ordena con PageRank personalizado por lo que se
está tocando, y lo dibuja como un árbol recortado al presupuesto de tokens que
se le dé. El resultado es determinista y se cachea en disco, así que la segunda
vez no se vuelve a parsear.
"""

from multiagentg.application.repomap.important import (
    filter_important_files,
    is_important,
)
from multiagentg.application.repomap.repomap import (
    UPDATING_REPO_MAP_MESSAGE,
    RepoMap,
    Tag,
    find_src_files,
    get_scm_fname,
)
from multiagentg.application.repomap.sources import (
    RepoIO,
    TagCache,
    TagCacheError,
    TokenCounter,
)

__all__ = [
    "UPDATING_REPO_MAP_MESSAGE",
    "RepoIO",
    "RepoMap",
    "Tag",
    "TagCache",
    "TagCacheError",
    "TokenCounter",
    "filter_important_files",
    "find_src_files",
    "get_scm_fname",
    "is_important",
]
