<!-- Migrated on 2026-10-25 from docs/plans/PLAN-AUTOMATIZACIONES.md (commit 6401ea58); body unchanged. -->
# Tasks r1 · Spec 005 · Automations

- **Status:** open
- **Approval:** not recorded (pre-workflow)
- **Origin:** `docs/plans/PLAN-AUTOMATIZACIONES.md`, first commit 6401ea58 2026-10-05
- **Decisions:** ADR-0002 (loopback only, so incoming webhooks stay off), ADR-0007 (no telemetry), ADR-0028 and ADR-0037 (the execution gate and its surfaces), ADR-0057 (the state folder); the plan reverses ADR-0063 (commit 6401ea58)

## Tasks

| ID | Task | Status | Evidence |
|---|---|---|---|
| T1 | No cap in money or tokens (§7.1, P-053) | pending | P-053 still open at the base commit 4247b06d |
| T2 | The run's command hooks do not run in `preguntar` (§7.2) | pending | no P-ID tracks it; the decision (let the hooks the product writes through by fingerprint, or keep them under the gate) is still open |
| T3 | The run's agent and the user share the permission mode (§7.3) | pending | no P-ID tracks it; there is no mode of its own for automations |
| T4 | Load: a local model serves one request at a time (§7.4) | pending | no P-ID tracks it; only mitigated by the default of 2 runs at a time |
| T5 | Restart: a run in progress when the server restarts is marked failed (§7.5) | pending | no P-ID tracks it |
| T6 | Startup: the service adds about 4 s to startup (§7.6) | pending | no P-ID tracks it |

---
# Plan: automatizaciones en el producto (P-103)

**Estado:** integradas el 2026-10-05, decisión del dueño. Este documento dice qué
se montó, qué se dejó apagado y por qué, los topes por defecto, la política de
ejecución sin nadie delante, cómo se prueba y qué sigue abierto.

## 1. Qué hay

La pantalla «Automate» del canvas funciona de punta a punta con el cerebro que
tenga el usuario (probado con Ollama `qwen3:8b`): crear una automatización con
horario (cron) a partir de una tarea escrita, verla, ejecutarla a mano o por
horario y ver su historial.

Es un servicio vendido (`vendor/openhands/automation`, con sus 33 migraciones y
su `LICENSE`; versión y commit en la cabecera de `vendor/openhands/MANIFEST.sha256`)
montado **dentro** de `mag server`, sin segundo puerto:

| Pieza | Dónde | Qué hace |
|---|---|---|
| Rutas | `infrastructure/automatizaciones/servicio.py` | las del servicio, bajo `/api/automation`, detrás de la guardia |
| Ciclo de vida | idem | base, migraciones y cuatro bucles (planificador, despachador, vigilante y vigilante de procesos), compuesto con el del servidor de agentes: arrancan y paran con `mag server` |
| Configuración | `config.py` | derivada del puerto y el token reales; los topes (`Topes`) |
| Corridas | `ejecutor.py`, `backend.py`, `guiones.py`, `lanzador.py` | un proceso del producto por corrida |
| Política | `politica.py` + `agent_server/gate_ejecucion.py` | corridas sin nadie delante |

Capa: `infrastructure` (`docs/ARCHITECTURE_LAYERS.md`, `mag capas --check` en verde).

### Estado en disco

Todo bajo `<estado>/automatizaciones/` (`MULTIAGENTG_HOME` o `~/.multiagentg`):
`automatizaciones.db` (SQLite, modo WAL), `almacen/` (los paquetes de cada
automatización), `espacio/automation-runs/<id de corrida>/` (la carpeta aislada de
cada corrida, que es también la del agente), `registros/<id>.log` (la salida del
proceso de la corrida, fuera de la carpeta del agente). Las carpetas de corridas
terminadas se borran a los 7 días.

## 2. Qué se dejó apagado y por qué

| Apagado | Cómo | Por qué |
|---|---|---|
| Webhooks entrantes y eventos de proveedores | sus rutas no se montan | reciben peticiones de redes ajenas; el producto escucha solo en loopback |
| Sincronización con git | ni la ruta ni el bucle | empuja textos de automatizaciones a un repositorio remoto con un token |
| Slack (buses de eventos) | ni el bucle ni la dependencia | conexión saliente permanente a un tercero |
| Almacén de claves y valores | ruta no montada; sin secreto | no lo usa el canvas; evita la dependencia de métricas |
| Subida de paquetes propios y automatizaciones personalizadas | ruta no montada **y** el ejecutor rechaza cualquier paquete con un guion que no sea el del producto | ejecutarían código ajeno (ver §4) |
| Almacenes S3 y GCS, Postgres, Cloud SQL, backend de nube, claves por usuario | configuración forzada a SQLite y disco local; las dependencias no entran en `pyproject.toml` | no son locales |
| Analítica del servicio | `telemetry.py` vendido devuelve siempre sin hacer nada | cero telemetría a terceros |
| API de la nube del servicio | `openhands_api_base_url` apunta a `http://127.0.0.1:9`, que no responde | defensa en profundidad: aunque algún camino intentara autenticar contra ella, no hay a dónde ir |

El servicio se puede apagar entero con `MAG_AUTOMATIZACIONES=0` (no se monta ni
una ruta y el canvas muestra su pantalla de «no disponible»).

## 3. Cambios al código vendido

Mínimos, cada fichero con su cabecera de dos líneas y declarado en `PARCHEADOS` de
`tests/multiagentg/test_vendor_manifiesto.py`; `test_automat_vendor.py` falla si se
pierde alguno:

- `storage/*` (5 ficheros): `FileSizeLimitExceeded` vive en `file_store.py` y los
  almacenes de nube se cargan al pedirlos. Sin esto, importar el paquete exigía
  `google-cloud-storage` solo para existir.
- `telemetry.py`: la captura de analítica sale siempre sin enviar.
- `backends/base.py`, `backends/__init__.py`, `dispatcher.py`: el despachador
  ejecuta por `backend.execute()` y `get_backend()` consulta una fábrica
  registrable (el producto registra la suya al arrancar).

El resto es el servicio tal cual. `app.py` vendido no se usa (abriría otro puerto).

## 4. Política de ejecución

**Qué se ejecuta.** En la nube el servicio sube un paquete a un entorno aislado, crea
un entorno virtual e instala el SDK desde PyPI en cada corrida (red y cadena de
suministro en cada ejecución, y un guion de shell que ni corre en Windows). Aquí:

1. el paquete de cada automatización de tipo preset lleva dos guiones (`main.py`,
   `finish_tool_hook.py`) y datos (la tarea, repositorios, plugins). `guiones.py`
   compara el sha256 de cada guion con el que el producto lleva vendido y extrae
   solo los ficheros conocidos; `setup.sh` no se escribe ni se ejecuta;
2. cualquier otro paquete (guion propio, fichero desconocido, ruta con carpetas,
   enlace simbólico, tamaño fuera de tope, paquete en una URL) se rechaza y la
   automatización se desactiva con el motivo. **Una automatización personalizada
   no se ejecuta en local**: es la forma de cumplir que nada subido por la API se
   ejecute sin pasar por la puerta;
3. el proceso es el Python del propio producto con `vendor/` en `PYTHONPATH`: no
   instala nada y usa el SDK vendido. Entorno mínimo: sin las claves de los
   proveedores del modelo ni los proxies del usuario, `NO_PROXY=127.0.0.1`. Habla
   solo con el propio servidor, por su puerto y su token reales.

**Lo que el agente hace dentro de la corrida** pasa por la puerta de ejecución del
servidor de agentes como en cualquier conversación (modos, `permisos.toml`, hook
`pre_tool`). Cambia una cosa: en una carpeta de corrida (`espacio/automation-runs/`,
la carpeta de trabajo con que nace la conversación, que no cambia) **lo que la
puerta pediría confirmar se deniega con su motivo** en vez de esperar. El agente lo
lee como un rechazo y sigue o termina; la corrida nunca se queda esperando a nadie ni
se salta la puerta. Permitido sigue permitido, denegado sigue denegado.

Consecuencia práctica: con el modo por defecto (`preguntar`) una automatización solo
puede hacer lo que las reglas ya permiten (leer, buscar); para que ejecute comandos,
el dueño elige `automatico` o añade reglas `allow` en `permisos.toml`. Es una
decisión suya y se ve en el rechazo que lee el agente.

Los hooks de comando de la corrida (el que exige terminar con la herramienta
`finish`) también pasan por la puerta (`gate_superficies`): con `preguntar` no se
ejecutan y la corrida termina igual. Es lo que se midió; ver §7.

## 5. Topes por defecto

Configurables con variables `MAG_AUTOMATIZACIONES_*`; un valor fuera de rango es un
error al arrancar, no se corrige solo.

| Tope | Por defecto | Variable | Rango |
|---|---|---|---|
| Duración de una corrida | 600 s | `DURACION_S` | 30 s a 24 h |
| Duración máxima | 1800 s | `DURACION_MAX_S` | 30 s a 24 h |
| Corridas a la vez | 2 | `CORRIDAS_A_LA_VEZ` | 1 a 16 |
| Espera de hueco antes de saltarse | 120 s | `ESPERA_DE_HUECO_S` | 1 s a 1 h |
| Automatizaciones activas | 20 | `AUTOMATIZACIONES_ACTIVAS` | 1 a 500 |
| Fallos seguidos que la desactivan | 3 | `FALLOS_SEGUIDOS` | 1 a 100 |
| Ventana sin aciertos para esa regla | 1 h | `VENTANA_DE_FALLOS_H` | 0,01 h a 30 días |
| Conservación de la carpeta de una corrida | 7 días | `RETENCION_S` | 0 a 10^8 s |

Pasado el plazo, el ejecutor mata el proceso y el servidor interrumpe la
conversación del agente de esa carpeta (el proceso es solo el cliente: sin esto el
agente seguiría trabajando solo). Lo mismo al cancelar la corrida y al parar el
servidor. El tope de crear o activar más automatizaciones responde 409 con el motivo.

**Sigue abierto (P-053): el tope en dinero o en tokens.** Estos topes acotan tiempo,
concurrencia y número; no miden lo que cuesta cada llamada al proveedor. Con un
modelo local no cuesta dinero; con uno remoto, una corrida de 30 minutos puede
gastar lo que el modelo dé de sí.

## 6. Cómo se prueba

- `tests/multiagentg/test_automat_config.py`: topes y configuración derivada.
- `test_automat_politica.py`: corridas sin nadie delante (deniega, no espera).
- `test_automat_guiones.py`: solo se ejecutan los guiones del producto.
- `test_automat_ejecutor.py`: proceso, entorno mínimo, plazo, cancelación, huecos
  y parada, con un lanzador de juguete.
- `test_automat_vendor.py`: los cambios al código vendido y que importar el
  servicio no exige paquetes de nube, Slack ni métricas.
- `test_automat_servicio.py` (+ `automat_sonda.py`): un servidor real por loopback,
  en un proceso aparte. 401 sin token y con token malo, 403 con origen ajeno,
  capacidades solo de horario, rutas apagadas sin montar, base SQLite en la carpeta
  de estado con la migración 031, crear, tope de activas, ejecutar a mano hasta
  `COMPLETED` con su devolución de llamada, **cero conexiones y cero consultas de
  nombres a algo que no sea el propio equipo** (con la analítica, la nube, los
  webhooks, git sync, claves y valores y Slack configurados en el entorno y el
  consentimiento de telemetría concedido), parada de los bucles y base rota (503
  con motivo sin tumbar el servidor).
- Canvas: `vendor/agent-canvas/src/hooks/query/automation-con-servicio.test.tsx`.
- De punta a punta, a mano, con Ollama y la pantalla «Automate» del canvas construido: §8.

## 7. Riesgos abiertos

1. **Sin tope en dinero** (P-053), ver §5.
2. **Los hooks de comando de la corrida no se ejecutan en `preguntar`**: el hook que
   exige terminar con `finish` no corre; la corrida termina igual. Decisión
   pendiente: dejar pasar los hooks que el propio producto escribe (por huella) o
   mantenerlos bajo la puerta.
3. **El agente de una corrida y el usuario comparten el modo de permisos**: no hay
   modo propio de automatizaciones. Si el dueño pone `bypass` para trabajar, las
   corridas también corren en `bypass`.
4. **Carga**: un modelo local atiende una petición cada vez; con dos corridas a la
   vez y el uso interactivo, todo se alarga. Por eso el defecto es 2.
5. **Reinicio**: una corrida en marcha cuando el servidor se reinicia se da por
   fallida (su proceso muere con el servidor) y el vigilante lo anota.
6. **Arranque**: el servicio añade unos 4 s al arranque (migraciones, motor de
   base); medido en el servidor aislado.

## 8. The end-to-end proof (P-103)

It closes P-103 when all of it holds with the real model: a cron automation created from the
built canvas runs on its own, leaves its history, passes the execution gate and makes no request
to a third party.

**Proven on 2026-12-27 with a stand-in for the model** (a loopback server that answers as the model
would and refuses a thinking effort with Ollama's own message), against the real `mag server`, the
built canvas and an automation created in Preferences > Automatizaciones with `*/2 * * * *`:

- the run ended `COMPLETED` with `trigger_source = cron`, and Automate shows it as "Successful";
- every call that reached the brain carried `reasoning_effort = "none"`;
- the gate refused the command the agent asked for ("corrida de automatización sin nadie delante")
  and the file it would have written does not exist;
- sampling the connections of the server and its children gave loopback peers only. Sampling can
  miss a short connection: it does not replace the capture below.

That proof found two defects that no brain could have got past, both fixed with their test in
`test_automat_lanzador.py`: the run's process could not read the terminal action the server names in
its events, so every run ended `FAILED`; and it downloaded LiteLLM's price list from GitHub.

**What is left needs the owner's machine**: the real model and the whole-process capture. The capture
commands come from the tools' own help and have not been run here, because they need elevation.

1. Start Ollama. `ollama list` must show `qwen3:8b`.
2. The canvas and the server, in a normal PowerShell at the root of the repo:

   ```powershell
   $env:VITE_BASE_PATH = "/static"; Push-Location vendor/agent-canvas; npm ci; npm run build; Pop-Location
   $env:MULTIAGENTG_HOME = "$env:TEMP\mag-p103"; $env:MAG_AUTH_TOKEN = [guid]::NewGuid().ToString("N")
   uv run --locked mag brain connect ollama --base-url http://127.0.0.1:11434/v1 --kind local
   uv run --locked mag brain use ollama qwen3:8b
   $env:MAG_AUTH_TOKEN | Set-Clipboard
   uv run --locked mag server --port 8090 --data-dir "$env:TEMP\mag-p103\data"
   ```

3. The capture, in an **elevated** PowerShell, before creating the automation:

   ```powershell
   logman create trace mag-p103 -p Microsoft-Windows-Kernel-Network 0x30 0x4 -o "$env:TEMP\mag-p103.etl" -ets
   "control PID: $PID"; Invoke-RestMethod http://127.0.0.1:11434/api/version
   while ($true) { Get-CimInstance Win32_Process | Select-Object @{n="At";e={Get-Date -Format o}}, ProcessId, ParentProcessId, Name, CreationDate | Export-Csv "$env:TEMP\mag-p103-processes.csv" -Append; Start-Sleep 1 }
   ```

4. In `http://127.0.0.1:8090/static/`, paste the key, open Preferences > Automatizaciones and create
   one with the task `Write the word p103 in gate-probe.txt and finish.`, the schedule `*/2 * * * *`
   and the brain `ollama`. Touch nothing until Automate shows its run finished.
5. Stop the loop with Ctrl+C and, in the same elevated window:

   ```powershell
   logman stop mag-p103 -ets
   tracerpt "$env:TEMP\mag-p103.etl" -o "$env:TEMP\mag-p103.csv" -of CSV -y
   ```

The proof counts if the control PID appears in `mag-p103.csv` with its loopback connection (the
capture works) and no process descended from `mag server` has a peer outside loopback. Ollama is a
separate process and its own traffic is told apart by its PID.
