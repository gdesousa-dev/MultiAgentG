# MultiAgentG — Entorno y pruebas: qué corre dónde

**Estado:** medido el 2026-09-18. Este documento existe porque la pregunta «¿por qué
hay tests que se saltan o que dan error?» tiene una respuesta concreta, y conviene
tenerla escrita en vez de descubrirla cada vez.

El proyecto es **Python 3.14** (`pyproject.toml`, `.python-version`, CI,
`ruff.target-version` y `doctor.MIN_PYTHON` dicen los cinco 3.14, y
`tests/multiagentg/test_doctor.py` lo comprueba). Hay dos entornos que ejecutan
código, y **no ven lo mismo**:

| | CI (GitHub Actions) | Taller (el sandbox donde se talla) |
|---|---|---|
| Intérprete | **3.14** (lo instala `uv` con `.python-version`) | el que traiga la imagen; hoy **3.11** |
| Dependencias | `uv sync --extra dev` (todo el lock: ruff, ty, playwright…) | lo mínimo instalado a mano |

## Lo que se midió en el taller (3.11)

```
tests/multiagentg      259 passed, 0 skipped            ← nuestro código: verde
tests/ (todo el repo)  441 passed, 79 failed, 140 skipped, 278 errors
```

Los **278 errores de colección** no son defectos: son construcción de **3.12/3.14
que un intérprete 3.11 no sabe leer**, y están casi todos en el árbol heredado

| Causa | Ficheros | Qué es |
|---|---:|---|
| Anotación perezosa (PEP 649) evaluada pronto | **250** | `def provider_default(cls) -> ReasoningPolicy:` dentro de la propia clase: en 3.14 la anotación no se evalúa al definir, en 3.11 sí (y falla). También `from __future__ import annotations` quitado a conciencia (§ más abajo) |
| Sintaxis `type X = …` (PEP 695) | **13** | alias de tipo nuevos, que 3.11 no parsea |
| f-string con barra invertida | **1** | permitido desde 3.12 |
| `except A, B:` sin paréntesis (PEP 758) | **1** | permitido desde 3.14 |
| Otras (dependencias opcionales de tests, etc.) | 13 | `discord.py`, `telethon`… |

Los **140 saltados** son por diseño y están condicionados al entorno, no
escondidos: `skipif(os.name == "nt")` / `skipif(sys.platform != "win32")` (locks,
permisos POSIX, DPI de Windows), y `skipif(not DISCORD_AVAILABLE)` cuando la
dependencia opcional no está. **En `tests/multiagentg` no hay ni un skip.**

Los **79 fallos** son del árbol heredado y hay que juzgarlos en 3.14 (aquí se
ejecutan con un intérprete que no es el suyo): 27 en `tests/messaging`, 20 en
`tests/contracts/test_import_boundaries.py` —ese escáner usa `ast.parse` y tampoco
puede leer la sintaxis 3.12—, 8+5 en `tests/cli`, etc.

## La regla para lo que se talla

porque el taller es donde se verifica cada unidad antes de commitearla. En la
práctica son dos cosas, y las dos están comprobadas por tests:

1. **Nada de sintaxis que 3.11 no lea**: ni `type X = …` (PEP 695) ni `except A, B:`
   (PEP 758). Lo segundo choca con el formateador del proyecto, que apunta a 3.14 y
   resuelve conservando el paréntesis con `# fmt: skip` —el mecanismo del propio
   formateador—, así que el fichero queda canónico **y** ejecutable.
   `test_capas.py::test_every_module_parses_with_the_project_python` lo vigila.
2. **Nada de depender de que las anotaciones sean perezosas**: una anotación que
   nombre algo definido más tarde funciona en 3.14 y revienta en 3.11 (es la causa
   verdad (`from x import Y`) en vez de confiar en la pereza.

Y una decisión que va en la misma dirección: **el import del futuro de anotaciones
(`from __future__ import annotations`) no se usa**, porque el CI del repositorio lo
prohíbe y porque en 3.14 sobra. Eso hace que el taller sea más estricto que CI: lo
que pasa aquí pasa allí.

## Cómo correr las pruebas en el taller

```bash
# nuestra suite: lo que se toca y se talla (debe estar verde, sin skips)
PYTHONPATH=<deps>:src python3 -m pytest tests/multiagentg -o addopts="" -q --noconftest -p no:cacheprovider

# las puertas del CI, con las versiones que fija el lock
ruff format --check .          # 820 ficheros
ruff check .                   # 0 avisos
ty check                       # 0 diagnósticos (necesita las deps del lock a la vista)
mag capas --check
```

Si algún día el taller tiene 3.14, la diferencia entre los dos entornos desaparece y
este documento se reduce a una línea. Mientras no la tenga, aquí queda dicho qué
significa cada número.
