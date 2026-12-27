# Spec 041 r2 · Tasks and requirements

- **Spec:** [`spec.md`](spec.md), section "Revision 2". This file is complete on its own: the author needs no other part of the spec
  except "The clean-room rule", section J4 (the runner's output) and section K (the store). Where K names the states "of H2", they are those of D1.
- **Branch:** the orchestrator's choice, cut from `migration/public` **after** `fix/041-audit` is merged into it.
- **Status:** R1 to R5 developed on `feat/041-rewrite-r2`; the audit is pending.
- **Measured on:** `8bc415a5` (version 6.2.300), Windows 11, PowerShell 7 and 5.1, `sh` of Git for Windows.

Contents: [who may read what](#who-may-read-what) · [S. scripts](#s-the-two-local-check-scripts) · [T. script tests](#t-the-three-test-files) ·
[D. domain types](#d-the-dialogue-types) · [M. migration](#m-migration) · [Tasks](#tasks) · [For the auditor](#for-the-auditor)

## Who may read what

The clean-room rule of `spec.md` applies, with this list instead of its first one. The author has not read and does not read:

- `scripts/ci.ps1`, `scripts/ci.sh`, `tests/scripts/conftest.py`, `tests/scripts/test_ci_scripts.py`, `tests/scripts/test_powershell_cache.py`,
  `src/multiagentg/domain/harness.py`, `src/multiagentg/domain/models.py`, in any version, worktree or installed package, nor their history;
- `tests/multiagentg/test_contract_domain_records.py`, section H of `spec.md` and section 3 of spec 001, which describe the shape that D replaces.

`sqlite.py`, `spawn.py`, `layers.py` and every other caller and test may be read. They show old names; table M already gives those.

`git rm` comes before writing, without opening the file. The two domain modules are the exception: they stay, unopened, until task R5, because the
callers move one at a time.

**Incident, 2026-12-26.** While reading for R5, the author of R1 to R5 ran a search for licence words over `src/` that was too wide, and it
printed four lines of `domain/harness.py`: only parameters of four methods, none of them quoted here. Nothing was seen of the other files of
this list. `dialogue.py`, `driving.py` and `dialogue_service.py` were already written and pushed at `abeca530`, and the store and the runner
were already changed. By decision of the orchestrator the three modules are frozen for that author: any later change to them is another
author's.

---

## S. The two local check scripts

`scripts/ci.sh` and `scripts/ci.ps1` let a developer run, on their own machine, the Python checks that CI also runs, and repair what a tool can
repair. No program calls them: people and the tests of T do. Only what this section quotes is fixed; help text, messages and structure are free.

### S1 · Checks

Always in this order, whatever the order of the options:

| Id | What it runs |
|---|---|
| `suppressions` | the search of S4 |
| `ruff-format` | `uv run ruff format` (it rewrites files; no `--check`) |
| `ruff-check` | `uv run ruff check --fix` |
| `ty` | `uv run ty check` |
| `pytest` | `uv run pytest -v --tb=short` |

The `canvas` and `dependencias` gates are not here. The help says so.

### S2 · Options

| `ci.sh` | `ci.ps1` | Effect |
|---|---|---|
| `--only ID`, repeatable | `-Only ID[,ID…]` | run only these |
| `--skip ID`, repeatable | `-Skip ID[,ID…]` | leave these out; it wins over "only" |
| `--dry-run` | `-DryRun` | print the commands and run none |
| `--help`, `-h` | `-Help` | print the usage to standard output, exit 0, run nothing |

- The comma list of `ci.ps1` works from a PowerShell prompt, where it arrives as an array, and with `pwsh -File`, where it arrives as **one
  string** with commas. PowerShell itself refuses a repeated parameter; the help must not promise it.
- An unknown id, an option without its id, and an unknown option are errors, reported before any check runs. For an unknown id the message names it
  and lists the five valid ones. For an unknown option the usage is shown too.
- A selection that leaves no check is an error. It must never look like success.

### S3 · Running

- Checks run one after another and stop at the first failure; the later ones do not run.
- Before running a command the script prints it on a line of its own that starts with `+ `, for example `+ uv run ruff check --fix`. Arguments with
  special characters are quoted so that the line can be pasted into that shell. A dry run prints the same lines, that of `suppressions` included.
- Each check is announced with its id, so a reader can find it in a long output. The end of a good run says that the selected checks passed.
- If a selected check needs `uv` and `uv` is not on `PATH`, the script stops **before the first check**, with an error that names `uv` and says where
  to get it. A dry run, the help and `suppressions` alone do not need it.
- The repository is the folder above the one that holds the script. Everything runs there, whatever the caller's folder, and a PowerShell caller
  gets their own folder back.
- The tools inherit the environment, the standard output and the standard error untouched.

### S4 · `suppressions`

It enforces ADR-0008 as gate 1 of `CLAUDE.md` does, and also sees files not yet added to git. Case-sensitive extended regular expression:
`# type: ignore|# ty: ignore|from __future__ import annotations`, over `*.py`, without the root `vendor/` folder and without what `.gitignore` excludes
(virtual environments, other worktrees). Measured to work in `sh`, PowerShell 7 and 5.1, in 0.3 s:

```
git grep --untracked -nE '<pattern>' -- '*.py' ':(exclude)vendor'
```

- `git grep` exits 1 when nothing matches: the check passes.
- It exits 0 when something matches: the check fails, shows `path:line:text` for each, and says to fix the type or import instead of silencing it.
- Any other code (128 outside a repository), or no `git`, is a failure of the check, never a pass.

### S5 · Exit codes

0 when everything selected passed. The tool's own code when a tool fails (7 stays 7), in both scripts. 1 for a suppression found. Any non-zero code for a
usage error or a missing program. Errors go to standard error as plain text, without a PowerShell stack or source position.

### S6 · Platforms and files

- `ci.sh`: POSIX `sh` (`dash` on Linux, the `sh` of Git for Windows), no extensions of one shell. Tracked with mode `100755` and LF. It also has to run
  from a Windows checkout, where `core.autocrlf` leaves it with CRLF.
- `ci.ps1`: PowerShell 7 on Windows and Linux, and Windows PowerShell 5.1. ASCII only, because 5.1 reads a file without a byte order mark in the local code page.
- Neither installs or updates anything, and neither needs Node.

### S7 · Defects not to carry

| Id | Measured | Required |
|---|---|---|
| S-D1 | `ci.sh --only playwright` ran nothing, said that all checks passed and exited 0; the help offered that check | `playwright` is an unknown id |
| S-D2 | `--only ty --skip ty` ran nothing, said that all passed and exited 0, in both | error (S2) |
| S-D3 | in `ci.sh`, a search that failed to run counted as "nothing found" | failure (S4) |
| S-D4 | `ci.ps1` searched without regard to case, so it refused text that `ci.sh` and CI accept | case-sensitive (S4) |
| S-D5 | `ci.ps1`: the help said "repeatable", a repetition was refused, and `-File … -Only ty,pytest` was an unknown id | comma list (S2) |
| S-D6 | from another folder, both searched only that folder and could pass | the repository (S3) |
| S-D7 | the message for a missing `uv` sent the reader to install scripts that do not exist | a place that exists |
| S-D8 | `ci.ps1` exited 1 whatever the tool's code | the tool's code (S5) |

---

## T. The three test files

Common rules, each checked by another test of the repo or by a gate:

- The paths stay. They run with and without `tests/scripts/conftest.py`: gate 5 uses `--noconftest`.
- `tests/scripts` is not a package. When one of its files is collected alone, the repository root may be missing from `sys.path`, so an import from
  `tests.multiagentg` has to make sure the root is there, without adding it twice. Two helpers are worth using: `sh_del_sistema()` of
  `tests/multiagentg/sh_de_git.py` (finds `sh` even when Git's is not on `PATH`; `None` if there is none) and `PLAZO_PROCESO_S` of `tests/multiagentg/plazos.py`.
- A child read as text uses `errors="replace"`. The output of `sh` and PowerShell is read in the machine's encoding, without `encoding="utf-8"`; that of `git`
  with it. `tests/multiagentg/test_lectura_de_subprocesos.py` checks it and lists, in `LECTURA_LOCAL`, the **source expression** that names the shell in each file:
  update the entries of these two files in the same commit.
- A measured time is never compared with a loose number (`test_cotas_de_tiempo.py`).
- Every PowerShell child gets `POWERSHELL_TELEMETRY_OPTOUT=1` (P-074), and 5.1 needs `-ExecutionPolicy Bypass` with `-File`.
- The only skip allowed is a missing `sh` or PowerShell, as `CLAUDE.md` section 5 says.

### T1 · `tests/scripts/conftest.py`

For every test of the folder, without the test asking, the environment variable `PSModuleAnalysisCachePath` names a file inside that test's own temporary
folder, and its former value returns afterwards. Reason: tests that redirect `USERPROFILE` make Windows PowerShell resolve its default module cache relative to the
current folder, and the cache would appear in the checkout. No test can assert this fixture, because the gate runs without it.

### T2 · `tests/scripts/test_ci_scripts.py`

Black box: the tests run the scripts and look at exit code, output and what was launched. They do not search the scripts' source text, except for T2.10.

**Setting.** A temporary repository (`git init`) with the script under test in its `scripts/` folder and one harmless `.py` file. A stand-in `uv` on `PATH` writes
down its arguments and exits with the code the test wants; on Windows PowerShell finds `uv.cmd` and `sh` finds an extensionless `uv`. For "no `uv`", a `PATH` that still finds `git` and the shell but no `uv`, whatever the machine has installed.

**Names.** Every test of `ci.ps1` has `ci_ps1` in its name. `test_telemetria_powershell.py` runs this file in a child `pytest` with `-k ci_ps1 --noconftest`, an empty home and
300 s for everything, and fails if none is selected. Keep the PowerShell launches few (eight or so) and group assertions.

Each requirement is proved for both scripts unless it says otherwise:

1. Without options the stand-in receives the four `uv` commands of S1, exactly and in that order, after the search; the exit code is 0.
2. A tool that fails with 7 gives exit code 7, and the later commands were not launched (S-D8).
3. "Only" and "skip" select, with several ids too, and the order is still that of S1. In `ci.ps1`, a comma list with `-File` (S-D5).
4. A dry run without `uv` prints the exact `+ uv run …` line of each `uv` check, launches nothing and exits 0.
5. A real run without `uv` fails before the search, with `uv` in standard error. `suppressions` alone passes without `uv`.
6. `suppressions`: each of the three forbidden texts, in an untracked `.py`, fails and shows its path; the same text under `vendor/`, in an ignored folder, in a file that is not `.py`, or in capitals passes (S-D4). Build the texts at run time: this file is searched too.
7. `suppressions` outside a repository fails (S-D3). Called from another folder, it still finds the text in the repository (S-D6).
8. Unknown id (`playwright` among them, S-D1), unknown option, an option without id (`ci.sh`), and an empty selection (S-D2) fail, launch nothing and do not report success. The unknown id shows the valid ones.
9. Help exits 0, names the five ids and launches nothing.
10. `ci.sh` is tracked with mode `100755`; `ci.ps1` is ASCII.
11. On Windows, one test runs `ci.ps1` with 5.1 (`powershell`) besides 7.

### T3 · `tests/scripts/test_powershell_cache.py`

It proves the assumption on which T1 rests: PowerShell writes its module cache where the variable says, and nothing in the current folder.

- One case per PowerShell of the platform: `powershell` and `pwsh` on Windows, `pwsh` elsewhere.
- The child runs in an empty current folder, with `USERPROFILE`, `HOME` and `LOCALAPPDATA` redirected to temporary folders and `PSModuleAnalysisCachePath` naming a file that does not exist
  in an existing folder. The name goes in exactly that case: on Linux another case is ignored.
- The cache is written in the background, only after PowerShell has analysed modules. Asking for a command that does not exist triggers it. The child waits for the file, 20 s at most, and then ends; the test limits the child with `PLAZO_PROCESO_S`.
- Afterwards the child exited 0 (its standard error in the failure message), the current folder is still empty, and the file exists and is not empty. The last one matters: without it the test would pass when no cache was written.

---

## D. The dialogue types

### D0 · What the product needs, and why this shape

A person talks to a coding agent that runs on this machine. The product has to keep the talk in SQLite, drive whatever program does the work, and show it to clients that come and go. Today
the only code in use is the store (`SqliteStore`) and the process runner, which reports what a program prints; the agent and client ports have no adapter yet and stay as the declared contract.

Three boundaries, so three modules in `src/multiagentg/domain/`, with imports in one direction only:

| Module | Boundary | Imports from the domain |
|---|---|---|
| `dialogue.py` | what is **kept**: values, states, errors and the two store ports | `json_types` |
| `driving.py` | the **agent program**: what it reports and how it is driven | `dialogue`, `json_types` |
| `dialogue_service.py` | the **clients**: what they ask for and what they see | `dialogue`, `driving`, `json_types` |

Decisions that shape the types:

- **Grouped by who writes.** The person writes `Choices`, the agent side writes `AgentState` and `Progress`, the store writes `Stamp`. An operation receives only the group it stores, so there are no fields that are sent and ignored.
- **One vocabulary.** What the agent reports and what is stored share `Content`, `Origin`, `Inquiry` and `Failure`, instead of repeating their fields.
- **One type per thing reported.** A report has a body of its own type, with only its fields, instead of one type with everything optional and a word that says which count.
- **The store numbers.** Revision, version and time of change belong to the store alone.
- **Reading is not driving.** Looking at or erasing an old thread of the agent needs less than running turns, so it is a smaller port.

**Common rules.** Every value is a pydantic model with a common base `Value`: frozen, unknown fields refused. The two marks are named tuples. States are `StrEnum`: they compare, store and print as their word. Defaults that are fresh ids, times or nested values are made for each object. Collections are tuples. Field order is that of the tables. `JsonObject` comes from `domain/json_types.py`. Docstrings are the author's.

### D1 · `dialogue.py`: words

| Enum | Words, in order |
|---|---|
| `AccessLevel` | `config`, `ask`, `auto_review`, `full_access` |
| `DialogueState` | `ready`, `deleting`, `delete_uncertain` |
| `TurnState` | `preparing`, `running`, `stopping`, `completed`, `interrupted`, `failed`; property `occupies: bool`, true for the first three: such a turn keeps its dialogue busy |
| `QuestionState` | `pending`, `answering`, `resolved`, `expired` |

Members are the words in upper case. The words are stored: they never change.

`clock_ms() -> int` is the time in whole milliseconds since 1970. `fresh_id() -> str` is 32 random hexadecimal digits.

**Errors.** `DialogueError(Exception)` is the base. Children: `DialogueConflict` (what was asked no longer fits the stored state), `DialogueMissing` (there is no such dialogue, turn or question), `DialogueRejected` (the request makes no sense), `DialogueUnavailable` (something needed is not there now). `ThreadMissing` is a child of `DialogueMissing`: the agent no longer has the thread.

### D2 · `dialogue.py`: values

A field without default is required.

| Type | Field | Type and default | Meaning |
|---|---|---|---|
| `Failure` | `details` | `JsonObject = {}` | |
| | `message` | `str \| None = None` | both empty: nothing failed |
| `Origin` | `item` | `str \| None = None` | the agent's own id of the item |
| | `turn` | `str \| None = None` | and of its turn |
| `Content` | `kind` | `str` | free word: `user`, `assistant`, … |
| | `title`, `text`, `detail` | `str = ""` | |
| | `finished` | `bool = False` | no more text will come |
| | `raw` | `JsonObject = {}` | as the agent gave it |
| `Inquiry` | `request_id` | `str \| int` | the agent's id; read back from the store it is text |
| | `kind` | `str` | |
| | `form` | `JsonObject` | what to show to the person |
| | `raw` | `JsonObject` | |
| | `origin` | `Origin = Origin()` | |
| `Choices` | `title` | `str = "Untitled"` | |
| | `title_is_automatic` | `bool = True` | the person has not named it |
| | `driver` | `str \| None = None` | which agent program; none is assumed |
| | `model` | `str` | |
| | `effort` | `str \| None = None` | reasoning effort |
| | `access` | `AccessLevel = ask` | |
| `AgentState` | `state` | `DialogueState = ready` | |
| | `thread` | `str \| None = None` | the agent's id of this talk; without it nothing resumes after a restart |
| | `grants` | `JsonObject \| None = None` | the permissions the agent had by default |
| | `may_have_input` | `bool = False` | the agent may have received text that was not confirmed |
| | `context_tokens` | `int \| None = None`, from 0 | context in use |
| | `error` | `str \| None = None` | |
| | `epoch` | `str`, fresh id | renewed when what clients hold is no longer valid |
| `Stamp` | `revision`, `version` | `int = 1`, from 1 | revision: what a writer must have seen; version: what a client compares |
| | `created_at`, `changed_at` | `int`, now | |
| `Dialogue` | `id` | `str`, fresh id | |
| | `folder` | `str` | where the agent works |
| | `choices` | `Choices` | |
| | `agent` | `AgentState`, fresh | |
| | `stamp` | `Stamp`, fresh | |
| `Ask` | `text`, `model` | `str` | what was asked; it never changes |
| | `access` | `AccessLevel = ask` | |
| `Progress` | `state` | `TurnState = preparing` | |
| | `submitted` | `bool = False` | it left for the agent. Kept apart from `state`: without it a retry could run a command twice |
| | `stop_requested` | `bool = False` | the person asked to stop while it still runs |
| | `effort` | `str \| None = None` | the effort in use; it may be corrected while the turn runs |
| | `agent_turn` | `str \| None = None` | the agent's id of the turn |
| | `failure` | `Failure`, empty | |
| | `finished_at` | `int \| None = None` | |
| `Turn` | `dialogue_id` | `str` | |
| | `id` | `str`, fresh id | |
| | `number` | `int = 0` | the store gives it, from 1 |
| | `ask` | `Ask` | |
| | `progress` | `Progress`, fresh | |
| | `created_at` | `int`, now | |
| `Entry` | `dialogue_id`, `turn_id` | `str` | |
| | `id` | `str`, fresh id | |
| | `position` | `int` | unique in its dialogue, from 1 |
| | `content` | `Content` | |
| | `origin` | `Origin`, empty | |
| `Question` | `dialogue_id` | `str` | |
| | `entry_id` | `str` | the entry that shows it, and its only identity |
| | `link` | `str` | the connection that asked; another one cannot take the answer |
| | `inquiry` | `Inquiry` | |
| | `state` | `QuestionState = pending` | |
| | `answer_id` | `str \| None = None` | the client's id of the answer |
| | `error` | `str \| None = None` | |

Pages. `DialogueMark(changed_at: int, id: str)` and `EntryMark(turn_number: int, position: int)` are named tuples; pages go from new to old, and a mark is the last one already seen.

| Type | Fields |
|---|---|
| `DialoguePage` | `dialogues: tuple[Dialogue, …]`, `older: DialogueMark \| None = None` |
| `Transcript` | `entries: tuple[Entry, …]`, oldest first; `turns: tuple[Turn, …]`, those of the entries, by number; `older: EntryMark \| None = None` |

`older` is `None` when there is nothing before.

### D3 · `dialogue.py`: the store ports

Two `Protocol` classes; every method is a coroutine. After `*`, keyword-only.

`DialogueReads`, with the properties `epoch: str` (identifies the database) and `cursor: int` (how many changes of turns it has stored):

| Method | Answer |
|---|---|
| `find(dialogue_id)` | `Dialogue`, or `DialogueMissing` |
| `browse(search="", *, after: DialogueMark \| None = None, limit: int)` | `DialoguePage` |
| `transcript(dialogue_id, *, before: EntryMark \| None = None, limit: int \| None = None)` | `Transcript`: the last `limit` entries before the mark; all without a limit |
| `turn(dialogue_id, turn_id: str \| None = None)` | `Turn \| None`; without an id, the one with the greatest number |
| `turns(dialogue_id)` | `tuple[Turn, …]` by number |
| `questions(dialogue_id)` | `tuple[Question, …]` by `entry_id` |
| `was_removed(dialogue_id)` | `bool` |
| `removals_pending()` | `tuple[Dialogue, …]`: marked as removed and still stored |

`DialogueWrites`. `revision` is the one the caller saw: a different one is `DialogueConflict`, a missing dialogue `DialogueMissing`.

| Method | Effect and answer |
|---|---|
| `add(dialogue)` | stores it as given; the stored `Dialogue` |
| `choose(dialogue_id, choices, *, revision)` | replaces the choices; the stored `Dialogue` |
| `open_turn(turn, entry, choices, *, revision)` | replaces the choices and stores the turn, with the next number of its dialogue whatever it brought, and its first entry; `tuple[Dialogue, Turn]`; `DialogueConflict` while another turn occupies the dialogue |
| `advance(dialogue_id, *, revision, agent: AgentState \| None = None, turn: Turn \| None = None, entries: Sequence[Entry] = (), questions: Sequence[Question] = ())` | stores what is given; the stored `Dialogue`. New rows are inserted. Of a stored turn only `progress` changes; of a stored entry, all but `turn_id` and `position`; of a stored question, all but its identity. Without `agent` the dialogue does not change |
| `claim(dialogue_id, entry_id, *, answer_id, link)` | the `Question`, now `answering` with that `answer_id`, if it was pending on that link. The same `answer_id` again answers the same without a change, whatever the link: it may come from a new connection (K4, corrected by the audit of r1). Otherwise `DialogueConflict`; no question, `DialogueMissing` |
| `remove(dialogue_id)` | removes the dialogue and all that is its own, and remembers the id; may be repeated |

`choose`, `open_turn` and `advance` with `agent` add one to `revision` and to `version` and set `changed_at` to now. `open_turn` and `advance`, always, add one to the store's `cursor`.

Starting and closing belong to the adapter, not to the ports: whoever builds it calls them.

### D4 · `driving.py`: what an agent reports

`Listener = Callable[[Report], Awaitable[None]]`. Each call is awaited before the next one, so reports keep their order.

`Report`: `link: str` (tells connections apart), `thread: str | None`, `body: Body`, `turn: str | None = None`, `raw: JsonObject = {}` (the message as received). `Body` is the union of:

| Type | Fields | When |
|---|---|---|
| `TurnStarted` | none | the turn of the report began |
| `TurnEnded` | `state: TurnState = completed`, `failure: Failure`, empty | it ended |
| `Wrote` | `content: Content`, `origin: Origin`, `client_id: str \| None = None` | an item appeared or changed; the driver gives both ids of the origin; `client_id` is the client's id of the text that caused it |
| `Asked` | `inquiry: Inquiry` | the agent waits for the person |
| `Settled` | `request_id: str \| int` | that question no longer waits |
| `Faulted` | `failure: Failure`, `will_retry: bool = False` | something failed; the agent may try again by itself |
| `Noted` | `text: str` | information only |
| `ContextUsed` | `tokens: int \| None`, from 0 | |
| `LinkClosed` | `failure: Failure`, empty | nothing more will come on this link |

A body keeps its exact type inside the report, also the two that have equal fields, so `match` works.

History, as the agent tells it: `PastTurn` (`id: str`, `items: tuple[Wrote, …] = ()`, `state: TurnState = completed`, `failure: Failure`, empty) and `ThreadHistory` (`id: str`, `turns: tuple[PastTurn, …] = ()`, `grants: JsonObject | None = None`).

### D5 · `driving.py`: driving it

| Type | Fields |
|---|---|
| `ModelOffer` | `id: str`, `label: str` (for people), `provider: str`, `name: str` (for the provider), `efforts: tuple[str, …] = ()`, `usual_effort: str \| None = None`, `context_limit: int \| None = None`, above 0 |
| `Catalog` | `offers: tuple[ModelOffer, …]`, `preferred: str` (the id of one) |
| `Setup` | `model: str`, `effort: str \| None`, `access: AccessLevel`, `link_key: str`: a choice the driver has accepted. Two with the same `link_key` can share a link |
| `TurnOrder` | `text: str`, `setup: Setup`, `client_id: str`, `grants: JsonObject` |

Ports, all `Protocol`. "sync" marks what is not awaited:

- **`AgentDriver`**, one per agent program: sync `obstacle() -> str | None` (`None` when it can be used, otherwise the reason, for a person); sync `catalog() -> Catalog`;
  `settle(model, effort, access) -> Setup`; `connect(folder, setup, listener) -> AgentLink`; `open_archive(folder, listener) -> ThreadArchive`.
- **`ThreadArchive`**, old threads without running anything: `read(thread) -> ThreadHistory`, `forget(thread) -> None`, `close() -> None`. A thread that is gone is `ThreadMissing`.
- **`AgentLink`**, an archive that also runs turns, on one thread at a time. Properties `id: str` (the `link` of its reports) and `thread: str | None`. Sync `serves(setup) -> bool`: whether this link can run with it;
  `enter(thread: str | None = None) -> ThreadHistory`: resumes that thread, or begins one; `begin(order: TurnOrder) -> str`: the agent's id of the turn; `interrupt(turn) -> None`;
  sync `encode_answer(request_id, answer: JsonObject) -> JsonObject`: what the agent expects, from what the person answered; `reply(request_id, response: JsonObject) -> None`. The last two are separate so that an answer is checked before the question is claimed in the store, and sent only after.

### D6 · `dialogue_service.py`: what a client uses

| Type | Fields |
|---|---|
| `StreamPoint` | `epoch: str`, `cursor: int` (the store's), `version: int` (the dialogue's): from where a client that returns goes on |
| `Snapshot` | `dialogue: Dialogue`, `transcript: Transcript`, `current: Turn \| None`, `questions: tuple[Question, …]`, `point: StreamPoint`, `open_questions: tuple[str, …] = ()`, `open_reviews: tuple[str, …] = ()` (entry ids that still wait) |
| `Feed` | named tuple `first: JsonObject`, `changes: AsyncIterator[JsonObject]`: the state now and what follows it |

- **`DialogueQueries`** (`Protocol`): properties `epoch: str`, `cursor: int`; sync `storage() -> JsonObject` (state of the store), `obstacle() -> str | None`, `catalog() -> Catalog`;
  `browse(search="", *, after: DialogueMark | None = None, limit: int = 25) -> DialoguePage`; `show(dialogue_id, *, before: EntryMark | None = None, also: Sequence[str] = ()) -> Snapshot`, where `also` are entries wanted even if they are outside the page; `follow() -> Feed`.
- **`DialogueCommands`** (`Protocol`): `start(dialogue_id, folder) -> Dialogue`; `choose(dialogue_id, changes: JsonObject, *, revision) -> Dialogue`; `send(dialogue_id, text, *, operation_id, revision, epoch) -> Turn`; `stop(dialogue_id, *, operation_id) -> Turn`; `answer(dialogue_id, entry_id, answer: JsonObject, *, answer_id) -> Question`; `remove(dialogue_id, *, revision) -> Dialogue | None`: the dialogue while its removal is not finished, `None` once it is gone.
  The client makes the ids, so repeating a request after a lost reply is safe.

### D7 · The facade

`domain/__init__.py` publishes `FailureKind`, `JsonObject` and every public name of D1 to D6 except the functions, the base and the errors. Nothing imports them from there today.

### D8 · Tests of the types

New files, names of the author's choice, in `tests/multiagentg/`:

1. Every table of D1, D2, D4, D5 and D6: fields, order, which are required, defaults.
2. Values are frozen and refuse unknown fields; an unknown word in a state, `context_tokens` of -1, `context_limit` of 0 and `revision` of 0 are refused.
3. Two dialogues made in a row differ in `id` and in `agent.epoch`; times are milliseconds and not in the future; no two objects share a default dictionary.
4. `occupies` is true for exactly three states.
5. The family of the errors.
6. The ports: methods, which are awaited, which parameters are keyword-only; `SqliteStore` has all of `DialogueReads` and `DialogueWrites`, with the same parameters.
7. A report keeps the exact type of each kind of body.
8. The words and order of `FailureKind` (H1 of `spec.md`, quoted here because its test lives in a file that goes): `invalid_request`, `context_window_exceeded`, `authentication`, `permission`, `rate_limit`, `quota_exhausted`, `overloaded`, `timeout`, `upstream`, `unavailable`; members in upper case; `str()` gives the word.

---

## M. Migration

### M1 · Names

| `domain/models.py` | Replacement |
|---|---|
| `Record` | `Value` |
| `CodeMode` | `AccessLevel` |
| `RunStatus`, `SessionStatus`, `PromptStatus` | `TurnState`, `DialogueState`, `QuestionState` |
| `EventKind` | the type of `Report.body` |
| `ACTIVE_RUN_STATUSES` | `TurnState.occupies` |
| `now_ms`, `new_id` | `clock_ms`, `fresh_id` |
| `CodeError` | `DialogueError` |
| `CodeConflictError`, `CodeNotFoundError` | `DialogueConflict`, `DialogueMissing` |
| `CodeValidationError`, `CodeUnavailableError` | `DialogueRejected`, `DialogueUnavailable` |
| `NativeHistoryMissing` | `ThreadMissing` |
| `CodeSession` | `Dialogue` with `Choices`, `AgentState`, `Stamp` |
| `CodeRun` | `Turn` with `Ask`, `Progress` |
| `CodeItem` | `Entry` with `Content`, `Origin` |
| `CodePrompt` | `Question` with `Inquiry` |
| `CodeModel`, `CodeCatalog` | `ModelOffer`, `Catalog` |
| `CodePage` | `DialoguePage` (`next_cursor` is `older`) |
| `CodeItemPage` | `Transcript` (`next_before` is `older`) |
| `CodeDetail` | `Snapshot`; its `items`, `runs` and `next_before` are the `transcript`, `run` is `current`, `epoch`, `version` and `cursor` are the `point`, `active_prompt_ids` and `active_review_ids` are `open_questions` and `open_reviews` |
| `ItemUpdate` | `Wrote` |
| `PromptRequest` | `Inquiry` |
| `HarnessEvent` | `Report`; table below |
| `NativeTurn`, `NativeThread` | `PastTurn`, `ThreadHistory` |

| `domain/harness.py` | Replacement |
|---|---|
| `EventSink` | `Listener` |
| `HarnessFactory` | `AgentDriver`: `availability` → `obstacle`, `prepare` → `settle`, `open_history` → `open_archive`; `catalog` stays |
| `HarnessSelection` | `Setup`, a value: `mode` → `access`, `reasoning_effort` → `effort`, `configuration_key` → `link_key`; `model` stays; its `open` → `AgentDriver.connect` |
| `HarnessConnection` | `AgentLink` and `ThreadArchive`: `generation` → `id`, `thread_id` → `thread`, `supports` → `serves`, `create_thread` and `resume_thread` → `enter`, `read_thread` → `read`, `start_turn` → `begin`, `prepare_answer` → `encode_answer`, `respond` → `reply`, `delete_thread` → `forget`; `interrupt` and `close` stay |
| `CodeStore` | `DialogueReads` and `DialogueWrites`: `create` → `add`, `get_session` → `find`, `list_sessions` → `browse`, `update_settings` → `choose`, `admit_run` → `open_turn`, `save_progress` → `advance`, `claim_prompt` → `claim`, `delete` → `remove`, `is_deleted` → `was_removed`, `pending_deletions` → `removals_pending`, `get_run` and `latest_run` → `turn`, `runs` → `turns`, `prompts` → `questions`, `items` and `item_page` → `transcript`; `start` and `close` stay on the adapter |
| `CodeApplicationPort` | `DialogueQueries` (`storage_status` → `storage`, `availability` → `obstacle`, `list_sessions` → `browse`, `get_detail` → `show`, `subscribe` → `follow`; `catalog`, `epoch`, `cursor` stay) and `DialogueCommands` (`create_session` → `start`, `update_settings` → `choose`, `delete_session` → `remove`; `send`, `stop`, `answer` stay) |

| `HarnessEvent` | `Report` |
|---|---|
| `generation`, `thread_id`, `turn_id`, `raw` | `link`, `thread`, `turn`, `raw` |
| kind `turn_started`, `turn_completed` with `status` | `TurnStarted`, `TurnEnded` with `state` |
| kind `item`, `prompt`, `resolved` with `request_id` | `Wrote`, `Asked`, `Settled` |
| kind `error` with `message`, `error_details`, `will_retry` | `Faulted` |
| kind `notice` with `message` | `Noted` |
| kind `context_usage`, `closed` | `ContextUsed`, `LinkClosed` |

### M2 · Database columns

**The tables do not change**: neither names, nor columns, nor checks, nor indexes, and no migration runs. Section K1 of `spec.md` stays in force. Only the way between a row and a value changes:

| `code_sessions` | `Dialogue` | `code_runs` | `Turn` |
|---|---|---|---|
| `id` | `id` | `id` | `id` |
| `cwd` | `folder` | `session_id` | `dialogue_id` |
| `cwd_search` | `folder`, case-folded | `ordinal` | `number` |
| `title` | `choices.title` | `text` | `ask.text` |
| `title_search` | `choices.title`, case-folded | `model` | `ask.model` |
| `auto_title` | `choices.title_is_automatic` | `mode` | `ask.access` |
| `harness_type` | `choices.driver` | `reasoning_effort` | `progress.effort` |
| `model` | `choices.model` | `status` | `progress.state` |
| `reasoning_effort` | `choices.effort` | `submission_started` | `progress.submitted` |
| `mode` | `choices.access` | `stop_requested` | `progress.stop_requested` |
| `status` | `agent.state` | `native_turn_id` | `progress.agent_turn` |
| `native_thread_id` | `agent.thread` | `error` | `progress.failure.message` |
| `native_permission_defaults` | `agent.grants` | `error_details` | `progress.failure.details` |
| `native_may_have_input` | `agent.may_have_input` | `finished_at` | `progress.finished_at` |
| `context_used_tokens` | `agent.context_tokens` | `created_at` | `created_at` |
| `error` | `agent.error` | | |
| `epoch` | `agent.epoch` | | |
| `revision`, `version` | `stamp.revision`, `stamp.version` | | |
| `created_at`, `updated_at` | `stamp.created_at`, `stamp.changed_at` | | |

| `code_items` | `Entry` | `code_prompts` | `Question` |
|---|---|---|---|
| `id` | `id` | `id` | `entry_id` |
| `session_id` | `dialogue_id` | `session_id` | `dialogue_id` |
| `run_id` | `turn_id` | `generation` | `link` |
| `sequence` | `position` | `request_id` | `inquiry.request_id`, as text |
| `native_turn_id` | `origin.turn` | `native_turn_id` | `inquiry.origin.turn` |
| `native_item_id` | `origin.item` | `native_item_id` | `inquiry.origin.item` |
| `kind`, `title`, `text`, `detail` | the same of `content` | `kind`, `form`, `raw` | the same of `inquiry` |
| `complete` | `content.finished` | `status` | `state` |
| `raw` | `content.raw` | `response_id` | `answer_id` |
| | | `error` | `error` |

JSON columns keep the form of K2: sorted keys, no spaces, ASCII escapes; `None` is NULL; an empty `failure.details` is `{}`.

### M3 · Changes of behaviour, all wanted

| Before | After |
|---|---|
| `save_progress` stored the agent half of the session only if the caller had changed its `revision` | `advance` stores it when `agent` is given |
| The caller chose the next `revision`, `version` and `updated_at` in `save_progress`, and could go backwards | the store adds one and uses the clock |
| `save_progress` returned nothing | `advance` returns the stored dialogue, with the revision the next call needs |
| A session with `revision` or `version` 0 was refused by the database | the type refuses it before |
| A prompt could be made with an id of its own, which the database then refused | `entry_id` is required |
| A new session had another default title | "Untitled"; stored titles do not change |
| `availability` gave a flag and a reason that could contradict each other | one answer, `obstacle` |

Everything else in section K that is not a name stays: order, paging, search as plain text, transactions, one occupying turn per dialogue, cascade, the memory of removed ids, `epoch` and `cursor` across restarts.

### M4 · What each file changes

| File | Change |
|---|---|
| `infrastructure/store/sqlite.py` | the ports of D3 and the ways of M2. `SqliteStore`, its constructor, `start`, `close`, `epoch` and `cursor` keep their names: `cli.py`, the mount and two tests use them. The text of the tables is not touched |
| `infrastructure/runner/spawn.py` | reports of D4. An object gives `Wrote` in a `Report` whose `raw`, like the content's, is the object; `turn_id` and `item_id` go to `origin.turn` and `origin.item`, with the defaults of J4, and `type` to `content.kind`. Any other line, one too long included, gives `Noted`. `Report.turn` stays empty. `spawn_process` keeps its parameter names |
| `domain/__init__.py` | D7 |
| `tooling/layers.py` | `PORTS`: `multiagentg.domain.dialogue:DialogueReads` and `…:DialogueWrites`, both to `SqliteStore`, instead of `CodeStore`. The check reads only the methods written in each class body, so the ports and the store write theirs out, without inheriting them. Two docstrings use `domain/models.py` as an example of a path: use `domain/dialogue.py` |
| `tests/multiagentg/test_contract_store.py` | the names of M1 and the rules of M3. The assertions on tables, keys and raw rows are **not** touched. New: M5 |
| `tests/multiagentg/test_slice1_core.py` | the same; its test that the harness protocols exist becomes one of D8 |
| `tests/multiagentg/test_contract_runner.py`, `test_slice2_runner.py` | read `report.body` instead of `kind`, `item` and `message` |
| `tests/multiagentg/test_agent_server_mount.py` | the test that writes a session, a run and an item |
| `tests/multiagentg/test_capas.py` | the example path and the declared port |
| `tests/multiagentg/test_safety_risk.py` | a comment that names `domain/models.py` |
| `tests/multiagentg/test_contract_domain_records.py` | removed; D8 replaces it |
| `docs/architecture/layers.md` | the store port, the crossings between domain modules (count again with `mag capas --grafo`), the question of the gate, and the contracts without an adapter: now `AgentDriver`, `ThreadArchive`, `AgentLink`, `DialogueQueries` and `DialogueCommands` |
| `docs/specs/001-orchestration/spec.md` | one dated note in English at the head of sections 3 and 4 that sends to D and M1. Its body stays as written, except, since 2026-12-27, the two interface listings of section 3 and the line of access levels of section 4, which give a summary of what is in force, with a dated note in section 3 |

ADR-0071, ADR-0072 and the dated reports keep the old names: they are records of their day.

### M5 · Test of the file format

With raw SQL and no help from the store, make a database as an installed version leaves it: the tables of `test_contract_store.py`, and in them one row of each kind with **every** column filled, plus one with every optional column NULL. The store opens it and gives each value in the field that M2 says. Then the reverse: the store writes the same values into an empty file, and raw SQL finds the same rows. A swapped pair of columns must turn it red, so every value is different.

---

## Tasks

| Task | Delivers | Needs | Tests that must be green |
|---|---|---|---|
| R1 | `scripts/ci.sh`, `scripts/ci.ps1`, the three files of T, and the entries of `LECTURA_LOCAL` | nothing | `tests/scripts/test_ci_scripts.py`, `test_powershell_cache.py`, `test_telemetria_powershell.py`; `test_lectura_de_subprocesos.py`, `test_cotas_de_tiempo.py` |
| R2 | `dialogue.py`, `driving.py`, `dialogue_service.py` and the tests of D8, except the one on `SqliteStore` | nothing | the new ones |
| R3 | the store on the new ports, `PORTS`, M5 | R2, `fix/041-audit` merged | `test_contract_store`, `test_slice1_core`, `test_agent_server_mount`, `test_emparejamiento`, `test_health_cli`, `test_bench_rankings`, `test_capas` |
| R4 | the runner on `Report` | R2, `fix/041-audit` merged | `test_contract_runner`, `test_slice2_runner` |
| R5 | `git rm` of `harness.py`, `models.py` and `test_contract_domain_records.py`; the facade; the documents | R3, R4 | `test_capas`, D8, the origin gate |

R1 is independent and can have its own author. R2 to R5 are one author's, in that order.

Steps of every task:

- [ ] For each "Defect not to carry" of the task, a test. The measured behaviour is described here, so its failure is known without the old file.
- [ ] The tests of the row with `-n0`, then `ruff format`, `ruff check`, `ty check --python-platform linux`, `mag capas --check`. R1 also runs both scripts by hand, on `sh`, PowerShell 7 and 5.1, dry and real for `suppressions`.
- [ ] The version, on every surface its test checks, and `uv.lock`, in the same commit. The orchestrator assigns the number.
- [ ] One commit per task, without any AI signature; neither message nor comment says where code comes from (ADR-0013).
- [ ] The report lists what was read, states that the clean-room rule was kept, and gives any requirement that had to be asked for. The answer is added here.

**Also in R5, by decision (2026-12-26).** `LICENSE` carries the standard MIT text with `Copyright (c) 2026 gdesousa-dev`.
`.github/workflows/tests.yml` is new, written from `CLAUDE.md` section 5, the guides and the tests that read it, without opening the one it
replaces. `pyproject.toml` keeps every fact (names, versions, dependencies and tool options) and has its own order and comments.

At the end of R5 these find nothing in `src/` or `tests/`:

```
git grep -nE 'domain[./](models|harness)\b|\bCode(Session|Run|Item|Prompt|Store|Page|Detail|Catalog|Model)\b|\bHarness(Event|Connection|Selection|Factory)\b' -- src tests
```

## For the auditor

- Compare old and new: private names, order of helpers, comments, help text and free messages. The interface is what must differ now. Ids of checks, option names, the commands of S1, stored words, column names and the words of `FailureKind` are fixed and will match.
- Check M1 row by row: every old field and method has a place in the new types.
- Measure the likeness again on the seven paths and on the three new modules, with the same tool as before.
