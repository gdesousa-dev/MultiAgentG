# Image generation: the experimental surface behind `image_gen`

Generating an image is an action the product performs in the user's name and
pays for: it goes out to a third party and it writes a file on disk. This guide
says what each knob does, where it lives and where it is enforced.

**The surface is experimental and off by default.** With `image_gen.enabled`
false —the value it ships with— the tool is not registered at all: the name is
not in the agent's registry, an agent that asks for it gets the tolerance's
warning, and no step of a generation is decided. Nothing half-enabled rides on
the default.

Four knobs, one section of the product's own configuration:

| Knob | Default | What it does |
|---|---|---|
| `enabled` | `false` | The experimental flag and the off switch. With `false` nothing is registered, nobody is asked, no file is written and nothing is counted. |
| `provider` | *(absent)* | Which provider answers a generation. Absent names none, which is the default: no image service is approved yet. |
| `max_references` | `4` | How many edit references one generation may carry —the images it EDITS, not the ones it starts from. |
| `cost_per_image` | *(absent)* | What ONE image of that provider costs. Absent means "no price declared": generations are counted without money, exactly as a brain profile without a declared price counts its tokens and says so. |

`cost_per_image` is written by you because this repo holds no price table and a
provider's name says nothing about what it charges today. A number nobody wrote
is never shown as if it had been measured.

## Where they live

```toml
# The state folder of the product, for every conversation on this machine:
[image_gen]
enabled = true
provider = "un-proveedor-aprobado"
max_references = 2
cost_per_image = 0.04
```

```toml
# A project's own layer, .mag/prefs.toml next to its working tree (P-120):
# it switches the surface off or lowers its limits, and does not switch it on;
# everything it does not name keeps the value of the state folder.
[image_gen]
enabled = false
```

The section is read from the two files it lives in, the same way the monthly
budget reads `[presupuesto]`: the reader `leer_prefs` projects only the sections
the product announces in its defaults, and a knob that reader drops is a knob
nobody can turn. An invalid value names the key
(`image_gen.max_references debe ser un número entero`), and a hand-edited file
that cannot be read leaves the DEFAULTS in force —the surface off— and says so
in the log.

**The provider's key is not in this file.** It goes to the protected store, like
every other credential, and `mag server` loads it into the environment at
startup; the generation reads it from there by the provider's `secret_name` and
no answer, argument, log or file of the pipeline carries it.

**There is no approved provider yet.** The closed registry of image providers
ships empty, and a policy that names one the product does not have is refused
with the valid ones instead of falling back to a service nobody chose. The only
external service the product already speaks is the search provider
(`infrastructure/web/providers.py`, Tavily), which does not generate images; an
approved image service is a new entry in that registry plus the client that
speaks its protocol, never a change to the pipeline.

## How a generation is decided, in order

A generation is decided in this order, and a refusal at any step leaves nothing
behind —no request, no socket, no file, no line in the accounting:

1. **off** — with `enabled = false` the answer says which knob to turn back on.
2. **the gate** — the tool is one more tool of the agent, so its action is
   decided by the execution gate every action goes through: `plan` denies it
   because it writes a file, `preguntar` asks for it, `bypass` lets it through,
   and the `pre_tool` hook in `deny` denies it like any other. On top of that
   the tool's own name and its save path are the operand a rule of
   `permisos.toml` names: `image_gen * deny` denies it in every mode,
   `image_gen *secretos* deny` denies the ones writing there, and a protected
   path (the state `.env`, which carries the token, P-075) is denied whatever
   the rules say.
3. **the provider** — the one the policy names, from the closed list, or the
   refusal with the valid names.
4. **the destination** — the same rule the agent's `webfetch` tool applies
   (P-117): loopback, link-local and the cloud metadata address are not the web.
5. **the prompt, the references and the path** — a prompt with no text, more
   references than the policy allows, a reference that does not exist and an
   empty save path are refused before anyone is asked.
6. **the generation** — the provider answers, and the image is written to the
   declared file with its parent directory created when it does not exist. A
   relative path resolves against the conversation's working directory.
7. **the cost** — one counted call in the one accounting (`UsoV1`), beside the
   profiles of `/v1`, with the declared price or with none.

## Background completion

A generation is long, so the agent can ask for it in the background
(`background: true`). The call answers immediately with a job key and the state
`running`; the work continues in a thread, the image reaches its file, the cost
lands in the accounting, and the conversation gets an environment message saying
which job finished and where its image is. Calling the tool again with that key
in `job_id` returns the finished generation —its file, its price and whether it
reached the accounting— and a job that failed is collected with its error. The
job registry is memory, not a store: a job that outlives the process has already
left its file and its notification.

## What the agent sees

The tool is `image_gen` and its arguments are the prompt, the save path
(`output_path`), the edit references (`reference_images`, paths of the images
the generation edits), the background flag and the job key. The key of the
provider never travels in the arguments, in the answer or in any file.