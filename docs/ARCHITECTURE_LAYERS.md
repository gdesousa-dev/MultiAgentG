# MultiAgentG — Arquitectura por capas

**Estado:** en vigor desde 2026-09-18. Se aplica **mientras** se talla el código de
que hubiera capas, se mudó a `infrastructure/git/` sin volver a cortarlo.

Este documento manda sobre el código. Si el código y esto no coinciden, el que
está mal es el código — y `mag capas` lo dice.

---

## 1. Las cuatro capas

```
┌───────────────────────────────────────────────────────────┐
│  PRESENTATION   lo que ve el usuario                      │
│  presentation/  cli.py · ui/                              │
├───────────────────────────────────────────────────────────┤
│  INFRASTRUCTURE el mundo exterior: disco, procesos, red   │
│  infrastructure/ api/ · store/ · runner/ · git/ · doctor   │
├───────────────────────────────────────────────────────────┤
│  APPLICATION    casos de uso: orquestan y deciden         │
│  application/   bench/ · ladder/ · installer/             │
├───────────────────────────────────────────────────────────┤
│  DOMAIN         modelos, contratos y reglas puras         │
│  domain/        models · harness · failures · json_types  │
└───────────────────────────────────────────────────────────┘
```

### La regla (una sola, y se comprueba)

> **Las dependencias apuntan hacia abajo.**
> Un módulo puede importar de su propia capa o de una inferior. Nunca de una
> superior. La profundidad es: `domain` (0) < `application` (1) <
> `infrastructure` (2) < `presentation` (3).

Tres reglas cortas que salen de esa:

| | Regla | Por qué |
|---|---|---|
| **R1** | Todo módulo de `src/multiagentg/` está en una capa declarada (o es tooling, declarado) | un módulo sin capa es un módulo sin sitio: nadie sabe qué puede importar |
| **R2** | Ningún import sube de capa | es lo que hace que las capas sean capas y no cajones |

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

| Capa | Paquete | Ficheros | Qué hace | Importa de |
|---|---|---:|---|---|
| **domain** | `src/multiagentg/domain/` | 5 | `models` (Session, Run, Item, Prompt), `harness` (contratos), `failures` (FailureKind), `json_types` | nada del proyecto |
| **application** | `src/multiagentg/application/` | 5 | `bench` (medir), `ladder` (health + ranking + failover), `installer` | domain |
| **presentation** | `src/multiagentg/presentation/` | 2 | `cli` (la superficie `mag`), `ui` (dónde está el build de Agent Canvas) | domain, application, infrastructure, tooling |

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
uv run mag capas           # mapa + violaciones (humano)
uv run pytest tests/multiagentg/test_capas.py -q     # la regla, en CI
```

El test comprueba, sobre el AST de cada fichero:

1. que todo módulo pertenece a una capa declarada (R1),
2. que ningún import sube de capa (R2),
3. que solo `presentation` importa `tooling` (R3),

No comprueba estilo de imports ni nombres: eso es de `ruff`.

---

## 6. Lo que se movió para llegar aquí

| Antes | Ahora | Por qué |
|---|---|---|
| `multiagentg/core/` | `multiagentg/domain/` | son modelos y contratos puros; "core" no dice nada |
| `multiagentg/bench/`, `ladder/`, `installer/` | `multiagentg/application/` | son casos de uso, no dominio ni infraestructura |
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

- **No es hexagonal completa**: no hay `ports/` y `adapters/` por todas partes.
  Se añadirán puertos cuando haya **dos implementaciones reales** de algo (por
  ejemplo, dos almacenes), no antes. Una interfaz con una sola implementación es
  una carpeta con un nombre bonito.
- **No es una reescritura**: el código que ya funcionaba se movió, no se
  reescribió. Los tests de los slices siguen pasando sin cambiar una aserción.
- **No prohíbe que `tooling` sepa de todo**: al revés, es su trabajo. Lo que
  prohíbe es que el producto dependa de las herramientas de construcción.
