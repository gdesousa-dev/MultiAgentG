# Runner propio de CI

Las puertas de calidad (`.github/workflows/tests.yml`) corren en un runner de
GitHub Actions **self-hosted** en Windows, con las etiquetas
`self-hosted, windows, x64, mag-ci`. Así la verificación no depende de los
minutos ni del estado de facturación de los runners de GitHub (P-012).

## Qué corre y qué no

| Workflow | Runner | Nota |
|---|---|---|
| `CI` (`tests.yml`) | propio | las siete puertas: supresiones, `ruff format`, `ruff check`, `ty`, `pytest`, `canvas` y `dependencias` |
| `loop-post-pr` | propio | solo manual (`workflow_dispatch`) |

El job `dependencias` ejecuta `scripts/auditar_dependencias.py`: `pip-audit`
(versión fijada) sobre el lock de Python y `npm audit --omit=dev` sobre el del
canvas; falla si queda un aviso sin aceptar con motivo en
`scripts/auditoria_excepciones.toml`. Consulta PyPI y el registro de npm, los
mismos de donde ya se descargan los paquetes. Sustituye a Dependabot.

El job `canvas` ejecuta `npm ci`, `npm run typecheck` y `npx vitest run` en
`vendor/agent-canvas` con Node 24.14.1 fijado (`actions/setup-node` por SHA, la
misma versión que instala `scripts/install-mag.ps1`): el runner no necesita Node
preinstalado, pero sí salida a la red para bajarlo. Sin telemetría a terceros
(`NEXT_TELEMETRY_DISABLED`, `DO_NOT_TRACK`, `npm_config_fund`, `npm_config_audit`,
`npm_config_update_notifier`).

Los jobs de `CI` no se ejecutan en PRs que vengan de un fork
(`head.repo.full_name == github.repository`): el código de un PR corre con los
permisos del usuario del runner.

## Instalación

1. **Usuario dedicado.** Crea un usuario local sin administrador (por ejemplo
   `mag-ci`) o usa una VM. No uses el perfil donde vive tu árbol de trabajo:
   allí hay `.env` y credenciales que el código de un PR podría leer.
2. **Requisitos en ese usuario:** `git`, PowerShell 7 (`pwsh`) y `sh` (Git for
   Windows) en `PATH`. Sin `sh` y `pwsh` parte de `tests/scripts` se salta.
   `uv` y Python los instala el propio workflow (`setup-uv` con la versión
   fijada en `CI_UV_VERSION`).
3. **Token de registro.** En GitHub: *Settings → Actions → Runners → New
   self-hosted runner*. Caduca a la hora y sirve una vez. Es una credencial:
   no lo pegues en ficheros ni en la línea de comandos.
4. **Registro.** Con ese usuario:

   ```powershell
   $env:MAG_RUNNER_TOKEN = "<token de registro>"
   .\scripts\instalar-runner.ps1
   ```

   El script descarga la versión fijada del runner, **verifica su sha256 antes de
   extraerlo** y lo registra con la etiqueta `mag-ci`. Sin administrador deja una
   tarea programada `mag-runner` que arranca al iniciar sesión
   (`Start-ScheduledTask mag-runner` para arrancarlo ya). Con `-Servicio` lo
   instala como servicio de Windows (exige una consola elevada); con `-Efimero`
   el runner se da de baja tras un job.
   El script también escribe `POWERSHELL_TELEMETRY_OPTOUT=1` en el fichero `.env`
   de la carpeta del runner (sin tocar las demás líneas, p. ej. las de proxy):
   PowerShell 7 manda telemetría salvo que esa variable valga 1 y el repo no
   lleva telemetría a terceros (P-074). El runner lee `.env` al arrancar y cada
   job hereda sus variables, así que hay que reiniciarlo (la tarea `mag-runner` o
   el servicio) si ya estaba en marcha al volver a ejecutar el script. Los dos
   workflows la repiten en su `env:`, de modo que un runner instalado a mano
   sin ese `.env` tampoco la envía durante un job.
5. **Ajustes del repo** (solo el dueño): *Settings → Actions → General → Fork
   pull request workflows*: **Require approval for all outside collaborators**, y
   protección de `main` exigiendo los checks de `tests.yml`.

## Instalación vigente (puesto del dueño, 2026-10-01)

**Decisión del dueño (2026-10-01):** el runner corre con el usuario del dueño,
montado igual que los demás runners de esa máquina, en vez del usuario
dedicado del paso 1. El usuario dedicado queda como alternativa más estricta.

- **Dónde:** `D:\ci\runners\mag`, runner `mag-ci-HOSTNAME`, etiquetas
  `self-hosted, Windows, X64, mag-ci`, versión 2.337.0 extraída del ZIP ya
  descargado en `D:\ci\descargas` tras comprobar el mismo sha256 que fija
  `scripts/instalar-runner.ps1`. `.env` con `POWERSHELL_TELEMETRY_OPTOUT=1`.
- **Token de registro:** `gh api -X POST repos/gdesousa-dev/MultiAgentG/actions/runners/registration-token --jq .token`
  a una variable, y de ahí a `ACTIONS_RUNNER_INPUT_TOKEN`, que `config.cmd`
  lee sin que el token pase por la línea de órdenes; se limpia en un `finally`.
- **Tarea `mag-runner`:** al iniciar sesión, con el usuario del dueño y
  `RunLevel Limited`, sin límite de tiempo y 999 reintentos de arranque;
  lanza `powershell.exe -NoProfile -WindowStyle Minimized -Command "$env:Path = 'C:\Program Files\Git\bin;' + $env:Path; & .\run.cmd"`
  en `D:\ci\runners\mag`. La ventana va minimizada, no oculta: el antivirus
  del puesto deniega las tareas de inicio de sesión con `-WindowStyle Hidden`
  (medido el 2026-09-29 con los otros runners de la máquina). **Cerrar esa
  ventana mata el runner**; se relanza con `Start-ScheduledTask mag-runner`.
- **`sh` en `PATH`:** en Windows el runner no lee `.path` (solo lo usan
  `env.sh` y `runsvc.sh` de Linux) y aplica `.env` literal, sin expandir
  variables, así que una línea `PATH=` sustituiría el `PATH` entero. Por eso
  `C:\Program Files\Git\bin` se antepone en la propia tarea y el `PATH`
  global del usuario no se toca.
- **Frontera de confianza:** el runner ejecuta el código de los PR del propio
  repo con el usuario del dueño, que tiene acceso a su `.env`, a
  `MultiAgentG.gitcredentials` y a la sesión de `gh`. Permiso de escritura en
  el repo equivale a ejecutar código como el dueño en ese PC. Hoy lo acotan
  cuatro cosas: el repo es privado, no hay más colaboradores,
  `run_workflows_from_fork_pull_requests` vale `false` (API
  `actions/permissions/fork-pr-workflows-private-repos`, comprobado el
  2026-10-01) y está el `if:` de `tests.yml`. **Si el repo pasa a público o
  entra un colaborador, se da de baja el runner antes.**
- **Dar de baja:** `Unregister-ScheduledTask mag-runner`, parar los
  `Runner.Listener`/`Runner.Worker` de `D:\ci\runners\mag`, pedir el token de
  baja (`.../actions/runners/remove-token`), pasarlo por
  `ACTIONS_RUNNER_INPUT_TOKEN` a `config.cmd remove` y borrar la carpeta
  (la baja por esa variable no se ha probado todavía; si falla, `gh api -X
  DELETE repos/gdesousa-dev/MultiAgentG/actions/runners/<id>`).
- `scripts/instalar-runner.ps1` reproduce este montaje desde el 2026-10-01
  (P-098): el token llega a `config.cmd` por `ACTIONS_RUNNER_INPUT_TOKEN` en
  el alta y en la baja, `-Zip` usa un ZIP ya descargado (mismo sha256), y la
  tarea es la de arriba (`powershell.exe` minimizado, `-GitBin` antepuesto al
  `PATH`, `RunLevel Limited`, 999 reintentos). Para este puesto:
  `.\scripts\instalar-runner.ps1 -Directorio D:\ci\runners\mag -Zip D:\ci\descargas\actions-runner-win-x64-2.337.0.zip`.
  Falta probarlo de verdad (dar de baja y volver a registrar).

## Comprobar que funciona

```powershell
gh workflow run CI
gh run watch
```

Un run sano tiene los cuatro jobs de la matriz con pasos que avanzan. Un job con
0 pasos y fallo en segundos indica que GitHub no lo arrancó (facturación), no
que el workflow esté mal: léelo en las anotaciones del check-run.

## Ronda post-PR

`loop-post-pr` (manual) necesita saber qué cambió el PR: un checkout de CI está
limpio y, sin refs, `mag loop-post-pr` solo mira lo no commiteado (alcance de 0
ficheros, P-061). Por eso `base` es obligatoria y `head` opcional (vacía =
`HEAD`); el checkout trae todo el historial, así que sirve cualquier ref que
exista en el clon (las ramas remotas como `origin/main`, no `main`):

```powershell
gh workflow run loop-post-pr -f pr=17 -f base=HEAD^1      # tras un merge: lo que trajo el PR
gh workflow run loop-post-pr -f pr=17 -f base=origin/main -f head=origin/feat/x
```

La ronda imprime `alcance: N ficheros (base...head)`; si dice
`cambios sin commitear`, las refs no han llegado.

## Mantenimiento

- **Subir de versión del runner:** cambiar `$RunnerVersion` y `$RunnerSha256` en
  `scripts/instalar-runner.ps1` a la vez (el hash lo publica GitHub en las notas
  de la release) y volver a ejecutarlo.
- **Dar de baja:** con un token de baja en `MAG_RUNNER_TOKEN`,
  `.\scripts\instalar-runner.ps1 -Quitar`.
- **Persistente frente a efímero:** un runner persistente comparte disco entre
  jobs. Vale para un repo privado con colaboradores de confianza; para código de
  terceros usa `-Efimero` sobre una VM limpia.
