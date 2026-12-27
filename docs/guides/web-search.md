# Web search: provider, rate, off switch and what a query costs

A web search is an action the product performs in your name and pays for: it goes
out to a third party, it can be turned off, and it costs something every time it
happens. Until B-41 none of that existed — one provider was written into the
route, at a fixed rate, with no switch and no price. This guide says what each
knob does, where it lives and where it is enforced.

Four knobs, one section of the product's own configuration:

| Knob | Default | What it does |
|---|---|---|
| `enabled` | `true` | The off switch. With `false` nobody is asked: no request is built, no socket is opened and nothing is counted. |
| `provider` | `tavily` | Which provider answers a query. Six names exist; the section below is each one. An unknown name is refused with the valid ones. |
| `max_per_minute` | `10` | How many queries may go out inside one minute. The same sliding window the search route has always used. |
| `cost_per_query` | *(absent)* | What ONE query of that provider costs. Absent means "no price declared": queries are counted without money, exactly as a brain profile without a declared price counts its tokens and says so. |

`cost_per_query` is written by you because this repo holds no price table and a
provider's name says nothing about what it charges today. A number nobody wrote
is never shown as if it had been measured.

## The providers and their keys

Five of the six providers have their own address and their own key, read from
the environment (or from the protected store, which `mag server` loads into
it):

| `provider` | Key | Notes |
|---|---|---|
| `tavily` | `TAVILY_API_KEY` | The default, and the one the legacy route already speaks. |
| `exa` | `EXA_API_KEY` | Highlights, not full pages. |
| `firecrawl` | `FIRECRAWL_API_KEY` | Its v2 search endpoint; a query is limited to 500 characters. |
| `parallel` | `PARALLEL_API_KEY` | Excerpts are joined into the summary. |
| `tinyfish` | `TINYFISH_API_KEY` | The key is **optional**: with none the request goes without its header and the provider decides. Queries are limited to 2000 characters. |

A key counts as absent only when it is exactly the empty string, and it is never
trimmed: a whitespace-only value is a key and travels as written. The four
direct providers are spoken to by the product itself over standard-library
HTTP (no SDK). The sixth provider, `claude-agent`, has neither an address nor a
key here: it is the next section.

## Claude Agent: the search of your own Claude Code

`claude-agent` asks the Claude Code installed on this machine to do one web
search with its Haiku model, and answers a short summary followed by at most
five links. It is used only when you name it; no other provider falls back to
it and it falls back to none:

```toml
[websearch]
provider = "claude-agent"
```

**What it needs.** Claude Code 2.1.248 or later, signed in with
`claude auth login`. The program is the `claude` on your `PATH` (only its
absolute folders are looked at, never the current one), or the one whose full
path `OPENCODE_CLAUDE_PATH` holds; a relative one is not used.

**Who pays.** The account Claude Code is signed in to, normally your
subscription: searches count against the usage of your plan. The credentials are
Claude Code's own, in its usual folder or the one `CLAUDE_CONFIG_DIR` names;
this product never reads them. `ANTHROPIC_API_KEY` is not needed. If you want
the searches billed to the API, start `mag` with that variable already in its
environment: that is your choice, and Claude Code uses the key. The same goes
for `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL` and `ANTHROPIC_CUSTOM_HEADERS`.
A key in the protected store is never used for it, nor is one of an account of
`mag` or of the `[server]` section: `mag` loads those for its brains, and they
do not decide who pays for a search. `cost_per_query` works as with any other
provider: nothing is inferred from your plan or from an API price.

**What the search can and cannot do.** Each query is one process with one tool,
WebSearch, and two turns:

- your query is only text to search for. One that starts with `/`, such as
  `/config nginx`, is searched and never run as a command of Claude Code, whose
  commands and skills are off;
- your settings, the project's and the local ones are not loaded, nor are their
  variables, hooks, plugins, skills or MCP servers, and no session is saved. The
  managed settings of the machine, written by whoever administers it, do apply;
- it sees a closed list of variables: what the system and the account need. No
  proxy and no key of another provider reaches it, and its updates, telemetry
  and other background traffic are off;
- it runs in an empty temporary folder of its own, removed when it ends, and
  never in your project;
- it has 120 seconds, the version check of the first search included, and a
  limit on what it may write. Past either, it is ended with everything it
  launched. Nothing is tried twice;
- an `ANTHROPIC_BASE_URL` you started `mag` with is used only if it is an `http` or `https`
  address with no user, password, query or fragment, and one the product goes
  out to: this machine and link-local addresses are refused.

**When it fails**, the reason is one of these and nothing else: what the program
wrote is never repeated.

| Message | What to do |
|---|---|
| `Claude Agent: executable not found; install Claude Code` | Install it, or write its full path in `OPENCODE_CLAUDE_PATH`. |
| `Claude Agent: incompatible Claude Code; run claude update` | It is older than 2.1.248, or does not know an option it needs: run `claude update`. |
| `Claude Agent: authentication required; run claude auth login` | Sign in with `claude auth login`. With an `ANTHROPIC_API_KEY` in the environment, check that key. |
| `Claude Agent: unsafe ANTHROPIC_BASE_URL` | Correct or remove the variable. |
| `Claude Agent: process timed out` | It did not end in 120 seconds; search again. |
| `Claude Agent: output exceeds limit` | It wrote more than a search answer; search again. |
| `Claude Agent: process failed` | It could not be launched or ended with an error: run `claude` in a terminal to see it. |
| `Claude Agent: invalid response` | It did not answer the summary and the links in the agreed form; search again. |

## Where they live

```toml
# The state folder of the product (where 'mag doctor' says prefs.toml lives),
# for every conversation on this machine:
[websearch]
provider = "tavily"
max_per_minute = 5
cost_per_query = 0.004
```

```toml
# A project's own layer, .mag/prefs.toml next to its working tree (P-120): it
# switches the search off, lowers its rate or raises its price, and not the other
# way round; everything else keeps the value of the state folder. The provider is
# yours: a project that names another one is held back, and `mag doctor
# --proyecto` says so.
[websearch]
enabled = false
```

Both files are read, in that order, with the same precedence the monthly budget
(`[presupuesto]`, see `docs/guides/monthly-budget.md`) is read with: one key
keeps one meaning in the two layers and there is no second configuration store
for these knobs. The section is edited by hand in either file —the prefs API
that writes and validates `prefs.toml` projects only the sections it declares
(P-118), and this section is not one of them, so nothing the product writes on
its own overwrites it.

An invalid value is refused with the reason that names the key
(`websearch.max_per_minute debe ser positivo`). A hand-edited file that cannot be
read leaves the DEFAULTS in force and says so in the log, because a policy that
cannot be read is not a reason to stop searching.

**The provider's key is not in this file.** It goes to the protected store, like
every other credential: one file per key under `<state>/secretos/claves/`,
protected by the system (DPAPI on Windows), which `mag server` loads into the
environment at startup. The section names the provider; the store holds its key.

## How they are enforced, in order

A query is decided in this order, and a refusal at any step leaves nothing
behind:

1. **off** — with `enabled = false` the answer says which knob to turn back on.
2. **the gate** — a web search is one more action, and its identity for a rule of
   `permisos.toml` is `websearch.use` with the query as its operand:
   `websearch.use * deny` refuses it in every mode, `websearch.use * allow`
   dispenses the confirmation of the default `preguntar` mode, and without a rule
   the mode decides —`preguntar` asks, `automatico` and `bypass` let it through.
   What the mode would ask for is asked in the ONE tray of pending
   confirmations, with the same single use and the same five minutes as every
   other confirmation, and the 409 it answers carries the route that confirms it.
3. **the provider** — the one `provider` names, from the closed list the product
   has. An unknown name is an error, never a silent fallback to another service.
4. **the destination** — the rule `webfetch` already applies
   (`destinos.motivo_de_bloqueo_web`, P-117): no loopback, no link-local (in a
   cloud machine that is the metadata service). A search and a page read cannot
   disagree about which addresses are the web. `claude-agent` has no address of
   its own; the rule judges `ANTHROPIC_BASE_URL` when you set it.
5. **the rate** — the limiter the application already has, re-aimed at
   `max_per_minute`. Past it the answer is 429 with `Retry-After`, and the
   provider is not called. What the mode refused is not spent either: a rejected
   query neither lowers the quota nor lengthens the wait.
6. **the query** — through the client the product already has for that provider
   (`investigar` for Tavily, `providers_http` for the four direct ones, with the
   key from the protected store; `claude_agent` for Claude Code). No key travels
   in the answer.
7. **the cost** — one call per answered query in the only accounting
   (`UsoV1`, the one `/api/uso/v1` reads), with `cost_per_query` or with none.

## Where the cost shows up

`GET /api/uso/v1` answers, beside the profiles of `/v1`, a `websearch` entry with
the queries asked and, when a price is declared, the money they cost:

```json
{
  "perfiles": {
    "websearch": {
      "llamadas": 12,
      "ultimo_modelo": "tavily",
      "tokens": {},
      "dinero": 0.048,
      "llamadas_con_precio": 12
    }
  },
  "totales": { "llamadas": 12, "dinero": 0.048 }
}
```

With `cost_per_query` absent, `dinero` is `null` and `llamadas_con_precio` is `0`:
the queries are counted, and the absence of a price is said instead of showing a
zero that would read as "the provider charges nothing".

## The agent tool

The agent reaches the same search as a tool named `websearch` (one required
string, `query`), registered at startup when the section is enabled. With
`enabled = false` the name is not registered at all; a saved profile or
conversation that still names it keeps working without it, with the server's
one warning about an unavailable tool.

A tool call goes through the same policy, in the same order, with two
differences that belong to the agent and not to the HTTP route:

- the gate applies only its **deny** half. What the mode would ask for is asked
  once by the agent's execution gate, which is the only confirmation: an
  `allow` rule for `websearch.use` dispenses it, and the tool never opens a
  second tray of its own;
- the answer is an observation for the agent: an answered query is the JSON
  `{"resultados": [...], "proveedor": "tavily", "coste": 0.004, "contado": true}`
  (`contado` says whether it reached the accounting: `false` when the mount
  wired none, never a second accumulator), and a refusal, a spent rate or a
  provider failure comes back marked as an error with the reason instead of an
  exception. An over-rate answer keeps the route's `Retry-After` line. An answer
  of `claude-agent` starts with its summary:
  `{"resumen": "...", "resultados": [...], "proveedor": "claude-agent", "coste": null, "contado": true}`.

An empty or whitespace-only query is refused with `consulta vacía` before the
policy, the gate, the provider, the limiter or the accounting: it spends no
rate window. The provider's key is read only from the environment name the
provider declares, and it never appears in the arguments, the answer, the logs
or a preference file; a provider error that carries it is redacted first.

## What is not here

- **A query the rate cut is not counted.** What nobody was charged for is not in
  the accounting.
- **The window is one minute.** `max_per_minute` is the ceiling of the sliding
  window the search route has always used; there is no second window to configure.
- **A provider without a client is not usable.** Adding one is adding its entry to
  the closed list and the client that speaks to it, not a second search path.
- **No provider key exists in a CI runner or in a fresh machine.** Without one the
  provider answers with the honest error it has always answered —nothing is
  invented and no result is fabricated— and the tests of this behaviour use a fake
  provider controlled by the test.