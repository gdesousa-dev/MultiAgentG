# MultiAgentG — Arquitectura por capas

**Estado:** en vigor desde 2026-09-18. Todo paquete de `src/multiagentg/` vive
en una capa declarada (§4). El código que ya existía se movió a su capa el mismo
día (§6); `infrastructure/git/` es el ejemplo: se mudó sin reescribirlo.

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
│  domain/        models · harness · failures · risk/ · commands/        │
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
| **R3** | Solo `presentation` puede importar `tooling` | el mapa de capas (`mag capas`) es una herramienta de desarrollo, no producto |
| **R4** | `domain` y `application` no importan el mundo exterior | es la regla del hexágono, en corto: el núcleo recibe el borde por un puerto. Lo que convierte "esto es dominio" en algo que se puede probar sin levantar nada |
| **R5** | El grafo de componentes no tiene ciclos | un ciclo es lo que impide entender, probar o sustituir un componente por separado |
| **R6** | Los puertos declarados existen y su adaptador los cumple | un inventario que no se comprueba se convierte en una mentira con formato de tabla |

### ¿Y hexagonal?

Es la pregunta razonable, y la respuesta está en las reglas de arriba, no en un
`ports/` y un `adapters/` por todas partes.

Hexagonal, despojado del vocabulario, es **una** regla: el núcleo no conoce el
mundo exterior. **R4 la comprueba**, y hoy `domain` y `application` no importan ni
`subprocess`, ni `socket`, ni `sqlite3`, ni `httpx`, ni `fastapi`, ni `uvicorn`, ni
`filelock`: cero. Todo lo que toca el sistema está en `infrastructure` y
`presentation`. Es hexagonal en lo que importa, con nombres de capas.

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
| **domain** | `src/multiagentg/domain/` | 21 | `models` (Session, Run, Item, Prompt), `harness` (contratos), `failures` (FailureKind), `json_types`, `brain` (perfiles de cerebro como dato), `agents` (el catálogo de agentes de código: cuáles, cómo se instalan y cómo se detectan; lo leen `mag doctor` y el instalador), `postpr` (esquinas, severidad y gatillos del loop post-PR), `risk` (escala de riesgo, políticas de confirmación, reglas de permiso y modos de agente), `commands` (clasificar comandos de shell sin ejecutarlos, leer qué lanza un guion —programas sin comillas, guiones anidados de `sh -c`/`pwsh -Command`, envoltorios y redirecciones—, reconocer las sondas de solo lectura de la interfaz, leer qué ficheros escribe o borra un comando sin redirigir nada —`cp`, `tee`, `sed -i`, `dd of=`, `Set-Content`— y las formas de `git` que ejecutan un programa o destruyen) | nada del proyecto |
| **application** | `src/multiagentg/application/` | 35 | `bench` (medir: 30 tareas deterministas con sus comprobaciones y el ejecutor sobre el puerto `LLMTransport`; las tareas que piden una función (`instr-1` y las `edit-N`) la comprueban ejecutándola por el puerto `EjecutorPython`, y solo con `--ejecutar-codigo`: sin ejecutor miran la forma, sin ejecutar nada), `ladder` (health + ranking + failover), `brain_routing` (puerto LLM, router con failover por bandas y `sonda`: el puerto `SondaCerebro` y el veredicto de salud de `mag health`), `patching` (aplicar parches y reemplazo difuso de bloques), `loops` (detector de bucles, con su puerto `EventLog`), `repomap` (mapa del repo, con sus puertos `RepoIO`, `TokenCounter` y `TagCache`), `postpr` (orquestador de la ronda post-PR y sus puertos), `confirmation` (la puerta que pregunta antes de tocar), `command_gate` (permitir, confirmar o denegar un comando o una acción antes de ejecutarla: cruza riesgo, modo, reglas de permisos y hook `pre_tool`), `comandos` (comandos custom con plantillas), `onboarding` (primer arranque), `agent_install` (instalar un agente de código: decide, pide confirmación y verifica; su puerto `EntornoAgentes` lo cumple `infrastructure/installer`) | domain |
| **infrastructure** | `src/multiagentg/infrastructure/` | 75 | `api` (FastAPI + seguridad), `store` (SQLite, epoch/cursor), `runner` (subprocess, lock), `git` (leer estado, diff y commits; clonar con caché y lock), `agent_server` (monta el agent-server vendido detrás de `mag`: política de bind, auth y base, la guardia de sus claves de sesión, los límites de cuerpo, de intentos y de frecuencia, la puerta de ejecución, el `git` del servidor sin la config ejecutable del repositorio y la tolerancia a las herramientas que el servidor no registra; no es el servidor vendido), `repomap` (`diskcache` y disco detrás de los puertos del mapa), `installer` (ejecuta `npm`/`uv` sin shell para instalar y quitar agentes, y borra el estado local con `mag uninstall`: es mundo), `doctor`, `boveda` (secretos locales cifrados), `brain_profiles`, `brain_discovery` (el catálogo de modelos y la consulta de los que sirve una URL ajena, que pasa por la sonda), `brain_health` (la sonda HTTP de `mag health`, que es también el único camino que pide a un cerebro su lista de modelos, con plazo de pared, y `destinos`, las dos protecciones de la URL ajena: sin metadatos de la nube y sin clave en claro hacia hosts públicos) y `brain_hooks` (perfiles y su transporte LiteLLM —con la variante acotada en tiempo y tokens que usa el bench—, catálogo de modelos y puerta de hooks del cerebro), `github` (device flow), `postpr` (adaptadores de la ronda post-PR), `sidecar`, `logs`, `web`, `actualizar`, más módulos sueltos (`env_pool`, `formato`, `ops_historial`, `reglas`, `comandos_tienda`, `shell_env`, `ejecutor_python`: el código del modelo en un subproceso aislado, sin ser un sandbox; `proceso_privado`: `prctl(PR_SET_DUMPABLE, 0)` en Linux para que otro proceso del mismo usuario no lea el entorno del servidor; `git_seguro`: todo `git` que lanzan mag y el servidor vendido va sin la config ejecutable del repositorio) y `automatizaciones` (monta el servicio de automatizaciones vendido en modo local detrás de `mag server`: su configuración derivada del puerto y el token reales, su base SQLite con migraciones, el ciclo de vida de sus bucles, la guardia con el token de sesión y el ejecutor de corridas con sus topes; no abre otro puerto) | domain, application |
| **presentation** | `src/multiagentg/presentation/` | 3 | `cli` (la superficie `mag`), `ui` (dónde está el build de Agent Canvas) | application, infrastructure, tooling |
| *tooling* | `src/multiagentg/tooling/` | 2 | `layers` (el mapa que dibuja `mag capas`) | todo: es herramienta de desarrollo |

Los números son los de `mag capas` a 2026-09-30 y se quedan viejos con cada
cambio; la tabla que no envejece es la que imprime el comando. `installer` está en
`infrastructure/` y no en `application/`: lanza procesos (`npm`, `uv`) y comprueba
el entorno con `doctor`, y eso es hablar con el mundo, no decidir. Lo que decide
(¿ya está?, ¿qué comando?, ¿confirmado?, ¿responde?) es `application/agent_install`,
que pide el borde por un puerto.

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
| `tooling/` (`layers`) | las herramientas con las que se construye el repo: el mapa de capas que dibuja `mag capas` | puede importar todo; **solo `presentation` la importa** (R3) |
| `tests/fixtures/` | datos de prueba: consultas de etiquetas de tree-sitter (`.scm`) | no se importa nunca |
| `vendor/openhands/`, `vendor/agent-canvas/` | lo vendido: el SDK, el agent-server y el servicio de automatizaciones (`vendor/openhands/automation`) de terceros, y la UI (Agent Canvas) | no son código de las capas; hoy solo `infrastructure/agent_server` y `infrastructure/automatizaciones` importan lo vendido |

### Dentro de una capa: componentes y cruces

Una capa **no es una unidad**: dentro hay componentes (un paquete, o un módulo
suelto: `infrastructure.git`, `infrastructure.doctor`, `domain.models`). Lo que
pasa entre ellos es la parte que en un proyecto grande se enreda sola, así que se
mira en vez de prohibirse:

```bash
uv run mag capas --grafo    # cada componente, con quién habla y quién lo usa
```

Hoy hay **30 cruces dentro de una misma capa** (los que imprime
`mag capas --grafo`), y ninguno forma un ciclo:

| Cruce | Qué es |
|---|---|
| `domain.harness` → `domain.models`, `domain.json_types` | el dominio usa sus propios modelos: es un grafo, no un cajón |
| `domain.models` → `domain.json_types` | un tipo compartido |
| `domain.commands` → `domain.risk` | clasificar un comando usa la escala; la flecha va en un sentido |
| `application.brain_routing` → `application.ladder` | el router de cerebros usa el ranking y el failover por bandas |
| `application.bench` → `application.brain_routing`, `application.patching` | el bench manda las tareas por el mismo puerto `LLMTransport` que usa el router, y puntúa las ediciones con el mismo motor de parches que el agente |
| `infrastructure.agent_server` → `infrastructure.automatizaciones` | el montaje del agent-server monta también el servicio de automatizaciones (rutas, ciclo de vida) y la puerta de ejecución pregunta a `automatizaciones` qué carpetas son de corridas sin nadie delante; la flecha va en un sentido: `automatizaciones` no importa `agent_server` (la autenticación se le pasa) |
| `infrastructure.agent_server` → `infrastructure.api`, `store`, `doctor`, `boveda`, `brain_profiles`, `brain_discovery`, `github`, `logs`, `ops_historial`, `web`, `actualizar` | el montaje del agent-server arma las piezas de infraestructura que necesita (pide la auth nuestra, no abre otra pila HTTP) |
| `infrastructure.brain_discovery` → `infrastructure.brain_health` | `vivo` (la lista de modelos de un cerebro) no tiene camino propio: es la sonda de `mag health` con la salida reducida a los ids, y hereda sus límites (solo http/https, sin redirects, tope de bytes, plazo de pared y las dos protecciones de destino de `brain_health.destinos`, que `discovery` reexporta para las rutas de conexión); la flecha va en un sentido |
| `infrastructure.brain_hooks` → `infrastructure.agent_server` | la puerta de hooks (`TomlHookGate`) vive junto a la lectura de `hooks.toml`, en `agent_server.mag_api`, porque el montaje de `/v1` la pasa al router; `brain_hooks` la publica con su nombre. La flecha va en un sentido: definirla en `brain_hooks` y pedirla desde `agent_server` sería un ciclo (R5) |
| `infrastructure.api`, `installer`, `brain_profiles` → `infrastructure.doctor` | comprobar el entorno es una preocupación compartida; la flecha va en un sentido |
| `infrastructure.sidecar` → `infrastructure.shell_env` | el sidecar lanza procesos con el entorno de usuario |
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

## 4. Dónde vive cada cosa

Cada paquete nuevo declara su capa antes de escribirse y se crea en
`src/multiagentg/<capa>/<paquete>/`. Los paquetes de cada capa y su
responsabilidad:

| Paquete | Capa | Qué hace |
|---|---|---|
| `domain/risk/` | domain | riesgo ordenable, políticas de confirmación, reglas de permiso y modos de agente |
| `domain/commands/` | domain | clasificar un comando de shell sin ejecutarlo (LOW, HIGH o UNKNOWN) y leer qué lanza (`analisis`: programa y palabras sin comillas, lo que hay dentro de `sh -c`, `pwsh -Command`, `eval` y de `sudo`/`env`/`xargs`, redirecciones, y si algún programa solo se sabe al ejecutar; `escrituras`: qué ficheros escribe, mueve o borra un comando sin redirigir nada, `cp`, `tee`, `sed -i`, `dd of=`, `Set-Content`…; `git_riesgo`: las formas de `git` que ejecutan un programa o destruyen, que ninguna regla `allow` dispensa) |
| `application/patching/` | application | `apply_patch` (aplicar parches de texto) y reemplazo difuso de bloques SEARCH/REPLACE |
| `application/loops/` | application | detectar bucles del agente (`StuckDetector`) |
| `application/repomap/` | application | mapa del repositorio: símbolos con tree-sitter y PageRank bajo un presupuesto de tokens |
| `application/confirmation.py` | application | la puerta que convierte la política de confirmación en una pregunta |
| `application/command_gate.py` | application | la decisión previa a ejecutar (permitir, confirmar, denegar) que cruza el clasificador, el modo de permisos y de agente, las reglas de `permisos.toml` (también `read` sobre los ficheros que abre un comando y `edit` sobre los que escribe, crea, mueve o borra) y el hook `pre_tool`, y niega siempre las rutas protegidas del contexto (el `.env` del estado y `/proc/*/environ`, `cmdline`, `mem`, `root` y `cwd`, también si se nombran con un comodín del shell) |
| `application/gate_rutas.py` | application | nombrar una ruta como la nombra el shell (`~`, `$HOME`, `%USERPROFILE%`, `--file=`, `@ruta`, relativa al cwd) para compararla con las rutas protegidas y las reglas `read` y `edit` |
| `infrastructure/git/` | infrastructure | leer git (estado, diff, commits) y clonar con caché y lock |
| `infrastructure/agent_server/` | infrastructure | montar el agent-server vendido detrás de `mag`: loopback, auth nuestra, una sola base y la puerta de ejecución (`gate_ejecucion`: lee modos, `permisos.toml` y `hooks.toml` y corta el comando antes de que corra; `gate_superficies`: lo mismo para los servidores MCP stdio, los hooks de comando y los comandos de las skills); además el enganche de `git_seguro` (módulo suelto de infrastructure: el `git` que lanzan las rutas del vendor lleva apagados `core.fsmonitor`, los hooks y los programas externos de diff, que el agente puede escribir en su repositorio), `limite_frecuencia` (ventana deslizante de las rutas que salen a la red) y `herramientas` (una herramienta que el servidor no registra se ignora con aviso en el log y no rompe la conversación) |
| `infrastructure/repomap/` | infrastructure | adaptadores del mapa del repo: `DiskTagCache` y `DiskRepoIO` |
| `infrastructure/automatizaciones/` | infrastructure | montar el servicio de automatizaciones vendido en modo local dentro de `mag server`, sin segundo puerto: `config` (los topes y la configuración que el servicio recibe derivada del puerto y del token reales, nunca por variables de entorno que el agente heredaría), `servicio` (base SQLite en la carpeta de estado con sus migraciones, bucles del planificador, el despachador y el vigilante con arranque y parada limpios, y las rutas bajo `/api/automation` detrás de la guardia con el token de sesión), `ejecutor` (el backend de corridas: lanza solo el guion del producto con el Python del propio producto, sin red ni paquetes, y vigila duración, concurrencia y cancelaciones) y `politica` (qué carpetas son de corridas sin nadie delante, que la puerta de ejecución usa para denegar en vez de preguntar) |

Por qué así:

- `domain/risk` y `domain/commands` son **dominio** porque son reglas puras:
  ordenar un riesgo y clasificar un comando no abren nada. Que luego la puerta
  (`CodePrompt`) decida con ellas es aplicación.
- `application/patching` es **aplicación**: son casos de uso (editar) que trabajan
  sobre texto; la escritura en disco la hace infraestructura cuando llega el
  momento.
- `infrastructure/git` y `infrastructure/agent_server` son **infraestructura**:
  ejecutan procesos, hablan con GitHub y sirven HTTP.

Cuando un paquete mezcle capas (parte pura y parte que toca el sistema), va en la
capa **más baja que pueda albergarlo entero**; si al crecer hay que partirlo, se
parte entonces. No se parten por especulación.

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
7. que este documento nombra las cuatro capas y su regla de profundidad,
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
> Los números de qué corre en cada entorno: `docs/ENTORNO-Y-PRUEBAS.md`.
>
> El código del paquete se queda además en el subconjunto que entiende 3.11, para
> que pueda importarse y probarse también en un intérprete anterior a 3.14. En la
> práctica son dos cosas: nada de `type X = …` / `def f[T]` (PEP 695) y nada de
> `except A, B:` (PEP 758). Donde el formateador de 3.14 querría reescribir un
> `except (A, B):`, se conserva el paréntesis y se añade `# fmt: skip` —el
> mecanismo del propio formateador para respetar una línea—, así que el fichero
> queda canónico para CI **y** ejecutable en un intérprete antiguo. El test 8
> vigila el resultado.

---

## 6. Lo que se movió para llegar aquí

| Antes | Ahora | Por qué |
|---|---|---|
| `multiagentg/core/` | `multiagentg/domain/` | son modelos y contratos puros; "core" no dice nada |
| `multiagentg/bench/`, `ladder/` | `multiagentg/application/` | son casos de uso, no dominio ni infraestructura |
| `multiagentg/installer/` | `multiagentg/infrastructure/installer/` | ejecuta `uv`/`pip` y depende de `doctor`: es mundo exterior, no aplicación |
| `multiagentg/api/`, `store/`, `runner/` | `multiagentg/infrastructure/` | hablan con el mundo (HTTP, SQLite, procesos) |
| `multiagentg/git/` | `multiagentg/infrastructure/git/` | ejecuta `git` de verdad |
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
  contrato original del arnés. El montaje del agent-server **no** los trae: decide
  con qué política arranca `mag server` (loopback, auth nuestra, una sola base),
  no el arnés ni el servidor vendido. Por eso siguen fuera de `PORTS`.
  `EpochStore`, el protocolo estrecho del montaje (solo `epoch` y `cursor`),
  tampoco entra: no tiene adaptador propio; lo cumple el almacén que ya está
  (`SqliteStore`, que implementa `CodeStore`). En cuanto uno de los tres tenga
  adaptador, entra y R6 empieza a vigilarlo.
- **No es una reescritura**: el código que ya funcionaba se movió, no se
  reescribió. Los tests anteriores siguen pasando sin cambiar una aserción.
- **No prohíbe que `tooling` sepa de todo**: al revés, es su trabajo. Lo que
  prohíbe es que el producto dependa de las herramientas de construcción.
