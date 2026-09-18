# MultiAgentG

Agente de **ejecución de código en local**, dirigido por un cerebro remoto.

No es un chat. Abre una carpeta de tu equipo, arranca un agente de código,
transmite lo que hace en tiempo real y **te pide permiso antes de actuar**.

---

## Estado actual

Este repositorio es un **fork completo de
(1.086 commits de historial preservados), sobre el que se está construyendo
MultiAgentG por slices.

Conviven dos paquetes:

| Paquete | Qué es | Destino |
|---|---|---|
| `multiagentg` | El agente de ejecución local. Código nuevo. | Crece con cada slice. |

**Por qué se hizo así:** copiar el proyecto entero y borrar después es más
siguen funcionando y detectan cada regresión mientras se desmonta.

El plan completo está en `docs/SLICES.md`.

depender de clones externos. Qué copiar de cada uno y con qué licencia está en

---

## Instalación

Requiere **Python 3.14** y `uv`.

```bash
git clone https://github.com/gdesousarya-lang/MultiAgentG.git
cd MultiAgentG
uv sync
```

## Uso

La superficie nueva:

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
```

Se comprueba, no se dibuja:

```bash
uv run mag capas --check                          # exit 1 si un import sube de capa
```

Detalle y decisiones: [`docs/ARCHITECTURE_LAYERS.md`](docs/ARCHITECTURE_LAYERS.md).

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

funcionando sin cambios durante la migración. Su documentación original está en

## Desarrollo

```bash
uv run pytest          # ambas suites: la heredada y la nueva
uv run ruff check .
uv run ty check src
```

---

## Diseño

Tres decisiones que definen el proyecto:

**1. Ejecuta, no conversa.** El núcleo son 4 conceptos: sesión (una carpeta),
turno (una petición), evento (lo que el agente emite) y pregunta (cuando pide
permiso).

**2. Seguro por defecto.** El servidor nuevo escucha en `127.0.0.1` con
autenticación siempre activa. El heredado escucha en `0.0.0.0` sin auth por
defecto — es un defecto conocido y se corrige en el slice 3.

**3. La inteligencia se mide, no se opina.** El orden de respaldo entre modelos
saldrá de `mag bench`, no de una lista tecleada a mano.

## Deuda conocida

  ficheros**. Pendiente; no se hace a ciegas.
- **`REPO_ARCHIVE_URL`** apunta a `gdesousarya-lang/MultiAgentG`. Verificar que
  coincide con la visibilidad real del repo (el archive zip solo funciona si es
  público, o con autenticación).
- **El instalador** (`curl | sh`, 92.614 bytes de bash + PowerShell) se
  sustituye en el slice 5.

## Origen y licencia

Deriva de free-claude-code, Copyright (c) 2026 Ali Khokhar, MIT.
El detalle de qué se copia y qué se descarta está en

MIT. Ver [`LICENSE`](LICENSE).

"Claude" y "Claude Code" son marcas de Anthropic. Este proyecto no está
afiliado ni respaldado por Anthropic.
