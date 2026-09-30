# MultiAgentG

Agente de **ejecución de código en local**, dirigido por un cerebro remoto.

No es un chat. Abre una carpeta de tu equipo, arranca un agente de código,
transmite lo que hace en tiempo real y **te pide permiso antes de actuar**.

---

## Estado actual

Este repositorio sigue una **arquitectura por capas estándar** (Presentation → Application → Domain → Infrastructure).

Arquitectura detallada en [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md).

Estado de implementación por capas:
- Presentación ✅
- Application ✅ (parcial)
- Domain ✅
- Infrastructure ✅

---

## Instalación

Requiere **Python 3.14** y `uv`.

```bash
git clone https://github.com/gdesousa-dev/MultiAgentG.git
cd MultiAgentG
uv sync
```

## Uso

```bash
uv run mag version --verbose
uv run mag doctor
uv run mag capas               # arquitectura por capas: mapa y regla de dependencias
```

## Estructura por capas

El código está en cuatro capas, y las dependencias **solo apuntan hacia abajo**:
`domain` (modelos y reglas puras) → `application` (casos de uso) →
`infrastructure` (disco, procesos, red) → `presentation` (CLI e interfaz).

```
src/multiagentg/
├── domain/          models · harness · failures · json_types
├── application/     bench · ladder
├── infrastructure/  api · store · runner · git · installer · doctor
├── presentation/    cli · ui
└── tooling/         layers   (herramienta de desarrollo, fuera del orden)
```

Seis reglas, y se comprueban, no se dibujan (R1 capa declarada · R2 nada sube de
capa · R3 solo presentación importa el tooling · **R4 el núcleo no toca el borde**
· R5 el grafo de componentes no tiene ciclos · R6 los puertos declarados tienen
adaptador). R4 es la regla del hexágono en corto: `domain` y `application` no
importan `subprocess`, `socket`, `sqlite3`, `httpx`, `fastapi` ni `uvicorn`; lo que
toca el sistema vive en `infrastructure`.

```bash
uv run mag capas              # mapa, violaciones y el porqué
uv run mag capas --grafo      # el grafo horizontal: componentes y sus cruces
uv run mag capas --puertos    # puertos declarados y quién los implementa
uv run mag capas --check      # exit 1 si se rompe alguna regla (R1..R6)
uv run pytest tests/multiagentg/test_capas.py -q
```

Detalle y decisiones: [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md).
Qué corre en cada entorno y por qué hay tests que se saltan o no pueden
leerse aquí: [`docs/ENTORNO-Y-PRUEBAS.md`](docs/ENTORNO-Y-PRUEBAS.md).

`mag doctor` comprueba el entorno y **no modifica nada**:

```
[ ok ] python       Python 3.14.7
[ ok ] puerto       127.0.0.1:8082 libre
[ ok ] estado       /home/user/.multiagentg
[ ok ] instancia    lock disponible
[warn] agentes      ningún agente de código en PATH
[skip] ollama       no hay nada en 127.0.0.1:11434
```

Exit code 1 si algo bloquea. Los avisos no fallan: una instalación limpia sin
agente es un estado normal.

### Ronda post-PR

`mag loop-post-pr` mira qué cambió el PR con un `git diff` real y activa las
esquinas que tocan (manifiestos, migraciones, servidor...):

```bash
uv run mag loop-post-pr --base main                 # rama actual contra main (main...HEAD)
uv run mag loop-post-pr --base main --head feat/x   # dos refs cualquiera
uv run mag loop-post-pr                             # sin refs: solo lo no commiteado
```

Con una ref que no existe sale con código 2 y dice cuál. `--head` sin `--base`
también es un error. El informe enseña el alcance (`alcance: N ficheros`) y las
esquinas activas.

### Agentes de código

`mag doctor` dice cuáles están en el PATH y `mag install-agent` instala uno de
verdad con el gestor que le toca (`npm` o `uv tool`). Antes de ejecutar nada
enseña el comando exacto y pide confirmación; no usa shell y, al terminar,
comprueba que el ejecutable quedó en el PATH y responde a `--version`:

```bash
uv run mag install-agent claude --dry-run   # solo enseña el comando
uv run mag install-agent claude             # pregunta [s/N] y lo instala
uv run mag install-agent claude --yes       # sin preguntar (CI, scripts)
```

`mag uninstall <agente>` hace lo contrario con el mismo gestor, con la misma
confirmación, y comprueba que el ejecutable ya no está en el PATH. Sin nombre de
agente limpia el estado local de MultiAgentG (`MULTIAGENTG_HOME`, por defecto
`~/.multiagentg`): sin `--purge` solo lo que el arranque regenera (lock y logs);
con `--purge`, todo, incluidas sesiones, ajustes y secretos. Enseña la lista
antes de borrar, se niega mientras haya una instancia activa y nunca toca la
raíz, tu carpeta personal ni un repositorio git:

```bash
uv run mag uninstall claude                 # pregunta [s/N] y lo quita
uv run mag uninstall                        # limpia lock y logs
uv run mag uninstall --purge --dry-run      # enseña todo lo que borraría
uv run mag uninstall --purge --yes          # borra todo el estado sin preguntar
```

Los agentes y cómo se instalan están en `src/multiagentg/domain/agents.py`: es la
única lista y la leen el doctor y el instalador. Integridad: la del gestor (npm
comprueba el `integrity` que publica el registro); MultiAgentG no añade firma ni
sumas propias. Si el agente ya está en el PATH no se toca.

## Desarrollo

```bash
uv run pytest          # suites multiagentg y scripts
uv run ruff check .
uv run ty check src
```

---

## Diseño

Arquitectura por capas estándar de la industria:

```
┌─────────────────────────────────────────────────────────────┐
│                   Presentation Layer                        │
│  (UI Web Canvas + Tauri Desktop + CLI)                            │
├─────────────────────────────────────────────────────────────┤
│                    Application Layer                         │
│  (Business Logic, Session Management, Task Orchestration)   │
├─────────────────────────────────────────────────────────────┤
│                      Domain Layer                            │
│  (Core Models, Contracts, Failures, Harness Protocols)     │
├─────────────────────────────────────────────────────────────┤
│                 Infrastructure Layer                           │
│  (API Server, Security, Storage, Process Management)        │
└─────────────────────────────────────────────────────────────┘
```

**Tres decisiones que definen el proyecto:**

**1. Ejecuta, no conversa.** El núcleo son 4 conceptos: sesión (una carpeta),
turno (una petición), evento (lo que el agente emite) y pregunta (cuando pide
permiso).

**2. Seguro por defecto.** El servidor escucha en `127.0.0.1` con
autenticación siempre activa.

**3. La inteligencia se mide, no se opina.** El orden de respaldo entre modelos
saldrá de `mag bench`, no de una lista tecleada a mano.

## Deuda conocida

- **Problemas abiertos**: todo lo detectado y aún sin arreglar está en
  `PROBLEMAS.md`, con su evidencia y su plan.
- **App de escritorio**: la ventana Tauri (`desktop-tauri/`) la construye F8
  del instalador; se distribuye con `installer/install-mag-online.iss`
  (setup de ~2 MB, GUI única que descarga e instala pieza a pieza).

## Licencia

MIT. Ver [`LICENSE`](LICENSE).

Avisos de código de terceros: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

"Claude" y "Claude Code" son marcas de Anthropic. Este proyecto no está
afiliado ni respaldado por Anthropic.
