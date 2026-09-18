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
| Dependencias | `uv sync --group dev` (todo el lock: ruff, ty, playwright…) | lo mínimo instalado a mano |

## Lo que se midió en el taller (3.11)

```
tests/multiagentg      238 passed, 0 skipped            ← nuestro código: verde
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
dependencia opcional no está. **En `tests/multiagentg` no hay ni un skip**, con una
salvedad que conviene saber: 3 pruebas comprueban el corte pasándolo por el
formateador y se saltan si `ruff` no está en el PATH del taller (por eso el comando de
abajo pasa `RUFF=`). El resto de dependencias opcionales no saltan: se declaran.

Los **79 fallos** son del árbol heredado y hay que juzgarlos en 3.14 (aquí se
ejecutan con un intérprete que no es el suyo): 27 en `tests/messaging`, 20 en
`tests/contracts/test_import_boundaries.py` —ese escáner usa `ast.parse` y tampoco
puede leer la sintaxis 3.12—, 8+5 en `tests/cli`, etc.

## Las dos capas de CI (y por qué parecía que los tests «se saltaban»)

En GitHub hay **dos workflows**, y hacen cosas distintas:

| Workflow | Cuándo corre | Qué corre |
|---|---|---|
| `CI` (`.github/workflows/tests.yml`) | **solo en pull request** | las puertas: prohibición de supresiones, `ruff format --check`, `ruff check`, `ty check`, `pytest` completo y `pytest e2e` (playwright) |
| `Autonomous Local Agent` (`.github/workflows/autonomous.yml`) | en cada push a `main` o `arena/*`, cada 6 h y a mano | el árbol en 3.14: `mag doctor`, `tests/multiagentg`, `mag bench` y la suite heredada (informativa) |

El 2026-09-18 apareció que **ningún run del segundo había terminado nunca** y que los
tests salían *en gris* (saltados). No era pytest: eran dos fallos del propio workflow,
y los dos invisibles.

1. **`uv sync --extra dev`** era el primer paso. `dev` es un *dependency-group*
   (PEP 735), **no** un extra: uv contesta
   `Extra 'dev' is not defined in the 'optional-dependencies' table` y sale con
   **código 2**. Al morir el primer paso, todos los siguientes —tests incluidos—
   salían como saltados. Medido con uv 0.12.16: `--extra dev` → 2, `--group dev` → 0.
2. **La pata `self-hosted`** (el PC) se encolaba siempre. Con el PC apagado, el
   trabajo se quedaba **en cola indefinidamente**: el run no terminaba, el estado
   quedaba colgado y ni se podían leer los logs (*logs will be available when it is
   complete*). Los últimos 50 runs no tenían conclusión. Ahora esa pata entra solo si
   la variable `SELF_HOSTED_RUNNER` vale `true` (Settings → Secrets and variables →
   Actions → Variables); por defecto corre solo `ubuntu-latest` y el run termina.

De paso: `mag doctor` ya no va con `|| true` (si el entorno está mal, se ve) y el paso
de la suite heredada limpia `addopts`, porque con `-p no:xdist` y el `-n auto` de
`pyproject` pytest salía con **código 4** («unrecognized arguments») y el paso parecía
hablar de tests cuando hablaba de la línea de órdenes.

**La prueba de que el 3.14 real está verde** es el run
[35331828306](https://github.com/gdesousarya-lang/MultiAgentG/actions/runs/35331828306)
(2026-09-18, 5m26s): `Verify env (mag doctor)` ✓, `Run MultiAgentG tests` ✓,
`Run bench (mock)` ✓, `Suite heredada` ✓. El único paso saltado a propósito es el de
MEMORIA, que es de la pata `self-hosted`.

La lección se queda escrita: un paso en gris o un `|| true` no son «aquí no hay nada
que ver», son un sitio donde un fallo se esconde. Y un run que no aparece como
`completed` no está validando nada.

## Pendiente: llevar el arreglo a `main`

El arreglo del workflow vive en la rama `arena/01a0afeb-multiagentg`, pero **`main`
sigue con el fichero roto**, y todo lo que nace de ella lo hereda: por eso los mismos
tests en gris y el mismo run colgado reaparecen en ramas nuevas. Son **dos líneas**:

```diff
-        os: [self-hosted, ubuntu-latest]
+        os: ${{ fromJSON(vars.SELF_HOSTED_RUNNER == 'true' && '["self-hosted", "ubuntu-latest"]' || '["ubuntu-latest"]') }}
-          uv sync --extra dev
+          uv sync --group dev
```

La primera quita el run colgado (la pata del PC solo entra si `SELF_HOSTED_RUNNER`
vale `true`); la segunda, los tests en gris. Comprobado: el parche aplica limpio sobre
el `main` de hoy con `git apply` y el YAML resultante es válido (9 pasos).

Con esas dos líneas el run **termina**, que es justo lo que no hacía nunca; si aparece
algo más, se verá en claro en lugar de quedarse colgado. Y si se quiere el fichero
entero —con los otros dos arreglos: `mag doctor` sin `|| true` y el `addopts` del paso
heredado— está en esta rama, en `.github/workflows/autonomous.yml`.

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
# nuestra suite: lo que se toca y se talla (debe estar verde y sin skips)
# RUFF= hace falta: 3 pruebas pasan el corte por el formateador y sin él se saltan.
RUFF=<ruta>/ruff PYTHONPATH=<deps>:src python3 -m pytest tests/multiagentg -o addopts="" -q --noconftest -p no:cacheprovider

# las puertas del CI, con las versiones que fija el lock
ruff format --check .          # 822 ficheros
ruff check .                   # 0 avisos
ty check                       # 0 diagnósticos (necesita las deps del lock a la vista)
mag capas --check
```

Si algún día el taller tiene 3.14, la diferencia entre los dos entornos desaparece y
este documento se reduce a una línea. Mientras no la tenga, aquí queda dicho qué
significa cada número.
