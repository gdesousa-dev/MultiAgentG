# Usage reporting: what was spent, by day, model and person, and its CSV

`mag stats` answers "where did the money and the tokens go" out of the single
accounting of the `/v1` gate: `UsoV1`, the one the server publishes at
`GET /api/uso/v1`. Nothing in the report is a second count — the per-day,
per-person and per-model rows are sums of the call registry the accounting
already keeps, and the per-profile accumulators and the totals are read as
published.

Until B-36 a call was counted with its profile, model, tokens and money, but
not with *when* it was answered nor *who* the money was attributed to, so there
was no range to filter and nothing to group by person. Both things already
existed inside the accounting — `contar` receives the instant (the budget month
of B-34 decides with it) and the scopes (B-34: which level the money belongs
to) — so since B-36 `Llamada` keeps them and the report reads them from that
one registry. No field was invented and no table of prices was added: money
appears only where a profile declares one.

```
mag stats                      # the whole accounting, by day, person, model, profile
mag stats --dias 7             # only the calls of the last 7 days
mag stats --dias 30 --csv -    # the same figures as CSV, on stdout
mag stats --csv uso-30.csv     # ...or written to one file on this machine
```

## The three ranges

`--dias` accepts **7, 30 and 90**, and nothing else: a range someone invents is
a report nobody asked for, and the three are the ones the audit names. A range
is a question about the calls the registry *still keeps* (it holds the last
`REGISTRO_MAXIMO`), so the oldest days can be gone; the accumulators and the
totals are always of everything counted since the server started, which is what
they are.

A call with no instant cannot be placed in a day, so it is left out of every
range **and counted**: the text report and `--json` say how many kept calls
carry no date (`llamadas_sin_fecha`), instead of moving them to today. That is
what a call counted by a server older than B-36 looks like.

## The CSV

One row per **day, person, agent and model**, with the sum of that group and
nothing else. It is generated with the standard library, from the payload the
command already read, and it never opens a socket: no reporting service is
contacted and nothing is uploaded.

| Column | Where it comes from |
|---|---|
| `dia` | the instant of the answer (`Llamada.momento`), in UTC, as a date |
| `persona` | the identity the money is attributed to (`Scope.user`, B-34) |
| `agente` | the agent in force (`Scope.agent`); `no-agent` when none is declared |
| `modelo` | the model the call recorded |
| `llamadas` | how many kept calls fall in that group |
| `prompt_tokens` … `reasoning_tokens` | the token fields the provider counted |
| `dinero_usd` | the sum of the money **of the calls that had a price** |
| `llamadas_con_precio` | how many calls of the group had a declared price |

An empty cell means "nobody counted that": a zero in its place would read as
"the provider counted zero", which is the same rule the accumulator of `UsoV1`
follows. The same goes for `persona` and `agente`: when whoever counted did not
attribute the money to any level (a warming, a search query), the row says
`(sin identidad)` instead of inventing an owner.

The whole text goes through `domain.secretos.hallazgos` before a byte is
written, exactly like the log export: **a CSV never carries a credential**, so
if one were seen the file is not written and the kinds are said, never the
value.

Line endings are CRLF and the rows come sorted by day, person, agent and model,
so a spreadsheet reads the same name in every row.

## What it will never have

- **A project per call.** The accounting does not join a call to a project
  (`GET /api/projects` lists the registered ones, unjoined), so `--proyecto` is
  refused with the reason, before any socket exists.
- **A price nobody declared.** Money is never deduced from a model name: a
  call whose profile declares no price counts tokens and says so.
- **A third party in the path.** The figures are the local server's and the CSV
  is written on this machine.

See also [the monthly budget](monthly-budget.md) for the caps those same
identities spend against, and [the media caps](media-caps.md) for the other
place the product says what it will not send.