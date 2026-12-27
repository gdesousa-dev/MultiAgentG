<!-- Migrated on 2026-10-25 from docs/plans/PLAN-ORQUESTACION.md (commit 1211dfeb); body unchanged. -->
# Spec 001 · Orchestration

- **Status:** in force
- **Approval:** owner, 2026-09-17: six explicit answers, recorded in §10 of the body
- **Origin:** `docs/plans/PLAN-ORQUESTACION.md`, first commit 6c1ddc39 2026-09-17
- **Decisions:** ADR-0002, ADR-0003, ADR-0004, ADR-0006, ADR-0007 and ADR-0012 (the closed decisions of §9 of the body); the "zero third-party CLIs" line of §7 is ADR-0005, superseded by ADR-0012

## Revisions

| Rev | Date | What it delivers or changes | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-09-17 | the product contract: the session model, the `HarnessConnection` contract, the data model and permission levels, security, the failover ladder, the installer and slices 0 to 7 | — (slice table in §8 of the body) | done |
| r2 | — | P-080: `/v1` answers 400, without the provider's text, when the provider rejects the request as invalid (`INVALID_REQUEST`), and 502 for every other transport failure | `tasks-r2.md` | closed |
| r3 | — | P-032 (`/v1/chat/completions` drops `tools` and the other parameters), P-066 (the bench measures native tool calling), P-065 (`mag bench` results reach the model ladder), P-053 (money cap, band failover for the agent's LLM, the vendor's `num_retries=5`), P-079 (the bench executor's isolation), as the owner decides at step 3 | `tasks-r3.md` | not opened |

---
# MultiAgentG — Plan de orquestación

> **ORIGEN DE ESTE DOCUMENTO.** Derivado inicialmente de dos frases del usuario
> y confirmado el 2026-09-17 con 6 respuestas explícitas (ver §10).
> Las secciones marcadas `[SUPUESTO]` fueron resueltas; las que quedan son
> hipótesis técnicas hasta `mag bench`.
>
> Repo: `gdesousa-dev/MultiAgentG` (entonces `gdesousarya-lang/MultiAgentG`) · HEAD `b635d629` + `6c1ddc3` · 2026-09-17
> Este documento es el contrato de producto: consolida en uno solo los planes
> anteriores de slices, instalador y failover (retirados del árbol el
> 2026-09-25; quedan en el historial de git).

---

## 1. Qué es

Un agente que **ejecuta código en tu máquina**, dirigido por un modelo remoto.

No es un chat. La unidad de trabajo no es el mensaje, es **la carpeta**:

```
sesión  =  una carpeta de tu PC  (cwd)
turno   =  una instrucción       ("arregla el test que falla")
evento  =  lo que el agente hace (lee, escribe, ejecuta)
pregunta =  cuando pide permiso  ("¿ejecuto `rm -rf build/`?")
```

El usuario ve el progreso en vivo y **aprueba antes de las acciones
destructivas**. El modelo remoto decide; la ejecución ocurre en local.

---

## 2. Arquitectura por Capas

```
┌─────────────────────────────────────────────────────────────┐
│                   Presentation Layer                        │
│  (UI Web + Electron Desktop + CLI Entry Points)              │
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

**Flujo de ejecución por capas:**
1. **Presentation Layer:** Usuario interactúa via UI/Electron/CLI
2. **Application Layer:** Lógica de negocio, parseo de instrucciones, orquestación
3. **Domain Layer:** Modelos, contratos, harness protocols
4. **Infrastructure Layer:** API, storage, procesos, seguridad

**Modelo de orquestación confirmado 2026-09-17:**
- **Cerebro eres tú (el asistente en Arena):** ejecutas todo lo que puedas en remoto.
- **Agente local minimalista:** solo compila, instala, descarga librerías y prueba
  el producto en fases finales.
- **Flujo por capas:** cerebro razona → Application Layer parsea → Domain Layer valida → Infrastructure Layer ejecuta.

Todo lo que escribe, ejecuta o borra en local pasa por el runner local y sus permisos.

---

## 3. El contrato central: `HarnessConnection`

> **Note (2026-12-27).** The names of this section are those of its day. The types and ports in force are in
> `domain/dialogue.py`, `domain/driving.py` and `domain/dialogue_service.py`, described in part D of
> [spec 041, revision 2](../041-own-code-rewrite/tasks-r2.md#d-the-dialogue-types); its table M1 gives the new name of
> each old one, and M3 the behaviour that changed. The text below stays as it was written.

Es la pieza más importante del diseño y la que más cuesta rehacer. Define
"cualquier cosa que sepa ejecutar código en local", sin atarse a un agente
concreto.

```python
class HarnessConnection(Protocol):
    generation: str
    thread_id: str | None

    def  supports(self, selection) -> bool
    async def create_thread(self) -> NativeThread
    async def resume_thread(self, thread_id) -> NativeThread
    async def start_turn(self, text, selection, client_id,
                         permission_defaults) -> str
    async def interrupt(self, turn_id) -> None
    def  prepare_answer(self, request_id, answer) -> JsonObject
    async def respond(self, request_id, response) -> None
    async def delete_thread(self, thread_id) -> None
    async def close(self) -> None
```

Encima: `HarnessSelection.open(cwd, sink) -> HarnessConnection` y
`HarnessFactory` con `availability()` y `catalog()`.

**Regla no negociable:** los eventos se entregan **en orden y con `await`**.
Nada de pub/sub asíncrono sin garantía de orden, o la UI mostrará "archivo
escrito" antes que "voy a escribir el archivo".

**Confirmado 2026-09-17:** El harness inicial es **minimalista y de validación**:
no es el ejecutor principal. Solo:
- compila / instala / descarga librerías
- ejecuta tests finales en Windows (primario) y Linux (secundario)
- realiza modificaciones de archivo que el cerebro remoto no puede hacer

El cerebro (asistente) hace el grueso del trabajo.

---

## 4. Modelo de datos

> **Note (2026-12-27).** The names of this section are those of its day. The types and ports in force are in
> `domain/dialogue.py`, `domain/driving.py` and `domain/dialogue_service.py`, described in part D of
> [spec 041, revision 2](../041-own-code-rewrite/tasks-r2.md#d-the-dialogue-types); its table M1 gives the new name of
> each old one, and M3 the behaviour that changed. The text below stays as it was written.

```
CodeSession   la conversación   cwd, model, mode, thread_id, revision
  └─ CodeRun    un turno        text, status, ordinal, submission_started
       ├─ CodeItem   un evento  kind, title, text, complete, sequence
       └─ CodePrompt pregunta   form, status: pending|answering|resolved|expired
```

Campos que parecen redundantes y no lo son:

- **`CodeRun.submission_started`** separado de `status`. Distingue "no llegó a
  salir" de "salió y no sabemos qué pasó". Sin ese flag no puedes reintentar con
  seguridad: podrías ejecutar dos veces el mismo comando.
- **`CodeRun.stop_requested`** separado de `status="stopping"`. El usuario puede
  pedir parar mientras el proceso aún corre.
- **`epoch` / `version` / `cursor`** en el detalle. Hacen el streaming
  **reanudable y paginado**: cierras el navegador a mitad de una tarea de 10
  minutos y al volver recuperas desde el cursor. Es lo que separa un juguete de
  algo usable.
- **`native_thread_id` / `native_turn_id` / `native_item_id`**. Mapean tu modelo
  interno contra los IDs del agente subyacente. Sin esa tripleta no reanudas
  sesiones tras un reinicio.
- **`CodePrompt.generation` + `expired`**. Cubre que nadie conteste nunca.

Persistencia **SQLite desde el primer commit**. Añadir `revision` y `cursor`
después obliga a migrar.

### Niveles de permiso

```python
type CodeMode = Literal["config", "ask", "auto_review", "full_access"]
```

Cuatro, no dos. `auto_review` es el nivel intermedio que casi todo el mundo
olvida y el que hace el sistema usable: ni pregunta por cada `ls`, ni borra tu
disco sin mirar.

**Confirmado 2026-09-17:** `ask` como default para el agente local (Windows),
porque solo ejecuta en fases finales y debe pedir permiso. El cerebro remoto
opera en `auto_review` por defecto en su sandbox.

---

## 5. Seguridad

Tres decisiones cerradas, con su motivo:

1. **`127.0.0.1` por defecto, nunca `0.0.0.0`.** Un servidor que escucha en todas
   las interfaces con la autenticación desactivada por defecto deja tus claves al
   alcance de cualquiera en la misma red: en el wifi de una cafetería, cualquiera
   puede gastarlas.
2. **Auth siempre activa**, sin flag para desactivarla.
3. **Chequeo triple de loopback**: IP del cliente + header `Host` + header
   `Origin`. Comprobado empíricamente: con `Host: 192.168.1.50:8082` devuelve
   403; con loopback, 200.

Además: `allowed_dirs` por sesión. El agente no sale de la carpeta que abriste.

Detalle original en el historial de git (`PLAN-instalador-y-failover.md` §A, retirado).

---

## 6. Escalera de failover

Lo que distingue a la escalera de un simple reintento: `QUOTA_EXHAUSTED` como
categoría de fallo propia y una tabla de capacidad de modelos.

### 6.1 Distinguir cuota de rate limit

```python
class FailureKind(StrEnum):
    RATE_LIMIT = "rate_limit"  # backoff corto, mismo proveedor
    QUOTA_EXHAUSTED = "quota_exhausted"  # fuera hasta reset_at
    AUTHENTICATION = "authentication"  # fuera hasta que actúe el usuario
    CONTEXT_OVERFLOW = (
        "context_window_exceeded"  # salta por TAMAÑO, no por inteligencia
    )
    OVERLOADED = "overloaded"
```

Un rate limit se recupera en segundos; una cuota mensual, el día 1. Si los
tratas igual, reintentas contra un proveedor muerto durante todo el mes.

`CONTEXT_OVERFLOW` merece mención aparte: el siguiente modelo más tonto
probablemente tiene **menos** ventana, no más. Ahí se salta por tamaño de
contexto. Es un eje distinto y no debe mezclarse.

### 6.2 Estado de salud persistido

```sql
CREATE TABLE provider_health (
  provider_id  TEXT NOT NULL,
  model_id     TEXT NOT NULL,
  state        TEXT NOT NULL,  -- ok | cooling | exhausted | auth_dead
  reset_at     INTEGER,
  fails        INTEGER DEFAULT 0,
  last_error   TEXT,
  PRIMARY KEY (provider_id, model_id)
);
```

Al arrancar se purgan los `reset_at` vencidos. Eso es lo que hace que salte solo
**y vuelva solo** sin intervención.

### 6.3 Bandas, no lista plana

El error más caro sería ordenar 39 modelos en una lista y bajar uno a uno: un
corte de 2 segundos te tiraría de un modelo S a uno C.

```
banda S → se agota S → banda A → se agota A → banda B → ...
```

Y al bajar de banda, **avisar en la sesión**, no en un log.

### 6.4 ⚠️ El ranking se mide, no se opina

`ladder.example.toml` tiene bandas S/A/B/C, pero **ninguna entrada es
`source = "bench"`**. La mayoría de esos modelos son posteriores al conocimiento
de quien escribió esto, y cualquier orden escrito de memoria sería inventado.

Hace falta `mag bench`: ~30 tareas deterministas (tool calling 10, edición
multi-archivo 6, recuperación en contexto largo 5, seguimiento de instrucciones
5, razonamiento 4) que rellenan `model_rankings` con `source = "bench"`.

Hasta que cada modelo de la escalera pase por `mag bench`, la escalera es una hipótesis.

### 6.5 Dónde se produce el salto

`hop_policy = "turn_boundary"`. Saltar a mitad de stream es correcto para un
chat y **peligroso para un agente que escribe en disco**: si el modelo cambia
después de tres tool calls ya ejecutadas, el nuevo hereda un contexto que no
construyó y puede repetir o contradecir acciones.

| Situación | Comportamiento |
|---|---|
| Fallo antes de emitir nada | Salto inmediato, transparente |
| Fallo tras texto, sin tool calls | Salto inmediato |
| Fallo tras tool calls **ejecutadas** | **No saltar.** Terminar el turno con error y saltar en el siguiente |
| `CONTEXT_OVERFLOW` | Cortar, compactar historial, reintentar en modelo con más contexto |

### 6.6 Recuperación sin flapping

Cuando un proveedor en `cooling` se repone, **no** se vuelve a él a mitad de
sesión. Cambiar de modelo cada cinco minutos es peor que una banda inferior
estable. Se vuelve al inicio de la siguiente sesión, o con `mag reset`.

### 6.7 Límites de coste

`max_attempts_per_request = 3` · `daily_budget_eur` opcional con parada dura ·
nunca consumir tokens de dos proveedores distintos sin informar.

### 6.8 Proveedores

De 53 proveedores candidatos, **39**: se descartan 14 cuyo valor es un tier
gratuito promocional. Criterio objetivo: *¿publica tarifa estándar de pago por
uso?*

Descartados: `nvidia_nim`, `cline_pass`, `kilo`, `zenmux`, `tokenrouter`,
`nararoute`, `wandb`, `wafer`, `llm7`, `agnes`, `experiential`, y los tiers
gratuitos de `gemini` / `groq` / `open_router` (el proveedor entra, el tier no).

Detalle original en el historial de git (`PLAN-instalador-y-failover.md` §B y §C, retirado).

---

## 7. Instalador

Un instalador escrito en shell suele ser la parte más frágil de un producto así:
dos bases de código (bash y PowerShell) para el mismo producto, con decenas de
funciones `verify_*`/`ensure_*`. Aquí, un solo instalador y canales nativos:

| Plataforma | Canal |
|---|---|
| Todas | `pipx install multiagentg` (PyPI como fuente de verdad) |
| Windows | winget → `.exe` firmado con Authenticode |
| macOS | Homebrew tap + `.pkg` firmado y notarizado |
| Linux | AppImage + repo `.deb`/`.rpm` |

- Verificar antes de ejecutar: `scripts/build-setup.ps1` escribe el sha256 del
  setup de Windows, que es lo que se compara en otro equipo. Pendiente (P-029): la
  firma Authenticode del setup y publicar ese sha256 junto a cada versión.
- **Cero CLIs de terceros instalados por defecto.** Detectar y ofrecer con
  `mag install-agent <nombre>`, bajo demanda.
- `mag doctor` en vez de decenas de funciones de shell. Reporta, no repara.
- Sin `curl | sh`. Sin tocar el `PATH` sin permiso explícito.

Detalle original en el historial de git (`PLAN-instalador-y-failover.md` §A, retirado).

---

## 8. Slices

Cada slice es atómico: al terminar, el repo instala, arranca y pasa sus tests.

| # | Contenido | Estado |
|---|---|---|
| 0 | Esqueleto instalable (`mag version`, `mag doctor`) | ✅ hecho |
| 1 | Núcleo: `HarnessConnection` + Session/Run/Item/Prompt + SQLite | ✅ hecho 2026-09-17 |
| 2 | Runner: subprocess, ciclo de vida, lock de instancia única | ✅ hecho 2026-09-17 |
| 3 | API: 10 rutas + SSE + seguridad loopback | ✅ hecho 2026-09-17 |
| 4 | Escalera: health + failover por bandas | ✅ hecho 2026-09-17 |
| 5 | Instalador firmado multiplataforma | ✅ hecho 2026-09-17 |
| 6 | `mag bench`: medir, no opinar | ✅ 2026-09-17 simulado · real desde 2026-09-30 (P-031): manda las 30 tareas al cerebro por HTTP y puntúa con comprobaciones deterministas; el informe aún no alimenta la escalera |
| 7 | UI: HTML + JS plano, sin build step | ✅ hecho 2026-09-17 (sustituida después por Agent Canvas) |

Detalle original en el historial de git (`SLICES.md`, retirado). Los 8 slices están hechos.

---

## 9. Decisiones cerradas

1. `127.0.0.1` por defecto. Auth siempre activa.
2. `hop_policy = "turn_boundary"` para un agente que escribe en disco.
3. **El modelo que responde se dice siempre.** Devolver un nombre de modelo fijo
   aunque haya respondido otro envenena los logs durante meses de depuración.
4. El instalador instala los CLIs de terceros que la configuración necesite (por ejemplo Ollama), preguntando antes de cada uno.
5. Bandas S/A/B/C, no lista plana.
6. Sin telemetría propia.

---

## 10. Respuestas confirmadas — 2026-09-17

El slice 1 fija los contratos que condicionan todo lo demás. Estas respuestas
cierran las incógnitas:

1. **¿Qué hace de cerebro?** **El asistente (yo) en Arena.** Ejecuto todo lo que
   pueda en remoto. Relego al agente local solo compilar / instalar / descargar
   librerías y probar el producto en fases finales. → Implica que el core puede
   desarrollarse y testearse 100% remoto; el harness local es validador final.

2. **¿Qué agente ejecuta en local?** **Lo que haga falta que el cerebro no pueda:**
   modificación de archivo, resúmenes, investigaciones que requieran FS local,
   además de compilación/instalación. → Harness minimalista, no orquestador principal.

3. **¿Plataforma del PC?** **Windows primario, Linux secundario.** → Instalador
   slice 5 prioriza `winget` + `.exe` firmado, pero mantiene compatibilidad Linux
   (AppImage/.deb). Manejo de procesos con `msvcrt` en Windows y `fcntl` en Linux
   (ya existente en `core/interprocess_lock.py`).

4. **¿Desde dónde lo controlas?** **Desde aquí (Arena), sesión nueva cada día.**
   Todo debe quedar commiteado y con memoria de proyecto que se lee al inicio de
   cada sesión. → Protocolo de cierre de sesión obligatorio (ver `MEMORIA.md`).

5. **¿Presupuesto mensual?** **No hay.** → §6.7 sin `daily_budget_eur` por defecto,
   `max_attempts_per_request = 3` se mantiene.

6. **¿Código sensible?** **Sí, manejado por el cerebro remoto; claves en `.env`
   local.** → `.env` en `.gitignore` desde slice 0, nunca commitear secretos.
   Modo local-only (Ollama) no es prioritario, pero se deja como opción futura.

### Protocolo de sesión (derivado de respuesta 4)

Versión vigente: `AGENTS.md` §2–§3. En corto:

- **Inicio:** leer `AGENTS.md` + `HANDOFF.md` + `MEMORIA.md`
- **Fin (cuando usuario dice "fin de sesion"):**
  - `git status` limpio, todo commiteado
  - actualizar `MEMORIA.md` con estado, decisiones, siguiente paso
  - `git push` a la rama de sesión activa (y a medida que se trabaja, no
    solo al final)
