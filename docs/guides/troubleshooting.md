# Troubleshooting `mag`: service, health and logs

This page is for the person using the product, not for whoever built it. Every step below was
run before it was written, and what the page says you will see is what the command printed.
Nothing here asks you to edit a file inside the state folder, and nothing here asks you to
paste a key.

Four commands answer four different questions, in this order:

| Question | Command |
|---|---|
| Is this machine a place where `mag` can run? | `mag doctor` |
| Can `mag` talk to the brain it was configured with? | `mag health` |
| Is the background service of this user up? | `mag service status` |
| Is the local server up, and what did it write? | `curl http://127.0.0.1:8082/api/server_info`, then section 4 |

If you only have a minute: run `mag doctor` and read the line that is not `[ ok ]`. The hint
under it (`->`) is the action the product suggests, and the exit code is what a script sees:
`0` when nothing failed, `1` when a check failed. A `[warn]` or a `[skip]` never fails the
command: a fresh install with no coding agent and no local Ollama is a normal state.

## 1. Is the environment sane? `mag doctor`

`mag doctor` runs six checks and repairs nothing: the Python version, whether the server port
is free, whether the state folder exists and accepts a write, whether another instance holds
the single-instance lock, which coding agents are on `PATH`, and whether a local Ollama
answers on its usual port.

```
$ mag doctor
[ ok ] python       Python 3.14.0
[ ok ] puerto       127.0.0.1:8082 libre
[ ok ] estado       C:\Users\<you>\.multiagentg
[ ok ] instancia    lock disponible
[ ok ] agentes      aider, claude, opencode
[skip] ollama       no hay nada en 127.0.0.1:11434
             -> Opcional. Solo si quieres ejecución 100% local.

6 comprobaciones, 0 con error.
```

What each line is for:

| Line | When it is not `[ ok ]` |
|---|---|
| `python` | the interpreter is older than 3.14: install a newer one and recreate the environment. |
| `puerto` | something else holds that port. Check it with `--port`, and start the server on another one (`mag server --port 8100`). |
| `estado` | the state folder cannot be written: permissions, or a `MULTIAGENTG_HOME` that points somewhere unwritable. |
| `instancia` | another `mag` seems to be running (`[warn]`, not a failure): `mag` has no `stop` command, and the lock is released by closing the process or the window that holds it. |
| `agentes` | no coding agent on `PATH`. Install one with `mag install-agent <name>`; nothing needs it to run. |
| `ollama` | nothing listens on 11434. Optional: only needed for fully local execution. |

Below the checks, the same command prints the configuration in force: the state directory,
the database, every configuration file it reads and the merged rule set. That block is
described in [`doctor-diagnostics.md`](doctor-diagnostics.md); what fails on a machine, and
why, is described in [`environment-and-tests.md`](environment-and-tests.md).

Two flags worth knowing when something looks wrong:

- `mag doctor --port <port>` — check the port you actually want, not the default one.
- `mag doctor --proyecto <dir>` — a project with a `.mag` folder contributes its own rules and
  preferences; without the flag the doctor reports only the installation's layer.

A real one, taken with a server already listening on 8099:

```
$ mag doctor --port 8099
[ ok ] python       Python 3.14.0
[fail] puerto       127.0.0.1:8099 no disponible (An attempt was made to access a socket in a way forbidden by its access permissions)
             -> Libera el puerto o usa --port. Ejemplo: mag server --port 8100
...
6 comprobaciones, 1 con error.
```

## 2. Is the brain answering? `mag health`

`mag health` asks every profile in `brains.toml` for its model list (`GET {base_url}/models`),
waits `--timeout` seconds per profile (5 by default) and then prints the failure registry the
router keeps in `mag.db`. It spends no tokens.

The two failures you will actually meet, as printed:

```
$ mag health
[fail] local        qwen3:8b: inalcanzable: conexión rechazada [por defecto]
             -> ¿Está en marcha? Revisa el base_url del perfil.

1 comprobaciones, 1 con error.
Registro de fallos (mag.db): ningún fallo activo.
```

`[por defecto]` marks the profile the router uses when nothing says otherwise. "conexión
rechazada" means nothing answered on that address and port: the local model server is not
running, or the profile's `base_url` points at the wrong one. Fix it with
`mag brain connect <name> --base-url <url>`, not by editing `brains.toml` by hand.

```
$ mag health            # with an empty state folder (MULTIAGENTG_HOME pointing at a new directory)
[fail] cerebros     no hay brains.toml en C:\Users\<you>\estado-vacio
             -> Conecta uno con `mag brain connect <nombre> --base-url <url>`.

1 comprobaciones, 1 con error.
```

When the registry has entries, the last lines list them as
`<provider>/<model>: <state> (fallos=<n>, reintento en <n> s, último error: <reason>)`: that is
the failure registry the router leaves in `mag.db`. `mag reset` (or `mag health
--purge-expired`) returns the already-expired entries to `ok` immediately; it does not touch
`brains.toml`.

## 3. Is the service up? `mag server`

The server listens on `127.0.0.1` and authentication is always on. The session token does not
travel by command line, by environment or by disk: whoever launches it writes one frame into a
pipe on the server's standard input and closes it. A terminal start has no such pipe, so it
refuses — and says so, rather than generating a token nobody can use:

```
$ mag server
Error: sin token de sesión. Entrégalo por el canal privado —una tubería en la entrada
estándar, que es como lo hace la ventana del producto— o, solo en compatibilidad con
lanzadores antiguos, por la variable de entorno MAG_AUTH_TOKEN; nunca por la línea de
órdenes ni por el disco del estado (P-075).
```

Starting it properly (from the product's own window, or from a launcher that writes the frame)
prints the banner and then serves:

```
MultiAgentG server en http://127.0.0.1:8099 (auth activa, vendor=sí, telemetría=none, /api/* + /v1/*)
  epoch=7003f948... cursor=0 db=C:\Users\<you>\.multiagentg\mag.db
INFO:     Uvicorn running on http://127.0.0.1:8099 (Press CTRL+C to quit)
```

`vendor=sí` means the vendored agent server mounted, so `/api/*` answers. If that line said
`vendor=stub 3.11` instead, the vendored server did not import and only `/v1/*` and `mag`'s own
routes exist: that is a dependency problem, not a configuration one.

The first probe needs no credentials, which is what makes it useful from anywhere:

```
$ curl http://127.0.0.1:8099/api/server_info
{"title":"MultiAgentG Agent Server","version":"6.2.113","vendor_available":true,
 "vendor_error":false,"bind":"127.0.0.1","auth":"bearer+loopback","telemetry":"none",
 "persistence":"FileStore (vendor) + SqliteStore epoch/cursor"}
```

That single answer says the four things a report needs: which version is running, that it binds
to loopback only, that authentication is on (`bearer+loopback`) and that nothing is sent
anywhere (`telemetry":"none"`). Everything else needs the session token as a bearer header;
without it the server answers `401`, which is the correct behaviour and not a failure:

```
$ curl http://127.0.0.1:8099/api/logs                        # no token
{"detail":"Not authenticated"}                              # HTTP 401
```

Two more service symptoms, and where they are diagnosed:

| Symptom | Where you see it |
|---|---|
| the port is taken | `mag doctor --port <port>` says `[fail] puerto` and suggests another one |
| the service is up but the interface will not load | `curl http://127.0.0.1:<port>/api/server_info`: if this answers and the page does not, it is the browser or the built interface, not the server |

### The background service: `mag service`

`mag service` runs that same server without a terminal: one per user and state folder, on
`127.0.0.1:8082`, with authentication on. It installs nothing in the operating system: it does
not come back after a reboot by itself, and it asks for no elevation. Only `MULTIAGENTG_HOME`
chooses another state folder; there is no option for the host or the port.

| Command | What it prints | Exit code |
|---|---|---|
| `mag service status` | one word: `running`, `stopped`, `failed` or `unmanaged` | `0` for the four |
| `mag service start` | the credential frame, and nothing else | `0`; `1` if it was already running |
| `mag service stop` | `stopped`, also when it already was | `0` |
| `mag service restart` | a new credential frame | `0` |

When a command cannot do its job it prints one `error: ...` line on the error output and exits
with `1`. A command that is written wrong exits with `2`.

**The frame is a secret.** `start` and `restart` only work typed in a terminal: they ask there
and go on when you answer `yes`; with the input or the output redirected they change nothing and
exit with `1`. They answer with one line,
`mag-canal-v1 {"token":"...","approval":"..."}`: the session token and the approval credential of
this run. It is printed once and kept nowhere, neither on disk nor in the log, so whoever starts
the service has to hand it to the client that will use it. If it is lost, `mag service restart`
makes another one; the conversations stay.

What the four states mean:

- `running`: the process that `start` launched is alive and answers as itself.
- `failed`: it was launched and it is not there any more, or it does not answer. If it is gone,
  the next `status` says `stopped`. If it is alive and does not answer, `stop` still ends it.
- `unmanaged`: a server that `mag service` did not launch, such as the product's window, is using
  this state folder. No service command stops it: close it where it was opened.
- `stopped`: nobody is using this state folder.

A state folder has one server at a time. While the window is open `start` refuses, and while the
service runs a second `mag server` on the same folder refuses too; neither one closes the other.
If you open the window while the service is running, it says so and offers to stop it: the
window cannot use the service yet, because its credentials were handed to whoever started it.

`stop` ends only the process that `start` launched, which it recognises by its start instant and
its instance, never by its number alone. It asks first, waits up to 60 seconds and only then
forces it. The request is `SIGTERM` on Linux and macOS, and on Windows a system event that only
your own user can signal. Either way the server closes in order and a stop takes a few seconds:
an agent that was working is paused, and its conversation is there when the service comes back.

`mag server set` and `mag server unset` also reach the service: the running worker is replaced
by a new process and the command ends when that one is serving. The service is the same one, so
the credentials of the last `start` or `restart` are still good. If the replacement does not come
up, the command says so and exits with `1`; nothing is killed, and `mag service status` tells
what is left.

What the service writes is in `logs/service.log` inside the state folder, without credentials;
at 5 MB the previous part stays as `service.log.1`. If a command answers that `daemon.json` is
not a valid service record, or that a process cannot be queried, nothing was touched: check that
no server is running and delete `daemon.json` from the state folder.

## 4. The logs

One folder per start, named with its UTC stamp, inside the state folder:

```
C:\Users\<you>\.multiagentg\logs\20261127T044824\server.log
```

The first line of a run is its own start, as JSON, one line per event
(`ts`, `ambito`, `mensaje`, `extra`):

```
{"ts": "2026-11-27T04:48:24+00:00", "ambito": "server", "mensaje": "arranque", "extra": {"port": 8099}}
```

Read the tail of a run from the shell:

```powershell
Get-Content "$env:USERPROFILE\.multiagentg\logs\<run>\server.log" -Tail 20
```

or, with the server running, ask it — with the session token, because it is the service's own
log:

```powershell
curl -H "Authorization: Bearer <session-token>" http://127.0.0.1:<port>/api/logs
```

which answers with the last 200 lines of the newest run as `{"tail": "..."}`.

To hand the logs to somebody, do not copy them line by line: ask the service for the
diagnostic zip. It answers `200 application/zip` with a file named
`mag-diagnostico-<seconds>.zip` that contains a manifest and the log files of every run — and
nothing else:

```
$ curl -H "Authorization: Bearer <session-token>" http://127.0.0.1:8099/api/diagnostico -o diag.zip
content-type: application/zip
$ unzip -l diag.zip
  manifest.json
  logs/20261127T044824/server.log
  logs/20261127T045602/server.log
```

The housekeeping is automatic and needs no command: a log file rotates at 5 MB (the previous
one stays as `.log.1`) and runs older than 7 days are deleted the next time the server starts.
If you want them gone now, `mag uninstall` without an agent name deletes only what the next
start recreates — and shows you the plan first:

```
$ mag uninstall --dry-run
[dry-run] Borraría de C:\Users\<you>\.multiagentg:
  mag.lock
  logs/
-> Ejecuta sin --dry-run para borrar. Con --purge se borra todo el estado.
```

`--purge` deletes the whole state folder (sessions, settings, secrets) and refuses to run while
an instance is alive. Sessions and settings are yours: deleting the lock and the logs is the
first thing to try, not `--purge`.

## 5. What to remove before you paste anything

A report is read by somebody who was not there, and it travels: an issue, a chat, a ticket. The
rule the product itself applies to every memory and to every tool argument is the one below
(`domain/secretos.py:hallazgos`): it names the **kind** of credential it saw and never repeats
the value. Run the same rule over your text before it leaves your machine:

```python
from multiagentg.domain.secretos import hallazgos

hallazgos("the text you are about to paste")  # `()` means nothing was recognised
```

It recognises four kinds, and you have to remove all of them:

1. **A provider key or an access token in a known shape.** `sk-…`, `ghp_…`/`gho_…`/`ghu_…`,
   `github_pat_…`, `AKIA…` (AWS), `xox…` (Slack), `glpat-…` (GitLab), `AIza…` (Google) and any
   JWT (`eyJ….eyJ….…`). If it is long, opaque and came from a provider's console, assume it is
   one even if this list missed its shape: paste the kind, never the value.
2. **An assignment with a credential in the value.** `api_key=…`, `token: …`, `secret=…`,
   `password=…`, `passwd=…`, `clave: …`, with a value of 8 characters or more — including the
   `NAME=value` lines of a `.env`, of a CI secret list and of anything `mag env export` wrote
   to a file. That file is a key file: do not attach it, do not paste it.
3. **A URL with the credentials inside it.** `https://user:password@host` reads like an address
   and is a credential. Replace it with the host, and say which credential it carried.
4. **The path of a file that holds credentials.** A real path ending in `.env`,
   `.gitcredentials` or `oh_secret_key.bin` (the vault the state folder keeps). The name of a
   file type is not a path: "read the .env" is fine, `C:\Users\<you>\.multiagentg\.env` is not.

The rule is pattern-based, so four things only you can catch also have to go:

- **Your own paths.** Replace `C:\Users\<you>\…` with `<state>` or `<repo>`. Your user name is
  in every path the doctor prints.
- **Addresses that are not public.** Internal hostnames, LAN IPs, the port and host of a
  brain that is not yours to expose, a base_url with a token in it.
- **Anything a conversation, a transcript or a workspace file contains.** The diagnostic zip
  holds logs, not transcripts (measured: manifest plus `logs/**`), but the text you paste
  around it can hold anything.
- **The session token, in any form.** It is not in the log files by design and it is never
  printed by `mag doctor`; if it appears in something you are about to send, that something is
  the problem.

Where a key belongs instead: the vault of the state folder, through
`mag secreto guardar <NAME>` (the value is read from standard input, never from an argument), and
`mag secreto lista` prints names only — never values.

## 6. The line to hand to the agent

Paste this, with your symptom in place of `<what you saw>`:

> **Debug this with the troubleshooting page:** read `docs/guides/troubleshooting.md` from this
> repository, run the steps in order, and paste here the commands and their real output with the
> redaction checklist of section 5 applied first. Do not edit anything inside the state folder.

## 7. Aggregate diagnostics (off unless you opt in)

The running server can give numbers about itself: never memory contents, prompts, variables or
paths of your code. Opt in with `[diagnostics]` in the state folder's `prefs.toml`:

```toml
[diagnostics]
enabled = true
```

A capture is of the whole server, so only the state folder and the system file decide: a
project's `.mag/prefs.toml` cannot switch it on, and it is not asked to switch it off.
`enabled = false` in the system file wins over everything.

```text
mag debug heap [--directory <absolute path on the server>] [--server http://127.0.0.1:<port>]
mag debug cpu  [--directory <absolute path on the server>] [--server http://127.0.0.1:<port>]
```

The session token is read from `MAG_AUTH_TOKEN`, removed from the command's environment and sent
only as a header. The command starts no server and prints one line with `path` and `format`;
`path` is a file of the server's machine, nothing is downloaded. The route behind it is
`POST /api/debug/heap-dump` or `POST /api/debug/cpu-profile`, with an optional `directory` query
parameter and no body. The CPU profile takes ten seconds; the server keeps answering meanwhile.

On Linux and macOS the running server also takes `SIGPROF` (CPU) and `SIGUSR1` (heap): the same
opt-in and check, written to the default folder, and the file name or the refusal in the server's
log. Windows has no such signals: use the command or the route.

| File | Format | Content |
|---|---|---|
| `heap-<pid>-<utc seconds>.heap.json` | `heap-json-v1` | collector counters, total size and count, and the 25 largest groups by `file.py:line` or `<redacted>` |
| `cpu-<pid>-<utc seconds>.cpuprofile` | `chrome-cpuprofile-v1` | 200 samples of every thread, one each 50 ms: function, `file.py` and line, or `<redacted>`; a profile viewer opens it |

The default folder is `diagnostics` in the state folder. A `directory` of your own has to be an
absolute path under your home or the state folder, through no link, and only you may have access
to it (mode `0700`; on Windows an access list with your account alone). A file is never
overwritten.

| Status | Meaning |
|---|---|
| 400 | the directory is refused, or the request has a body |
| 401, 403 | no session token, or one that does not cover the route |
| 403 `diagnostics are not enabled` | you have not opted in, or a layer switched it off |
| 403 `residency refused: …` | a secret is resident, or that it is not cannot be shown; the reason names the store and the variable, never a value |
| 409 | a capture of this kind is running, or the file name of this second is taken |
| 500 | the capture or the publication failed; nothing was written |

A capture is refused while a provider key, a conversation secret, a credential header or an
unlocked vault is in the server's memory. The server's own key and its session and approval
credentials are the only exceptions, and none of them is read.

The log export (`GET /api/diagnostico`, the download button of the interface) needs the same
opt-in and the same check, except that resident provider keys do not refuse it. It keeps masking
every log line. `mag logs export <file>` needs no opt-in and refuses a file that already exists.

### The desktop bundle

In the desktop app, `Diagnostics > Aggregate diagnostics` opens a page with one button. It writes
`desktop-<pid>-<utc seconds>.diagnostics.zip` in the `diagnostics` folder of the state folder and
shows the path and what each process gave. The archive never replaces a file.

| Entry | Content |
|---|---|
| `manifest.json` | `schema_version` 1, `created_utc`, `bundle_format` `aggregate-desktop-v1`, `outcome` and, per process, `status`, `reason` and the entry it wrote |
| `server/heap.json` | the server's heap document, under the opt-in and the check above |
| `rust/process.json` | the desktop process: `pid`, `rss_bytes`, `virtual_bytes`, and `user_cpu_ms` and `system_cpu_ms` used during `sample_interval_ms` (100); Windows and Linux |
| `webview/memory.json` | `used_js_heap_bytes`, `total_js_heap_bytes`, `js_heap_limit_bytes` of the diagnostics page |

An entry is there only when its process succeeded. `outcome` is `complete` or `partial`; when no
process gives anything there is no archive and the page says error.

| `reason` | Meaning |
|---|---|
| `ok` | the entry is there |
| `refused` | the server's opt-in is off or a secret is resident |
| `collision` | a capture of this second exists or one is running |
| `server_error`, `invalid_response` | the server failed, or its answer was not the file it should have written |
| `unreachable` | no engine of this window: not started, or the background service is in charge |
| `missing_fields` | this WebView has no `performance.memory` |
| `unsupported`, `unreadable` | the process numbers cannot be had on this system |

## What this page does not ask you to do

It does not ask you to open `mag.db`, `brains.toml`, `prefs.toml` or the vault in an editor, to
run SQL against them, to put a token in a command, or to send a file produced by
`mag env export`. Every step above is a command the product already has, and none of them
changes your configuration: `mag doctor` and `mag health` report, and only `mag reset`,
`mag uninstall`, `mag service` (except `status`) and starting a server act.