# Provider accounts: several per provider, one active

A provider can have **several accounts** —one per API key, per login, per
command that hands out a credential— and **one of them active**: the one that
answers for the profile at `mag server` start and at every `mag run`. Each
account declares **how its credential reaches the product** (`clave`, `oauth`,
`comando` or `entorno`), and no account ever puts that credential in an
argument, in a log or in a file in the clear.

The registry is `cuentas.toml` in the state folder, next to `brains.toml`.
The credentials live in the protected store the product already has for them
(ADR 0061, `mag secreto guardar`): this file names methods, variables and the
active account, and nothing else.

```toml
[cuentas.fake-openai]
activa = "personal"

[[cuentas.fake-openai.cuentas]]
nombre = "personal"
metodo = "clave"            # the key, kept in the protected store
env = "FAKE_OPENAI_API_KEY"

[[cuentas.fake-openai.cuentas]]
nombre = "trabajo"
metodo = "oauth"            # the token of a login flow, same protected store
env = "FAKE_OPENAI_API_KEY_TRABAJO"

[[cuentas.fake-openai.cuentas]]
nombre = "pass"
metodo = "comando"          # a command prints it every time; the gate decides
env = "FAKE_OPENAI_API_KEY_PASS"
comando = "pass show openai/personal"

[[cuentas.fake-openai.cuentas]]
nombre = "del-entorno"
metodo = "entorno"          # already in the environment of the process
env = "FAKE_OPENAI_API_KEY_ENV"
```

## The four methods

| Method | Credential | Where it lives | What runs |
|---|---|---|---|
| `clave` | an API key pasted once | the protected store (ADR 0061), filed under `env` | nothing |
| `oauth` | the token a login flow issued | the same protected store, filed under `env` | nothing |
| `comando` | whatever a command prints | nowhere: the command is the source of truth | the command, **after the gate authorizes it** |
| `entorno` | a variable of the environment | nowhere: it is already there | nothing |

Two of the four store nothing. The other two file their credential under the
variable the account names, and that name is **unique per account across every
provider**: the store files credentials by variable name, so two accounts
answering with the same variable would overwrite each other's secret.
Deleting an account deletes its stored credential with it —a secret nobody
points at is a secret nobody remembers to delete.

## The commands

```
mag cerebro auth add <proveedor> <nombre> --method clave --env VARIABLE
mag cerebro auth add <proveedor> <nombre> --method oauth --env VARIABLE
mag cerebro auth add <proveedor> <nombre> --method comando --env VARIABLE --command "pass show openai/personal"
mag cerebro auth add <proveedor> <nombre> --method entorno --env VARIABLE
mag cerebro auth list [proveedor]
mag cerebro auth activate <proveedor> <nombre>
mag cerebro auth rename <proveedor> <nombre> <nuevo>
mag cerebro auth remove <proveedor> <nombre>
```

- **`add`** with `clave` or `oauth` reads the credential from the **standard
  input** and never from an argument: an argument is visible in the process
  list of the machine (P-092), the same reason `mag secreto guardar` has. A
  `comando` account saves the command, and a command whose text carries a
  credential is refused: the key belongs to the standard input, with `clave`.
- The **first** account of a provider becomes its active one; the ones added
  after do not move it. `activate` moves it.
- `rename` moves an identity and nothing else: the method, the variable and
  the credential stay. `remove` deletes the account and its credential; if the
  deleted one was the active account, the first of the rest becomes active,
  and a provider left with no accounts leaves no table in the file.
- `list` shows provider, active account, method, variable and command. It
  never shows a credential, and the registry file never holds one.

## How the active account answers

The product reads a provider key in exactly one place: the **environment**, by
the variable the profile declares as `api_key_env`
(`brain_profiles.resolve_api_key`). So the account manager fills that
variable at start, and starts nowhere else:

- `mag server`: after `cargar_claves` puts the stored credentials in the
  environment (`presentation/cli.py`, `_persistencia_vendor`);
- `mag run`: with the run's workspace already registered as an unsupervised
  run space, and before the run's LLM is built
  (`agent_server/headless.py`, `_aplicar_cuentas`).

What the environment **already** has wins, like `cargar_claves`: the one who
starts the server decides. A provider without a variable in the environment
behaves as it always did —a profile with a missing key, which `mag brain
list`, `mag doctor` and the run already handle.

## The `comando` method and the gate

The command of a `comando` account runs **only after the execution gate says
so** (`agent_server/gate_ejecucion.autorizar_comando`), the same gate every
command surface of the product goes through, with the origin `cerebro` so the
confirmation tray names the surface that asks. The account manager itself
never imports the gate —that would be a cycle between the two components
(R5, `tooling/layers`)— and receives it as a port instead: whoever resolves a
credential passes `autorizar` in, and the adapter that wires the real gate to
it lives beside the gate (`agent_server/puerta_de_cuentas.py`). Without that
port a command account resolves to nothing: the account manager does not
decide over a command by itself. The three answers the gate gives:

- **allowed** (an `allow` rule in `permisos.toml`, or the `bypass` mode): the
  command runs, its standard output —stripped— is the credential, and it is
  exported under the account's variable.
- **denied** (a `deny` rule, which no mode negotiates): the command does not
  run and the variable is left alone; the reason is in the log.
- **asks** (`preguntar` with nobody who can answer —a `mag server` start, a
  headless `mag run`): the command does not run either. In a run space the
  refusal is the policy's own (`automatizaciones.politica`); at a server
  start the tray could confirm it later, but nothing re-runs it until the next
  start, so until then the account answers as a profile with a missing key.

A command that runs and prints nothing, or fails, leaves the account without
a credential and says so in the log. Nothing is stored in between resolutions:
the command is asked again the next time.

## What is never true

- No credential in `cuentas.toml`: the file holds names, methods, variables
  and commands (`domain.secretos.hallazgos` reads empty on it).
- No credential in the arguments of anything the product runs: `add` takes it
  from the standard input, and the credential command reads its value from
  its own output, which never travels as an argument.
- No credential in the logs: the warnings a command refusal produces name the
  account and the gate's reason, never the value.
- No credential in the clear on disk: the two methods that keep one use the
  protected store of ADR 0061 (DPAPI on Windows; 0600 with the value in base
  64 as the documented fallback elsewhere), never `.env` and never `setx`.

## Where the OAuth flow itself lives

The login flow —the browser, the consent, the token exchange— belongs to the
desktop app, exactly as the capture of a key belongs to whoever pastes it.
What this manager does with a token is the same thing it does with a key:
keep it in the protected store and answer with it while the account is
active. The method label records where the credential came from, so `list`
tells the two apart, and nothing about the flow is invented here.