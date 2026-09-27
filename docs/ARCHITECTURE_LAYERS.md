# MultiAgentG — Arquitectura por capas

**Estado:** en vigor desde 2026-09-18. Se aplicó **mientras** se tallaba el código
en su capa (ver §4). El código que ya
que hubiera capas, se mudó a `infrastructure/git/` sin volver a cortarlo.

Este documento manda sobre el código. Si el código y esto no coinciden, el que
está mal es el código — y `mag capas` lo dice.

---

## 1. Las cuatro capas

```
┌────────────────────────────────────────────────────────────────────────┐
│  PRESENTATION   lo que ve el usuario                                   │
│  presentation/  cli.py · ui/                                           │
├────────────────────────────────────────────────────────────────────────┤
│  INFRASTRUCTURE el mundo exterior: disco, procesos, red                │
│  infrastructure/ api/ · store/ · runner/ · git/ · installer/ · doctor  │
├────────────────────────────────────────────────────────────────────────┤
│  APPLICATION    casos de uso: orquestan y deciden                      │
│  application/   bench/ · ladder/ · patching/ · loops/ · confirmation   │
├────────────────────────────────────────────────────────────────────────┤
│  DOMAIN         modelos, contratos y reglas puras                      │
│  domain/        models · harness · failures · json_types · risk/       │
└────────────────────────────────────────────────────────────────────────┘
```

### La regla (una sola, y se comprueba)

> **Las dependencias apuntan hacia abajo.**
> Un módulo puede importar de su propia capa o de una inferior. Nunca de una
> superior. La profundidad es: `domain` (0) < `application` (1) <
> `infrastructure` (2) < `presentation` (3).

Seis reglas cortas que salen de esa. Todas se comprueban sobre el AST:

| | Regla | Por qué |
|---|---|---|
| **R1** | Todo módulo de `src/multiagentg/` está en una capa declarada (o es tooling, declarado) | un módulo sin capa es un módulo sin sitio: nadie sabe qué puede importar |
| **R2** | Ningún import sube de capa | es lo que hace que las capas sean capas y no cajones |
| **R4** | `domain` y `application` no importan el mundo exterior | es la regla del hexágono, en corto: el núcleo recibe el borde por un puerto. Lo que convierte "esto es dominio" en algo que se puede probar sin levantar nada |
| **R6** | Los puertos declarados existen y su adaptador los cumple | un inventario que no se comprueba se convierte en una mentira con formato de tabla |

### ¿Y hexagonal?

Es la pregunta razonable, y la respuesta está en las reglas de arriba, no en un
`ports/` y un `adapters/` por todas partes.

Hexagonal, despojado del vocabulario, es **una** regla: el núcleo no conoce el
mundo exterior. **R4 la comprueba**, y hoy `domain` y `application` no importan ni
`subprocess`, ni `socket`, ni `sqlite3`, ni `httpx`, ni `fastapi`, ni `uvicorn`, ni
`filelock`: cero. Todo lo que toca el sistema está en `infrastructure` (15 imports)
y `presentation` (1). Es hexagonal en lo que importa, con nombres de capas.

Lo que hexagonal **sí** añade, y aquí está adoptado:

- **Los puertos viven junto a quien los consume**, no en una carpeta común. Un
  puerto es un `Protocol` en el paquete que lo necesita (`CodeStore` en
  `domain/harness.py`; `UISource` en `infrastructure/api/server.py`).
- **El adaptador vive en `infrastructure`** (o en `presentation`, si es la
  interfaz). `SqliteStore` implementa `CodeStore`; `presentation/ui` implementa
  `UISource`.
- **Los puertos los puede pedir también `application`**, y entonces su adaptador
  cae en `infrastructure`: `RepoIO`, `TokenCounter` y `TagCache` viven en
  `application/repomap/sources.py` y los adaptadores (`DiskRepoIO`,
  `DiskTagCache`) en `infrastructure/repomap/`. Es la dirección correcta del
  hexágono —el borde depende del núcleo, no al revés— y R6 los vigila igual.
- **Un puerto entra en `PORTS` cuando tiene adaptador**, no antes. Declararlo sin
  implementación es una interfaz de adorno, y este repositorio prefiere no tener
  interfaces a tenerlas vacías. `mag capas --puertos` enseña el inventario y R6 lo
  comprueba (método a método: son `Protocol`, y Python no diría nada si el
  adaptador se dejara uno).

Lo que hexagonal **no** resuelve, y por eso no se migra a su estructura formal:
las dependencias **horizontales**. Da igual cómo llames a las carpetas si
`infrastructure/api` puede llamar a `infrastructure/store` y `presentation/cli`
puede llamar a las dos: a un millón de líneas eso es una malla, con o sin
hexágonos. De eso van R5 (§3) y el grafo de componentes.

congelado, y se retira en la fase 5 (ver `plans/PLAN_CAPAS.md`).

### Por qué se comprueba con un test y no con buena voluntad

Una arquitectura por capas que no se verifica se convierte en un dibujo. `R2` es
la que se rompe sola: basta un `from multiagentg.presentation.ui import ...` en el
servidor para que la capa deje de existir sin que nadie se entere.

`tests/multiagentg/test_capas.py` recorre el AST de cada módulo y falla si un
import sube. Y `mag capas` enseña el mapa y las violaciones:

```bash
uv run mag capas            # mapa real: capa, paquete, ficheros, y qué importa cada una
uv run mag capas --check    # exit 1 si algo sube de capa (esto es lo que corre CI)
```

---

## 2. Mapa real (lo que hay hoy)

| Capa | Paquete | Ficheros | Componentes | Importa de |
|---|---|---:|---|---|
| **domain** | `src/multiagentg/domain/` | 12 | `models` (Session, Run, Item, Prompt), `harness` (contratos), `failures` (FailureKind), `json_types`, `risk` (escala y políticas de confirmación, C6), `commands` (clasificar comandos de shell sin ejecutarlos, C7) | nada del proyecto |
| **application** | `src/multiagentg/application/` | 19 | `bench` (medir), `ladder` (health + ranking + failover), `patching` (C4 + C5: aplicar parches y reemplazo difuso), `loops` (C8: detector de bucles, con su puerto `EventLog`), `repomap` (C9: mapa del repo, con sus puertos `RepoIO`, `TokenCounter` y `TagCache`), `confirmation` (la puerta que pregunta antes de tocar) | domain |
| **presentation** | `src/multiagentg/presentation/` | 3 | `cli` (la superficie `mag`), `ui` (dónde está el build de Agent Canvas) | application, infrastructure, tooling |

la tabla que no envejece es la que imprime el comando. `installer` está en
`infrastructure/` y no en `application/` como decía el plan de fase 1: lanza
procesos (`uv`, `pip`) y comprueba el entorno con `doctor`, y eso es hablar con
el mundo, no decidir.

### Qué significa cada capa, en la práctica

- **domain** no toca disco, ni red, ni procesos, ni reloj. Si un módulo del
  dominio necesita saber la hora, le llega como parámetro. Es lo único que puede
  decirse "puro" sin matices.
- **application** decide y orquesta; pide el trabajo sucio a infraestructura.
  El failover (`ladder`) elige a quién cambiar y con qué banda: no abre sockets.
- **infrastructure** habla con el mundo: abre procesos, escribe en SQLite, sirve
  HTTP, ejecuta `git`. Es la única capa que se puede mockear con sentido.
- **presentation** traduce entre el usuario y las capas de abajo. No contiene
  reglas de negocio.

---

## 3. Fuera de las capas (y por qué)

| Fuera | Qué es | Regla |
|---|---|---|

### Dentro de una capa: componentes y cruces

Una capa **no es una unidad**: dentro hay componentes (un paquete, o un módulo
suelto: `infrastructure.git`, `infrastructure.doctor`, `domain.models`). Lo que
pasa entre ellos es la parte que en un proyecto grande se enreda sola, así que se
mira en vez de prohibirse:

```bash
uv run mag capas --grafo    # cada componente, con quién habla y quién lo usa
```

Hoy hay **9 cruces dentro de una misma capa**, y ninguno es un problema:

| Cruce | Qué es |
|---|---|
| `domain.harness` → `domain.models`, `domain.json_types` | el dominio usa sus propios modelos: es un grafo, no un cajón |
| `domain.commands` → `domain.risk` | clasificar un comando usa la escala; la flecha va en un sentido (C7) |
| `domain.models` → `domain.json_types` | un tipo compartido |
| `infrastructure.installer` → `infrastructure.doctor` | instalar y verificar el entorno son la misma preocupación; la flecha va en un sentido |
| `infrastructure.agent_server` → `infrastructure.api` | el montaje pide la auth nuestra; no abre otra pila HTTP (C11) |
| `presentation.cli` → `presentation.ui` | el CLI arma el servidor con la interfaz: es la raíz de composición |

Prohibirlos («ningún paquete habla con su hermano») suena ordenado y es ruido: un
dominio *es* un conjunto de módulos que se usan entre sí, y el CLI tiene que armar
las piezas de su capa. **Lo que sí rompe un proyecto es un ciclo**: dos
componentes que se necesitan mutuamente no se pueden entender, ni probar, ni
sustituir por separado. Eso es R5, y se comprueba con un recorrido del grafo
(`mag capas --check` sale con 1 y dice el camino completo del ciclo).

Un ejemplo de lo que sí conviene arreglar, y se arregló: `infrastructure.api`
importaba `infrastructure.store.sqlite.SqliteStore` —un hermano— solo para el
tipo del parámetro. El puerto **ya existía** en el dominio (`CodeStore`), así que
el servidor ahora pide el puerto: menos acoplamiento, y se puede probar con un
almacén falso sin levantar sqlite.

---



|---|---|---|---|
| C2 | leer git: estado, diff, commits | infrastructure | `infrastructure/git/` |
| C3 | clonar con caché y lock | infrastructure | `infrastructure/git/` |
| C4 | `apply_patch`: aplicar parches de texto | application | `application/patching/` |
| C6 | riesgo ordenable y políticas | domain | `domain/risk/` |
| C7 | clasificar un comando de shell sin ejecutarlo | domain | `domain/commands/` |
| C8 | detectar bucles | application | `application/loops/` |
| C9 | mapa del repositorio (símbolos + PageRank) | application | `application/repomap/` |
| C11 | cablear el agent-server vendido | infrastructure | `infrastructure/agent_server/` |

Por qué así:

- `C6` y `C7` son **dominio** porque son reglas puras: ordenar un riesgo y
  clasificar un comando no abren nada. Que luego la puerta (`CodePrompt`) decida
  con ellas es aplicación.
- `C4` y `C5` son **aplicación**: son casos de uso (editar) que trabajan sobre
  texto; la escritura en disco la hace infraestructura cuando llegue el momento.
- `C2`, `C3` y `C11` son **infraestructura**: ejecutan procesos, hablan con
  GitHub y sirven HTTP.

la capa **más baja que pueda albergarlo entero** y se anota en su ficha; si al
especulación.

---

## 5. Cómo se comprueba

```bash
uv run mag capas             # mapa + violaciones (humano)
uv run mag capas --grafo     # el grafo horizontal: componentes y sus cruces
uv run mag capas --puertos   # inventario de puertos y adaptadores
uv run mag capas --check     # exit 1 si se rompe algo (esto es lo que corre CI)
uv run pytest tests/multiagentg/test_capas.py -q     # lo mismo, en la suite
```

El test comprueba, sobre el AST de cada fichero (el checker no importa el
producto: lo lee):

1. que todo módulo pertenece a una capa declarada (R1),
2. que ningún import sube de capa (R2),
3. que solo `presentation` importa `tooling` (R3),
4. que `domain` y `application` no importan el borde (R4),
5. que el grafo de componentes no tiene ciclos (R5) — con un test que **fabrica**
   un ciclo en un árbol de mentira y comprueba que se ve, porque una regla que
   solo puede estar en verde no se sabe si funciona,
6. que cada puerto declarado tiene su adaptador y no le falta ningún método (R6),
8. que todo el paquete parsea con el Python del proyecto (nada de sintaxis de una
   versión futura: ver el aviso de abajo).

No comprueba estilo de imports ni nombres: eso es de `ruff`.

> **La versión, decidida y comprobada.** El proyecto es **Python 3.14**: lo dicen
> `requires-python`, `.python-version`, CI, el `target-version` de ruff y
> `doctor.MIN_PYTHON`, y `tests/multiagentg/test_doctor.py` comprueba que los cinco
> digan lo mismo. Antes no lo decían —el doctor decía 3.12 mientras el resto decía
> 3.14—, y eso no lo delataba nada hasta correr `mag doctor` en un intérprete
> intermedio.
>
> Los números de qué corre en cada entorno (y por qué el árbol heredado no se
> puede ni leer en 3.11): `docs/ENTORNO-Y-PRUEBAS.md`.
>
> por gusto: el taller donde se corta y se verifica cada unidad corre en un
> intérprete antiguo, así que lo cortado tiene que poder importarse y probarse ahí
> mismo. En la práctica son dos cosas: nada de `type X = …` / `def f[T]` (PEP 695)
> y nada de `except A, B:` (PEP 758). Donde el formateador de 3.14 querría reescribir
> un `except (A, B):`, el taller conserva el paréntesis y añade `# fmt: skip` —el
> mecanismo del propio formateador para respetar una línea—, así que el fichero
> queda canónico para CI **y** ejecutable en el taller. Eso lo hace `polish()` en

---

## 6. Lo que se movió para llegar aquí

| Antes | Ahora | Por qué |
|---|---|---|
| `multiagentg/core/` | `multiagentg/domain/` | son modelos y contratos puros; "core" no dice nada |
| `multiagentg/bench/`, `ladder/` | `multiagentg/application/` | son casos de uso, no dominio ni infraestructura |
| `multiagentg/installer/` | `multiagentg/infrastructure/installer/` | el plan lo ponía en application, pero ejecuta `uv`/`pip` y depende de `doctor`: es mundo exterior |
| `multiagentg/api/`, `store/`, `runner/` | `multiagentg/infrastructure/` | hablan con el mundo (HTTP, SQLite, procesos) |
| `multiagentg/doctor.py` | `multiagentg/infrastructure/doctor.py` | diagnostica el entorno: sockets, PATH, locks |
| `multiagentg/ui/` | `multiagentg/presentation/ui/` | resuelve dónde está el build de la interfaz |
| `multiagentg/cli.py` | `multiagentg/presentation/cli.py` | es la puerta de entrada (`mag`) |

**El caso que obligó a invertir una dependencia.** El servidor
(`infrastructure/api`) montaba la interfaz importando `multiagentg.ui`, que ahora
es presentación: eso era un import hacia arriba. Se invirtió: `create_app()` recibe
quién sirve la interfaz (`ui=None` por defecto → 503 con las órdenes de
construcción) y es la presentación la que lo pasa. Es el patrón que se usará cada
vez que infraestructura necesite algo de arriba: **se pasa, no se importa**.

---

## 7. Lo que esta arquitectura no es

- **No es hexagonal completa**: no hay `ports/` y `adapters/` por todas partes, ni
  se migra a esa estructura formal. La regla de hexagonal se cumple (R4) y sus
  puertos se usan donde hay algo que sustituir (§1, "¿Y hexagonal?"), pero un
  fichero de interfaces con una implementación cada una es una carpeta con un
  nombre bonito.
  **Deuda declarada:** `domain/harness.py` tiene tres contratos sin adaptador
  todavía (`HarnessFactory`, `HarnessConnection`, `CodeApplicationPort`). Son el
  arranca `mag server` (loopback, auth nuestra, una sola base), no el arnés ni
  el servidor vendido. Por eso siguen fuera de `PORTS`. `EpochStore`, el
  protocolo estrecho del montaje (solo `epoch` y `cursor`), tampoco entra: no
  tiene adaptador propio; lo cumple el almacén que ya está (`SqliteStore`, que
  implementa `CodeStore`). En cuanto uno de los tres tenga adaptador, entra y
  R6 empieza a vigilarlo.
- **No es una reescritura**: el código que ya funcionaba se movió, no se
  reescribió. Los tests de los slices siguen pasando sin cambiar una aserción.
- **No prohíbe que `tooling` sepa de todo**: al revés, es su trabajo. Lo que
  prohíbe es que el producto dependa de las herramientas de construcción.
