# Plan: de la rama actual a la primera prueba de instalación

> Objetivo del dueño (2026-10-05): una aplicación de escritorio funcional, con
> todas sus funcionalidades andando, los problemas en curso arreglados y los
> planes pendientes ejecutados, hasta dejar todo listo para la primera prueba de
> instalación. Este plan es la lista de control; cada línea se tacha con la
> evidencia de su verificación (comando y resultado), no con una opinión.

## 1. Qué es «listo para la primera prueba»

La prueba la hace el dueño en un Windows limpio (o en su equipo), con el
instalador `setup-MultiAgentG-online-<versión>.exe`. Está listo cuando:

1. El instalador se compila desde el repo y dice la versión del producto.
2. Instala sin intervención más allá de sus preguntas, y cada fase es
   reanudable.
3. Deja un acceso «MultiAgentG» que abre **la ventana de la aplicación** (no un
   navegador), con el motor arrancado y la interfaz autenticada.
4. Dentro de la ventana se puede, de punta a punta: elegir un cerebro (local u
   OpenAI-compatible), abrir una carpeta, mandar una instrucción, ver al agente
   trabajar en vivo y aprobar o negar sus acciones.
5. Cerrar la ventana no deja procesos huérfanos; volver a abrirla funciona;
   reinstalar o actualizar no pierde datos; desinstalar quita solo lo que se
   instaló.
6. No sale ninguna telemetría a terceros; ningún secreto queda en claro en el
   registro, en variables persistentes ni en logs.

## 2. Lo medido el 2026-10-05 (puesto del dueño, Windows 11)

| Hallazgo | Evidencia | Estado |
|---|---|---|
| La raíz del servidor y `mag server --app` llevaban a `/static/index.html` y la ventana quedaba vacía (`No route matches URL`) | `mag server` real + canvas compilado con `VITE_BASE_PATH=/static`, abierto en un navegador | arreglado (`12afc7a7`) |
| El canvas pregunta por un «consentimiento de datos anónimos» y su interruptor salía activado por defecto, aunque el producto no manda telemetría | misma prueba en el navegador; `telemetry-consent-banner.tsx`, `app-settings.tsx` | arreglado: sin telemetría activa no se pregunta ni se ofrece |
| Sin clave de sesión inyectada, el canvas dice «No backend is configured» | navegador sin `window.__AGENT_CANVAS_SESSION_API_KEY__`; con ella detecta el backend «Local» en el origen | arreglado: el shell la inyecta (`05cd19bd`) |
| La app de escritorio lanzaba el servidor sin token, con el puerto 8082 fijo, y `Child::kill` no mataba a los procesos nietos | `desktop-tauri/src/main.rs` | arreglado (`05cd19bd`); el `.exe` real: motor listo a los 20 s, ventana autenticada, al cerrar no queda ningún proceso, una segunda instancia termina sola |
| F8 ejecutaba `cargo tauri build` sin `tauri-cli` y copiaba el instalador NSIS como si fuera la app | `scripts/install-mag.ps1` | arreglado (`0aad02a2`): la ventana viene compilada dentro del setup; F8 escribe `app.json` |
| Los accesos del instalador abrían `mag server --app` (navegador), no la ventana | `installer/install-mag-online.iss` `[Icons]` | arreglado (`0aad02a2`) |
| El servidor tarda unos 15 s en arrancar | log de arranque del 2026-10-05 | la ventana de carga espera y avisa a los 25 s; el motor tiene 180 s de plazo |
| `GET /api/settings` daba 503 («OH_SECRET_KEY is not configured») y el canvas no podía arrancar una conversación; el vendor guardaba sus secretos en claro | log del servidor y consola del navegador | arreglado (`06048c62`): clave propia protegida con DPAPI |
| El paso «Set up your LLM» preseleccionaba OpenAI y la pantalla principal decía «Your LLM isn't set up yet» aunque el cerebro elegido era Ollama | navegador, servidor real con Ollama | arreglado (`2746ee8a`): el cerebro de mag es el LLM del agente |
| El canvas pedía a terceros: registro de npm («New Version Available 1.24.0»), Google Fonts y logos de simpleicons | peticiones de red de cuatro pantallas | arreglado (`44c7250f`): cero peticiones fuera de 127.0.0.1 |
| El agente trabajaba en `C:\Users\<usuario>\workspace\...` o dentro del checkout del programa | pantalla «Workspace: …» de una conversación real | arreglado (`587d391f`): el servidor trabaja desde su carpeta de estado |
| F1 con fuente local no copiaba nada (`Copy-Item -LiteralPath <dir>/*`) y una marca de fase vieja hacía correr la siguiente tras un fallo | ejecución de las fases con un perfil de usuario falso | arreglado (§3, B) |
| La clave del proveedor quedaba en `.env` y en `setx`, y el token de la prueba final en `install.log` | lectura de F6 y F7 | arreglado (`2db3fe17`, `0aad02a2`): almacén protegido, nada en el registro ni en el log |

## 3. Trabajo, en orden

### A. La ventana de escritorio (Tauri)

- A1. Puerto libre elegido al arrancar (no el 8082 fijo) y token aleatorio
  generado por el shell.
- A2. El shell lanza `mag server` con `MAG_AUTH_TOKEN` en el entorno del hijo,
  espera a que responda, y entonces lleva la ventana a
  `http://127.0.0.1:<puerto>/static/`, con un script de inicialización que fija
  `window.__AGENT_CANVAS_SESSION_API_KEY__`, `__AGENT_CANVAS_DO_NOT_TRACK__` y
  el token de las pantallas propias. El servidor **no** inyecta el token en
  `index.html`: cualquier proceso local, incluido el agente, podría leerlo.
- A3. Pantalla de carga local mientras arranca el motor, y de error con la ruta
  del log si no arranca o si se cae.
- A4. Un objeto de trabajo de Windows con «matar al cerrar»: al salir la ventana
  mueren el servidor y todo lo que lanzó, también si el shell cae.
- A5. Una sola instancia: abrir una segunda enfoca la primera.
- A6. Dónde está el motor (repo + python del venv): un fichero
  `~\.multiagentg\app.json` (la carpeta de estado de mag) que escribe el
  instalador, en vez de variables de entorno persistentes con `setx`.
- A7. Compilación `release` con `cargo build --release` (sin `tauri-cli` ni
  NSIS) y prueba de la ventana abierta de verdad.

**Hecho (A1 a A7)** en `05cd19bd`: 19 pruebas Rust, `clippy -D warnings`, release
de 8,6 MB y el `.exe` real probado (ver §2). Falta repetir con el `.exe` final la
pantalla de error dentro de la ventana y la conversación con Ollama (§3, C).

### B. Instalador (`install-mag.ps1` + `install-mag-online.iss`)

- B1. F8: compila (o recibe ya compilado) el `.exe` de la ventana, lo deja en
  una ruta fija, escribe `app.json` y crea los accesos a **ese** `.exe`.
- B2. `[Icons]` y deep link `mag://` apuntan a la ventana.
- B3. P-036: reinstalar, actualizar y desinstalar sin perder datos ni borrar un
  clon del usuario; parar la app antes de actualizar; limpiar marcas de fase.
- B4. P-029: referencia fijada (tag o commit) y hash del script verificado por
  el `.iss`; sin `main` móvil.
- B5. P-030: la clave del proveedor y la de los secretos del servidor no quedan
  en claro (ni `setx`, ni `.env`, ni log).
- B6. P-037: una sola versión del producto en `pyproject.toml`, `.iss`,
  `tauri.conf.json` y `Cargo.toml`.
- B7. Compilar el `.iss` con Inno Setup y comprobar el `.exe` resultante.

### C. Funcionalidades de punta a punta

Cada una se prueba con el servidor real y el canvas en un navegador, con un
LLM real (Ollama) y con el falso de `tests/multiagentg/servidor_falso.py`:

- C1. Cerebros: alta, descubrimiento de modelos, cambio, failover, `/v1`.
- C2. Conversación: crear, escribir, ver al agente en vivo, parar, reanudar.
- C3. Confirmaciones: aprobar y negar acciones del agente en los tres modos.
- C4. Ajustes: permisos, hooks, skills locales, MCP, atajos, tema.
- C5. Archivos y git de la carpeta de trabajo.
- C6. Bóveda y secretos tras reiniciar el servidor.

### E. Servicio de automatizaciones (decisión del dueño, 2026-10-05)

La interfaz de automatizaciones del canvas necesita su servicio, que `mag server`
no tenía. El dueño pidió integrarlo antes de la primera instalación, como parte
del mismo objetivo. Se hace en modo local (un agente local fijo, SQLite en la
carpeta de estado, sin sandboxes de nube), y su diseño, lo que se deja inerte y
los topes de ejecución van en `docs/plans/PLAN-AUTOMATIZACIONES.md`. Es P-103.

- E1. El servicio dentro del producto: vendido con sus avisos de licencia,
  montado detrás de `mag` con la misma clave de sesión y su ciclo de vida
  (planificador, despachador, vigilante) arrancando y parando limpio.
- E2. Las corridas usan el Python del propio producto: nada se instala desde la
  red en cada ejecución.
- E3. Las corridas sin nadie delante pasan por la puerta de ejecución y tienen
  topes (duración, concurrencia, fallos seguidos).
- E4. Cero peticiones a terceros desde el servicio.
- E5. «Automate» funciona de punta a punta en la ventana: crear una
  automatización de cron con el cerebro local, ejecutarla, ver su historial.

### D. Problemas abiertos

Los de `PROBLEMAS.md` que pesan en la prueba, por gravedad y sin esperar al
dueño cuando hay una opción por defecto razonable (se anota como decisión del
agente en `MEMORIA.md`, que el dueño puede cambiar en una línea): P-025, P-029,
P-030, P-036, P-037, P-044, P-053, P-075 y el resto por orden.

## 4. Decisiones que toma el agente por la orden del dueño

Se anotan en `MEMORIA.md` («Decisiones tomadas por los agentes, pendientes de
validar») según se toman.

## 5. Qué hace el dueño en la primera prueba

Después de fusionar el PR de la fase (el setup clona de `origin` el commit con
que se compiló, así que ese commit tiene que estar subido):

1. Desde `main` al día: `powershell -File scripts\build-setup.ps1`. Compila la
   ventana (`cargo build --release --locked`), fija el commit actual como
   versión a instalar, ejecuta Inno Setup y escribe el sha256 del instalador.
   Resultado: `installer\Output\setup-MultiAgentG-online-<versión>.exe`.
2. Ejecutarlo. Hace una sola pregunta (cerebro local, API o ambos) y después
   corre las fases F0 a F8 con barra de progreso. Con cerebro local baja Ollama
   y el modelo (varios GB): es lo que más tarda.
3. Al terminar, abrir el acceso «MultiAgentG» del escritorio o del menú Inicio:
   debe abrirse **la ventana** (no un navegador), tardar unos 20 s en tener el
   motor y mostrar el canvas ya autenticado y con el cerebro elegido.
4. Mirar: mandar al agente «crea hola.txt con "hola mundo" y enséñame su
   contenido»; ver que trabaja en vivo, que pide permiso cuando toca y que el
   fichero aparece en la carpeta de trabajo; cerrar la ventana y comprobar en el
   Administrador de tareas que no queda ningún `python` ni `mag` de MultiAgentG;
   volver a abrirla; abrir una segunda copia (debe enfocar la primera).
5. Probar el ciclo de P-036: ejecutar el setup otra vez encima (actualiza sin
   preguntar y sin perder el cerebro ni las claves) y desinstalar desde
   «Aplicaciones» contestando «no» y luego «sí» a conservar la configuración.

Qué mirar si algo falla, en este orden: `%USERPROFILE%\.multiagentg\install.log`
(las fases del instalador, con la fase que falló), `motor.log` y `shell.log` de
la misma carpeta (el servidor y la ventana) y `mag doctor`. Una fase fallida se
puede repetir sola: `powershell -File "{app}\motor\install-mag.ps1" -Phase F<n>`.

Riesgos que la prueba puede sacar (ver `PROBLEMAS.md`): el repositorio es
privado, de modo que F1 necesita credenciales de git en un equipo limpio
(P-029); el setup no está firmado y Windows avisará (P-029); nada de esto se
ha ejecutado aún en un equipo sin herramientas previas (P-025, P-036).

## 6. Cierre

Todas las puertas en verde en local y en la CI del PR de la fase, `HANDOFF.md`
y `MEMORIA.md` al día, el instalador compilado y la lista de arriba.
