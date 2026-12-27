# The monthly budget: what a level may spend, and when it starts over

A local budget is the answer to "how much may this cost me this month": three
caps in USD, one per level, the month in UTC, and a closure when a cap is zero.
Until B-34 the product had no budget at all —only a cap on the number of calls
(`MAG_V1_MAX_LLAMADAS`)— and money existed only in the accounting, with nothing
to stop it.

The caps are the product's own configuration, like every other knob: the
`presupuesto` section of `prefs.toml`, with a project's `.mag/prefs.toml` layer
over it, which only lowers them (P-120). No second configuration file, no
environment variable, and **no default: without a declared cap there is no
budget**, which is the state the product ships in.

## What each level is

| Key | Applies to | Identity |
|---|---|---|
| `monthly_workspace` | the workspace the product works in | the directory `mag server` was started with; the state folder when there is none |
| `monthly_user` | the user of this product | the user. The server listens on loopback and authenticates one bearer token, so there is exactly one per machine |
| `monthly_agent` | one declared agent | `agent.definition` of `prefs.toml` (P-125); `no-agent` when none is in force. A subagent's calls count against the subagent itself ([declared agents](agents.md)): `/v1` knows them by a value each call holds only while it lasts, so no other caller can spend that budget. Where a project's `.mag/` selects another agent than yours, the money counts against both, the stricter cap cuts, and `prefs.toml agent.definition` is reported as held back |

```toml
# The state folder of the product (where 'mag doctor' says prefs.toml lives),
# for everything this machine spends in a UTC month:
[presupuesto]
monthly_workspace = 25.0
monthly_user = 10.0
monthly_agent = 5.0
```

```toml
# A project's own layer, .mag/prefs.toml next to its working tree (P-120): it
# lowers a cap, or adds one where there is none, and never raises it.
[presupuesto]
monthly_workspace = 2.5
```

Each key means "no cap" **only when it is absent**: that is the off switch, and
it is why no key carries a default. A declared `0.0` is a cap of zero dollars
and it is honoured as a closure —the first call of the month is refused, because
zero money already spent is already at zero.

A value that is not a non-negative number, or that carries a credential
(`domain.secretos.hallazgos`: a cap never holds one), leaves NO caps in force
and says so in the log. A budget that cannot be read must not stop the product
from working, so it never falls back to a number nobody wrote. One a project
declares wrong drops the project's caps only: yours stay.

## What counts

The budget counts **the money the one accounting counts**. There is no second
accumulator: `UsoV1` computes the money of every call it records
(`uso_v1.dinero_de`) and, with the caps declared, the same figure feeds the
monthly buckets of each level.

- **A profile call with a declared price** (`brains.toml`, `[profiles.price]`
  or a model's price) counts `prompt_tokens × input price + completion_tokens ×
  output price` per million. Cache tokens ride inside the prompt tokens, so
  they are not charged twice.
- **A provider query with a declared price** (`[websearch] cost_per_query`)
  counts the declared price of that one query.
- **A call with no declared price is counted but spends nothing**: there is no
  number to sum. This repo holds no price table and none is inferred from a
  model name, so a cap cannot fill itself with invented money.
- **A refused call spends nothing.** The budget is checked before the call goes
  out, and the failed attempt of a failover never reached a brain: neither is
  in the accounting, and neither is in the budget.

The cap that binds is the **lowest declared one** at any level whose bucket is
full: with `monthly_workspace = 25.0` and `monthly_user = 10.0`, ten dollars
stop the machine even though the workspace has fifteen left.

## Where it is enforced, in order

The check happens on `/v1` —the single gate the owner decided every agent call
goes through (P-053)— before the brain is called and beside the call cap:

1. **the budget** (`UsoV1.exigir_presupuesto`): each level with a declared cap
   is looked at with its identity, and the first full one answers 429;
2. **the call cap** (`UsoV1.exigir_cupo`), the one from `MAG_V1_MAX_LLAMADAS`.

Both are checked before any brain is called: a budget exists so that a
conversation which spent its month stops spending, not so that it gets an
invoice afterwards. The 429 is the one the rate limiter already answers
(`limite_frecuencia.cupo_agotado`), with its `Retry-After` —the same header, the
same way— set to the seconds left until the first of the month, 00:00:00 UTC.

The month is UTC. On the first day of the month every bucket starts at zero, and
a refusal says how long is left rather than promising a persistence that does
not exist: like the call cap and the rate limiter, the accounting lives in
memory, so restarting `mag server` restarts the month with it.

## Where the money shows up

`GET /api/uso/v1` is unchanged and stays the one place the money is read: what
the budget tops is exactly what that route shows per profile and in total. The
caps themselves are in `prefs.toml`, next to the switches of
[web search](web-search.md) and the [image caps](media-caps.md).

## What is not here

- **A project's `.mag/` layer does not reach `/v1`.** A chat-completions
  request is not a conversation and carries no working directory: the workspace
  level is the one the server was started with, and the state layer is the one
  that applies. Where the product knows the working directory —the gate, the
  tools, the search route— the project layer applies over the state one.
- **A search query does not pass the budget check yet.** Its money does reach
  the accounting (`UsoV1.contar_consulta`, B-41), and the accounting accepts
  the identities of the query (`ambitos`), but the route that would call
  `exigir_presupuesto` before the query goes out (`websearch_route.buscar`) is
  not mounted in the server today. Until it is, a search spends against the
  month without a cap of its own refusing it first.
- **The warming of a profile does not fill a level.** Its calls are counted in
  `UsoV1` like any other, but the path that counts them does not pass the
  identities, so their money shows in the accounting and not in the budget.
- **The UI cannot write these keys yet.** `prefs.toml`'s own validation
  (`mag_api.PREFS_DEFECTO` / `CLAVES_SIN_DEFECTO`, `_validar_prefs`) does not
  know the `presupuesto` section, so `guardar_prefs` refuses it and `leer_prefs`
  does not project it; the section is read from the same two files, state and
  `.mag/`, with `domain.secretos.hallazgos` guarding the values. Adding the
  section there —a key valid without a default, so that absence keeps meaning
  "no cap"— is the edit that turns the hand-written file into a knob the product
  also writes.
- **A cap in USD never holds a credential.** A budget is three numbers; the
  keys of the providers stay in the protected store, as always.