# MultiAgentG — Entorno y pruebas: qué corre dónde

**Estado:** mediciones históricas del 2026-09-18; corrección post-merge del
2026-09-20 al final. Este documento existe porque la pregunta «¿por qué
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
tests/multiagentg      280 passed, 0 skipped            ← nuestro código: verde
tests/ (todo el repo)  441 passed, 79 failed, 140 skipped, 278 errors
```

corresponde a la medición del 2026-09-18 sobre `tests/` entero.)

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
salvedad que conviene saber: **5** pruebas comprueban el corte pasándolo por el
formateador y se saltan si `ruff` no está a mano (contado el 2026-09-18 con
`grep -l "sin ruff no se puede comprobar el corte" tests/multiagentg`: un fichero
`test_git_read`, `test_safety_risk`—). Por eso el comando de abajo pasa `RUFF=` o
mete el venv en el `PATH`. El resto de dependencias opcionales no saltan: se
declaran.

Los **79 fallos** son del árbol heredado y hay que juzgarlos en 3.14 (aquí se
ejecutan con un intérprete que no es el suyo): 27 en `tests/messaging`, 20 en
`tests/contracts/test_import_boundaries.py` —ese escáner usa `ast.parse` y tampoco
puede leer la sintaxis 3.12—, 8+5 en `tests/cli`, etc.

## Las dos capas de CI (y por qué parecía que los tests «se saltaban»)

En GitHub hay **un workflow** de puertas; hasta el 2026-09-23 hubo un segundo workflow, `Autonomous Local Agent` (`.github/workflows/autonomous.yml`), que corría en cada push a `main` o `arena/*`, cada 6 h y a mano (el árbol en 3.14: `mag doctor`, `tests/multiagentg`, `mag bench` y la suite heredada, informativa). Se **retiró entero por decisión del dueño** — sin cron, sin push automático y sin la puerta «validación autónoma»: de siete puertas de merge a **seis** (`AGENTS.md` §2). Sus arreglos históricos siguen contados abajo; los scripts locales `scripts/autonomous_agent*` (tarea programada del PC) no se tocaron:

| Workflow | Cuándo corre | Qué corre |
|---|---|---|
| `CI` (`.github/workflows/tests.yml`) | **pull request, push a main y ejecución manual** | las puertas: prohibición de supresiones, `ruff format --check`, `ruff check`, `ty check`, `pytest` completo y `pytest e2e` (playwright) |

El 2026-09-18 apareció que **ningún run de `Autonomous Local Agent` había terminado nunca** y que los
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
   complete*). Los últimos 50 runs no tenían conclusión. Esa pata solo entraba si
   la variable `SELF_HOSTED_RUNNER` vale `true` (Settings → Secrets and variables →
   Actions → Variables); por defecto corría solo `ubuntu-latest` y el run termina.

3. **El `uv.lock` desactualizado.** Reparados los dos, los cinco jobs de la matriz
   `quality` seguían cayendo en 10–13 s, y ya no por lo que parecía: todos morían en
   el paso **«Fingerprint dependencies»**, que corre `uv export --locked` y sale con
   **código 2** antes de que `ruff`, `ty` o `pytest` lleguen a empezar. La causa es
   volvió a pasar `uv lock`. El lock es un fichero *generado*: **`pyproject.toml` y
   `uv.lock` son dos ficheros, no uno**. El delta, de dos líneas.

Y una cosa del *entorno*, no del repo: los logs y los artefactos de Actions cuelgan de
`productionresultssa*.blob.core.windows.net`, que este sandbox no puede leer (corta el
TLS o da EOF), así que `gh run view --log` y `gh run download` no sirven. Lo que sí se
ve por API son las **anotaciones** del check-run, y por eso el paso de `ty` lleva
`--output-format github`: cada diagnóstico, una anotación con su fichero y su línea.
El gate no cambia —el código de salida es el mismo—, solo deja de ser opaco.

De paso: `mag doctor` ya no va con `|| true` (si el entorno está mal, se ve) y el paso
de la suite heredada limpia `addopts`, porque con `-p no:xdist` y el `-n auto` de
`pyproject` pytest salía con **código 4** («unrecognized arguments») y el paso parecía
hablar de tests cuando hablaba de la línea de órdenes.

**La prueba de que el 3.14 real está verde** es el run
[35331828306](https://github.com/gdesousa-dev/MultiAgentG/actions/runs/35331828306)
(2026-09-18, 5m26s): `Verify env (mag doctor)` ✓, `Run MultiAgentG tests` ✓,
`Run bench (mock)` ✓, `Suite heredada` ✓. El único paso saltado a propósito es el de
MEMORIA, que es de la pata `self-hosted`. Ese run era de `Autonomous Local Agent`, retirado el 2026-09-23: queda como histórico.

La lección se queda escrita: un paso en gris o un `|| true` no son «aquí no hay nada
que ver», son un sitio donde un fallo se esconde. Y un run que no aparece como
`completed` no está validando nada.

## El arreglo del workflow, en `main` desde el 2026-09-18

Nació en `arena/01a0afeb-multiagentg`, se cherry-pickeó con `-x` a
`arena/01a0b3da-multiagentg` y entró en `main` al fusionar el PR #8 (merge
`fe19f6f9`). Mientras no estaba, **todo lo que nacía de `main` lo heredaba roto**:
los mismos tests en gris y el mismo run colgado en cada rama nueva. Son **dos
líneas**:

```diff
-        os: [self-hosted, ubuntu-latest]
+        os: ${{ fromJSON(vars.SELF_HOSTED_RUNNER == 'true' && '["self-hosted", "ubuntu-latest"]' || '["ubuntu-latest"]') }}
-          uv sync --extra dev
+          uv sync --group dev
```

La primera quita el run colgado (la pata del PC solo entra si `SELF_HOSTED_RUNNER`
vale `true`); la segunda, los tests en gris. Comprobado en su momento: el parche aplicaba limpio sobre
el `main` de entonces con `git apply` y el YAML resultante era válido (9 pasos).

Con esas dos líneas el run **termina**, que es justo lo que no hacía nunca: verificado
sobre `main` tras el merge —`validate (ubuntu-latest)` en verde en 4m38s sobre el tip
del PR— y, si aparece algo más, se verá en claro en lugar de quedarse colgado. Y si se quiere el fichero
entero —con los otros dos arreglos: `mag doctor` sin `|| true` y el `addopts` del paso
heredado— está en las dos ramas de sesión.

Las **cuatro** cosas que lo explican entero, todas dentro del
[#8](https://github.com/gdesousa-dev/MultiAgentG/pull/8): el `uv sync --extra dev`
(no es un extra, es un dependency-group), la pata `self-hosted` encolada para siempre,
las cuatro, la última era la que tapaba a las demás: mataba los cinco jobs de la matriz
`quality` en su primer paso, así que durante toda la vida del repo **ni `ruff`, ni `ty`
ni `pytest` habían corrido en GitHub**. Con ellas dentro, la matriz vuelve a ser
información: siete de siete en verde sobre `82970ded`, y los ocho diagnósticos que `ty`
sacó en cuanto pudo correr tienen su arreglo en la misma rama (el de `find_similar_lines`
entró por la receta, con `analisis/C5.json` regenerado).

### La línea de base de `pytest` en CI (medida, no supuesta)

Hasta el 2026-09-18 nadie había visto un resultado completo de `pytest` en este repo:
el `uv.lock` desactualizado mataba el job antes de arrancar. El primero que corrió
(`3m10s`, commit `fa271fe3`) dio **6097 passed, 3 failed, 126 skipped**, y los tres
fallos eran del propio repo, no de la herencia:

- `test_ci_sh_is_tracked_executable`: `scripts/ci.sh` estaba versionado en **100644**,
  sin el bit de ejecución que el test exige.
- `test_ci_sh_suppression_only_does_not_require_uv` y su gemelo en `ci.ps1`: los dos
  `ci.*` tienen su **propia copia** del barrido de supresiones y les faltaban las dos

Las tres cosas están corregidas en la misma rama. La nota de servicio es esta: **el
gate de supresiones vive en tres sitios** (`.github/workflows/tests.yml`,
`scripts/ci.sh`, `scripts/ci.ps1`) y hay que mantenerlos alineados a mano. Los
`126 skipped` son de la suite heredada en el entorno de CI (marcas propias de
mide sobre `tests/multiagentg`.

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
prohíbe y porque en 3.14 sobra. Esto NO implica que lo que pasa aquí pase en CI: las diferencias de
runtime y dependencias también cuentan (véase el fallo SQLite de C9 al final).

## Cómo correr las pruebas en el taller

```bash
# nuestra suite: lo que se toca y se talla (debe estar verde y sin skips)
# RUFF= hace falta: 3 pruebas pasan el corte por el formateador y sin él se saltan.
RUFF=<ruta>/ruff PYTHONPATH=<deps>:src python3 -m pytest tests/multiagentg -o addopts="" -q --noconftest -p no:cacheprovider

# las puertas del CI, con las versiones que fija el lock
ruff format --check .          # 834 ficheros
ruff check .                   # 0 avisos
ty check                       # 0 diagnósticos (necesita las deps del lock a la vista)

En taller Windows, `ty check` a secas marca `fcntl` POSIX de
`tests/multiagentg/test_doctor.py:103-106` (5 diagnostics: el stub de Windows
no tiene `flock`; CI corre en ubuntu y lo ve verde). Puerta local que emula CI,
medida en verde el 2026-09-23: `ty check --python-platform linux`. No se toca
`pyproject.toml`: la config de CI manda y el taller no la debilita.
mag capas --check
```

## El venv del taller, reconstruido (medido el 2026-09-18)

El sandbox se puede reconstruir entre turnos y `/tmp` se va con él (`HANDOFF.md`
§4.8), así que la receta mínima va aquí en vez de descubrirse a pulso:

```bash
python3 -m venv /tmp/venv
/tmp/venv/bin/pip install pytest ruff filelock pydantic pytest-asyncio anyio fastapi httpx
/tmp/venv/bin/pip install "starlette==0.52.1"   # la que fija uv.lock
# pila de C9 (2026-09-20):
/tmp/venv/bin/pip install "tree-sitter==0.26.0" "tree-sitter-language-pack==0.13.0" \
  "grep-ast==0.9.0" "diskcache==5.6.3" "networkx==3.6.1" "numpy==2.3.5" "scipy==1.17.0" "pygments==2.21.0"
# pila de C11 (2026-09-21): el taller NO importa el vendido (es 3.12+), pero
# medir el arranque pide tenerlas (ver MEMORIA 2026-09-21, experimento):
/tmp/venv/bin/pip install litellm libtmux python-json-logger joserfc \
  agent-client-protocol Authlib python-frontmatter tenacity jinja2 Pillow \
  cryptography tree-sitter-bash binaryornot fastmcp "openai>=2,<3"
PATH=/tmp/venv/bin:$PATH PYTHONPATH=/tmp/venv/lib/python3.11/site-packages:src \
  python3 -m pytest tests/multiagentg -o addopts="" -q --noconftest -p no:cacheprovider
```

Qué pasa si falta cada pieza (todo comprobado el 2026-09-18): sin `filelock` y
`pydantic`, cinco módulos de tests no se colectan; sin `anyio`, tampoco
`test_slice1_core`; sin `pytest-asyncio`, la marca `asyncio` es un aviso que el
`filterwarnings` convierte en error; y sin `fastapi`, `test_ui_vendored` se
**salta**, que es peor que fallar porque la puerta dice «sin skips». Con
`starlette` al último (1.6.0) ese mismo test falla por un
`StarletteDeprecationWarning` que el lock no tiene: la versión fijada es
`0.52.1`, y el lock manda.

El `PATH` con el venv no es decoración (o `RUFF=` pointing to it): son **5** las
pruebas del corte que buscan `ruff` y, si no lo ven, se saltan. Con la receta

## El `ruff` del repo: deuda que teníamos nosotros, no del intérprete

Escrito primero mal y corregido el 2026-09-18 con mediciones. El taller tenía
`ruff 0.16.8` (pip) frente al `0.16.7` del lock, y eso daba sospecha de deriva; **no
era eso**: con la versión del lock, `ruff format --check .` marcaba igual dos
daba **20 avisos**, todos en `scripts/autonomous_agent_v2.py` (12 `UP006`, 3 `F401`,
2 `UP035`, 1 `UP045`, 1 `I001`, 1 `F541`). Como CI corre `uv run ruff format --check`
y `uv run ruff check` sin ruta, esos fallos estaban en **cualquier PR**, también en
los de Dependabot — que es una de las razones por las que salieron rojos, junto al
gate de supresiones de `main`.

Arreglado en la rama de sesión: formato aplicado, y los dos `F401` resueltos
quitando lo que no se usa (`Item`, `Run`) en vez de suprimir el aviso. Medido
después, con `0.16.7`: `All checks passed!` y `834 files already formatted`.

Aun así la lección de la deriva vale: para acusar a un fichero de estar mal
formateado, hay que hacerlo **con la versión que fija `uv.lock`**. `pip install
ruff==<lo del lock>` cuesta veinte segundos y evita imputar culpables ajenos. En
pegar las cadenas implícitas, así que un `re.escape("a" "b")` usado para esquivar
el gate de supresiones se deshace al formatear; la receta ahora borra el import
del futuro con un patrón que no nombra la cadena.

Si algún día el taller tiene 3.14, la diferencia entre los dos entornos desaparece y
este documento se reduce a una línea. Mientras no la tenga, aquí queda dicho qué
significa cada número.

## 2026-09-20 — La regresión real de C9, fusionada con CI en rojo

El PR #8 (`c2808bb`) se fusionó con `pytest` y la validación autónoma en rojo.
No eran los nueve fallos históricos de Node/npm ni un desfase de `uv.lock`:
los jobs instalaban bien y fallaban al ejecutar las pruebas. Las 346 pruebas
locales en Python 3.11 no detectaban el defecto del runtime 3.14.

Diagnóstico del PR #9, antes de corregirlo: runs `35536456431` (CI) y
`35536454699` (autónomo), anotaciones de los jobs `106146254905` y
`106146249526`. Ambos muestran `ResourceWarning: unclosed database` y
`PytestUnraisableExceptionWarning` al finalizar conexiones SQLite. El GC las
recogía durante pruebas posteriores (UI, proveedores, otras pruebas del mapa),
por lo que el nombre de la prueba fallida no identificaba al responsable.

Causa: `DiskTagCache` abría `diskcache.Cache` sin ofrecer cierre; sus usuarios
solo creaban instancias. Corrección en la **receta** y el corte regenerado:
`close()` y context manager, cierre explícito de todos los usuarios, y
`recreate()` conserva el adaptador propietario de la conexión. Cuatro pruebas
nuevas verifican la conexión SQLite real: cierre normal, cierre con excepción,
cierre idempotente y recuperación sin perder el dueño; los datos persisten al
reabrir. Las cuatro fallaban antes del arreglo. No se silencian warnings.

Los logs de Azure y la descarga de Python 3.14 siguen inaccesibles por TLS
(P-008). `scripts/pytest_annotations.py` convierte los fallos del JUnit a
anotaciones legibles por la API, sin reemplazar el exit code original de pytest.
Tiene cuatro pruebas propias. CI corre también tras cada merge a `main`, y el
workflow autónomo instala con `uv sync --locked --group dev`.

Medición local actual: **350 passed, 0 skipped** en `tests/multiagentg`;
**132 passed, 109 skipped** al ejecutar juntos `test_installers.py`,
`test_ci_scripts.py` y `test_pytest_annotations.py`. Los 109 saltos corresponden
a Windows/PowerShell no disponibles aquí; no son pruebas de MultiAgentG.
La pila web local requiere también `httpx2` (ya declarado en el proyecto):
con Starlette 1.6 y solo `httpx`, su deprecación hace fallar dos tests de UI.
No debe confundirse esa instalación incompleta con la fuga de CI.

La validación también encontró un fallo intermitente del test de navegador
`test_unavailable_feed_shows_reason_and_clears_it_on_recovery` (job
`106146988047`). El fixture espera a HTTP, pero `ApplicationRuntime.start()`
arranca `CodeService.start()` en segundo plano. El test inyectaba `_accepting
= False` antes de terminar ese arranque; `_start()` podía sobrescribirlo con
`True`, haciendo desaparecer el aviso. Ahora espera a `service.start()` antes
de simular la caída. Se conserva la aserción del aviso, la deshabilitación y
la recuperación; no se añaden sleeps, reintentos ni skips. El workflow temporal
que recuperó el traceback desde el runner se eliminó dentro del mismo PR.
