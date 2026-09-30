# Runner propio de CI

Las puertas de calidad (`.github/workflows/tests.yml`) corren en un runner de
GitHub Actions **self-hosted** en Windows, con las etiquetas
`self-hosted, windows, x64, mag-ci`. Así la verificación no depende de los
minutos ni del estado de facturación de los runners de GitHub (P-012).

## Qué corre y qué no

| Workflow | Runner | Nota |
|---|---|---|
| `CI` (`tests.yml`) | propio | supresiones, `ruff format`, `ruff check`, `ty`, `pytest` |
| `loop-post-pr` | propio | solo manual (`workflow_dispatch`) |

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
