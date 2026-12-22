# Orchestration model

> Translated, with nothing added, from the section "Modelo de orquestación confirmado" of the project memory file retired by spec 006 (lines 30-45 at `4247b06d`).

- **Product**: a local code-execution agent, driven by a remote brain. It is
  not a chat: it opens a folder, starts a coding agent, streams in real time
  and asks for permission before acting.
- **Brains**: three first-class ones (Arena, reserved until its API exists;
  remote OpenAI-compatible; local LLM via Ollama) on top of LiteLLM; TOML
  profiles in the state directory, keys only in the environment.
  Failover by bands S/A/B/C within a band.
- **Brain gateway**: our own `/v1` and `/brain/v1` surfaces share one
  execution pipeline (`infrastructure/agent_server/brain_gateway.py`); the
  harness protocols (Anthropic Messages, OpenAI Responses) are translated at
  the infrastructure boundary (`harness_protocols.py`), and a harness session
  header is request-scoped affinity metadata only, never a credential, a
  store or a log line.
- **Layers**: Presentation → Application → Domain → Infrastructure (R1–R6,
  `mag capas --check`). Ports next to whoever consumes them; adapters in
  infrastructure.
- **Agent**: the loop (tools, MCP, skills, hooks, terminal, conversations) is
  provided by the vendored server in `vendor/`, mounted behind `mag`; our own
  part is the brain router, the configuration, the vault, the installer and the
  development tools.

`docs/architecture/layers.md` is authoritative for the layer order: the list above
keeps the source's order, which differs from the depth rule of `layers.md` §1.
