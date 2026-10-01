# Entorno y pruebas: qué corre dónde

El proyecto es **Python 3.14** (`pyproject.toml`, `.python-version`, `ruff.target-version`
y `doctor.MIN_PYTHON` lo dicen, y `tests/multiagentg/test_doctor.py` lo comprueba).
Las pruebas y las puertas se ejecutan en dos sitios que no ven lo mismo:

| | CI (runner propio, `docs/RUNNER.md`) | Puesto de trabajo |
|---|---|---|
| SO | Windows x64 | Windows x64 |
| Python | 3.14, instalado por `uv` con `.python-version` | 3.14 con `uv` |
| Dependencias | `uv run --locked` (lock completo) | `uv sync` |
| Puertas | supresiones, `ruff format --check`, `ruff check`, `ty check --python-platform linux`, `pytest`, `canvas` (Node 24.14.1) | las mismas |

## Las siete puertas

```bash
git grep -nE '# type: ignore|# ty: ignore|from __future__ import annotations' -- '*.py' ':(exclude)vendor'   # sin salida
ruff format --check .
ruff check .
ty check --python-platform linux
RUFF=<venv>/Scripts/ruff.exe PYTHONPATH=src python -m pytest tests/multiagentg tests/scripts \
    -o addopts="" -q --noconftest -p no:cacheprovider
mag capas --check      # R1..R6, no es una puerta de CI pero se comprueba siempre
cd vendor/agent-canvas && npm ci && npm run typecheck && npx vitest run   # puerta `canvas`, Node 24.14.1
uv run --locked python scripts/auditar_dependencias.py   # puerta `dependencias` (pip-audit y npm audit)
```

- **Supresiones.** Están prohibidos `# type: ignore`, `# ty: ignore` y
  `from __future__ import annotations`. La regla se aplica a todo el `.py`
  del repo salvo `vendor/` (código de terceros que se versiona tal cual). Los
  literales baneados tampoco van en comentarios ni en cadenas: `ty` lee los
  de supresión y el formateador vuelve a pegar cadenas partidas.
- **`ty` y la plataforma.** Se mide con `--python-platform linux`, que es la
  plataforma del producto. El chequeo nativo de Windows marcaba 5 `fcntl` POSIX
  de `tests/multiagentg/test_doctor.py`; desde el 2026-09-30 esos tests ya no
  importan `fcntl` (la otra instancia es un proceso aparte), sin medir aún en
  Windows.
- **`ruff`.** Para acusar a un fichero de estar mal formateado hay que usar la
  versión que fija `uv.lock`; con otra el resultado no es comparable.
- **Lock.** `pyproject.toml` y `uv.lock` son dos ficheros: cambiar dependencias
  sin regenerar el lock hace fallar `uv run --locked`. Regenerarlo exige Python
  3.14 real. `uv lock --check` lo comprueba sin tocar el entorno.

## Qué se salta y por qué

En un entorno completo la suite propia da **0 saltos** (medido el 2026-09-30 en
Linux: 1140 pasados), igual con el comando de `AGENTS.md` §4 que con `pytest` y
la config de `pyproject.toml`. Es la norma: un test que depende de la
plataforma se escribe para las dos y uno que necesita el servidor vendido corre
en un proceso aparte con `vendor/` en la ruta (ver `HANDOFF.md` §4, trampa 18).

Los únicos saltos que quedan son guardas por una herramienta que no está en
`PATH`; si aparecen, falta la herramienta en el entorno:

- Sin `RUFF` (o `ruff` en `PATH`), las pruebas que pasan un corte por el
  formateador.
- Sin `sh` (Git for Windows), las pruebas de `scripts/ci.sh`.
- Sin `pwsh` (PowerShell 7), las pruebas de los `.ps1` y la de la caché de
  PowerShell. En Linux se instala desde el repositorio apt de Microsoft.
- Sin `git`, la del diff de la ronda post-PR; sin `tmux` fuera de Windows, las
  de conversación del agente con el servidor vendido.
- Sin permiso para crear symlinks en Windows no salta nada: la prueba usa un
  junction.

## Cosas que confunden

- **`tests/__init__.py` es estructural.** Sin él, pytest resuelve
  `tests/multiagentg` como un paquete de primer nivel `multiagentg` que eclipsa a
  `src/multiagentg` (errores de colección). No se borra.
- **Los tests del CLI ejecutan el módulo** (`test_cli.py` corre
  `python -m multiagentg.presentation.cli` y exige salida no vacía).
- **Gramáticas del mapa del repo.** `tree-sitter-language-pack==0.13.0` va fijado
  porque trae las gramáticas dentro del wheel; desde la 1.x las descarga en
  runtime y el mapa tiene que funcionar sin red. Los fragmentos que verifican el
  mapa viven como fixture en `tests/fixtures/grammars/`.
- **Un job con 0 pasos y fallo en segundos** no es un fallo del workflow: es un
  job que GitHub no arrancó (facturación, P-012). Se comprueba en las
  anotaciones del check-run
  (`gh api repos/<o>/<r>/check-runs/<id>/annotations`); los logs de Actions
  cuelgan de un bucket que a veces no se puede leer, y lo único que se ve por
  API son las anotaciones. Por eso `ty` corre con `--output-format github`: cada
  diagnóstico sale como anotación con su fichero y su línea.
- **Un paso en gris o un `|| true` no son «aquí no hay nada que ver»**: son un
  sitio donde un fallo se esconde.
