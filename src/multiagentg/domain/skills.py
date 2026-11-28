"""The `skill` permission action: which skill, by its own name (B-30).

The vendored agent uses a skill through `invoke_skill`, whose only operand is the
name of the skill it loads (`vendor/openhands/sdk/tool/builtins/invoke_skill.py`:
`InvokeSkillAction.name`). Until now the gate only decided the COMMAND a skill's
content runs (`infrastructure/agent_server/gate_superficies.py`, `ORIGEN_SKILL`),
and the skill itself was ungated: loading one is free in every mode.

Here the skill becomes one more resource of the family that already exists —
`(tool, pattern)`, the same `read`/`edit`/`mcp:<server>:<tool>`/`pregunta`/`webfetch`
pairs `domain.risk.reglas.Regla` matches— with the skill's own name as the pattern:

    [[reglas]]
    herramienta = "skill"
    patron     = "pdf-tools"
    veredicto  = "deny"

A rule denies ONE skill and only that one; the pattern is a fnmatch wildcard, so
`skill deploy*` denies every skill whose name starts with `deploy` and `skill *`
denies them all. Nothing new is decided here: this module says which tool name and
which operand, and `domain.risk.reglas.regla_ganadora` —the single decision of the
product— says allow, ask or deny. A skill without a rule keeps the default of every
other tool: `ask`.

Two names, and they are not the same one on purpose:

- `HERRAMIENTA` is what a rule of `permisos.toml` writes, `skill`: it is short and
  it names the thing being governed, not the button that triggers it. It is the
  identity of the pair, exactly as `webfetch` is the identity of the web tool
  (`infrastructure/web/fetch.py:43`) and `pregunta` of the question tool;
- `HERRAMIENTA_DEL_VENDOR` is what the vendored agent actually calls,
  `invoke_skill` (`vendor/openhands/sdk/tool/builtins/invoke_skill.py`, whose
  `InvokeSkillTool` the registry keys by that name). The gate compares the action
  against THIS one and builds the pair with `HERRAMIENTA`, so a rule never has to
  know what the vendor calls a tool and the vendor can rename it without changing
  a single rule.

It is pure: no I/O, no vendor import.
"""

#: The tool name a rule of `permisos.toml` names a skill by. It is the identity of
#: the pair the rule matches, not the name of the action that triggers it.
HERRAMIENTA = "skill"
#: The name the vendored tool that loads a skill is called by. It is what an action
#: of the agent carries as `tool_name`, and the gate checks against this one.
HERRAMIENTA_DEL_VENDOR = "invoke_skill"


def recurso(nombre: object) -> tuple[str, str] | None:
    """`(skill, name)` for the permission rules, or None if it is not a skill.

    The name is the operand, exactly as a URL is `webfetch`'s: the pattern of the
    rule is tested against it and nothing else. An empty name, or one that is not
    text, is not a resource —a rule with nothing to match would silently deny or
    allow everything, and that is decided by the pattern, never by a missing name.
    """
    if not isinstance(nombre, str):
        return None
    texto = nombre.strip()
    return (HERRAMIENTA, texto) if texto else None


__all__ = ["HERRAMIENTA", "HERRAMIENTA_DEL_VENDOR", "recurso"]
