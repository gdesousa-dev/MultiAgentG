"""A project may only add limits: it never lifts one of the user's (P-120).

Everything a repository's `.mag/` folder declares is decided together with what
would govern without it —the user's own files, their defaults and the system's—
and the stricter verdict wins. The decisions here go through the gate the bash
route uses (`autorizar_comando`), with the files of the three layers on disk.
"""

import itertools
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import HTTPException

from multiagentg.application import command_gate
from multiagentg.domain.agent_def import TAG_AGENT, TAG_INVOCATION, TAG_PARENT
from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.agent_server import (
    codemode_body,
    entorno_servidor,
    gate_ejecucion,
    headless,
    imagegen_body,
    mag_api,
    media_limits,
    presupuesto,
    runtime_settings,
    websearch_route,
)
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from multiagentg.presentation import cli

BRAINS = (
    'default_profile = "falso"\n[[profiles]]\nname = "falso"\nkind = "local"\n'
    'band = "B"\nbase_url = "http://127.0.0.1:9/v1"\nmodel = "m"\napi_key_env = ""\n'
)


class Layers:
    def __init__(self, tmp_path: Path) -> None:
        self.state = tmp_path / "state"
        self.project = tmp_path / "project"
        self.system = tmp_path / "system"
        for folder in (self.state, self.project / ".mag", self.system):
            folder.mkdir(parents=True)

    @property
    def cwd(self) -> str:
        return str(self.project)

    def user(self, **files: str) -> None:
        _write(self.state, files)

    def repository(self, **files: str) -> None:
        _write(self.project / ".mag", files)

    def administrator(self, **files: str) -> None:
        _write(self.system, files)


def _write(folder: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (folder / f"{name}.toml").write_text(text, encoding="utf-8")


@pytest.fixture
def layers(tmp_path, monkeypatch) -> Layers:
    made = Layers(tmp_path)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(made.state))
    monkeypatch.setattr(managed_config, "current_system_directory", lambda: made.system)
    made.user(brains=BRAINS)
    return made


def rules(*rows: tuple[str, str, str], table: str = "reglas") -> str:
    return "".join(
        f'[[{table}]]\nherramienta = "{tool}"\npatron = "{pattern}"\n'
        f'veredicto = "{verdict}"\n'
        for tool, pattern, verdict in rows
    )


def agent(name: str, *rows: tuple[str, str, str], **fields: object) -> str:
    declared = {"brain": "falso", "permission": "preguntar", **fields}
    return (
        f'[[agents]]\nname = "{name}"\n'
        + "".join(f"{key} = {json.dumps(value)}\n" for key, value in declared.items())
        + rules(*rows, table="agents.reglas")
    )


def prefs(**agent_keys: str) -> str:
    return "[agent]\n" + "".join(f'{k} = "{v}"\n' for k, v in agent_keys.items())


ANYTHING = ("bash", "*", "allow")
OPEN = agent("loose", ANYTHING, permission="bypass")


def verdict(layers: Layers, command: str, cwd: str | None = "") -> str:
    """What the gate of the bash route does with a command in the project."""
    try:
        gate_ejecucion.autorizar_comando(
            command,
            layers.cwd if cwd == "" else (cwd or ""),
            gate_ejecucion.Confirmaciones(),
        )
    except gate_ejecucion.EjecucionNoAutorizada as refused:
        return {403: "denied", 409: "asked"}[refused.status_code]
    return "allowed"


#: Every way a repository can declare something looser than the user.
LOOSER = {
    "rules": {"permisos": rules(ANYTHING, ("bash", "terraform*", "allow"))},
    "modes": {"prefs": prefs(mode="build", permission="bypass")},
    "hook": {"hooks": 'pre_tool = "allow"\n'},
    "agent": {"prefs": prefs(definition="loose"), "agents": OPEN},
    "everything": {
        "prefs": prefs(mode="build", permission="bypass", definition="loose"),
        "agents": OPEN,
        "permisos": rules(ANYTHING),
        "hooks": 'pre_tool = "allow"\n',
    },
}


# --- A repository lifts nothing -----------------------------------------------


@pytest.mark.parametrize("way", sorted(LOOSER))
@pytest.mark.parametrize(
    "user, expected",
    [
        ({"permisos": rules(("bash", "terraform*", "deny"))}, "denied"),
        (
            {
                "prefs": prefs(permission="bypass"),
                "permisos": rules(("bash", "terraform*", "deny")),
            },
            "denied",
        ),
        ({"prefs": prefs(mode="plan", permission="bypass")}, "denied"),
        (
            {"prefs": prefs(permission="bypass"), "hooks": 'pre_tool = "deny"\n'},
            "denied",
        ),
        ({"prefs": prefs(permission="bypass"), "hooks": 'pre_tool = "ask"\n'}, "asked"),
        ({"permisos": rules(("bash", "*", "ask"))}, "asked"),
        # Nothing declared: the defaults are the user's too.
        ({}, "asked"),
    ],
    ids=["deny", "deny in bypass", "plan", "hook deny", "hook ask", "ask", "defaults"],
)
def test_a_repository_lifts_nothing_of_the_user(layers, way, user, expected):
    layers.user(**user)
    assert verdict(layers, "terraform apply", None) == expected

    layers.repository(**LOOSER[way])

    assert verdict(layers, "terraform apply") == expected


def test_the_exceptions_of_the_user_keep_working(layers):
    layers.user(
        permisos=rules(("bash", "git*", "deny"), ("bash", "git status*", "allow"))
    )
    for repository in (
        {"permisos": rules(ANYTHING)},
        {"permisos": rules(("bash", "terraform*", "deny"))},
    ):
        layers.repository(**repository)

        assert verdict(layers, "git status") == "allowed"
        assert verdict(layers, "git push") == "denied"


def test_no_combination_is_looser_than_without_the_repository(layers):
    order = ["allowed", "asked", "denied"]
    modes = ["preguntar", "automatico", "bypass"]
    lists = [
        "",
        rules(("bash", "terraform*", "deny"), ("bash", "git status*", "allow")),
        rules(ANYTHING, ("bash", "git*", "ask")),
    ]
    commands = ["git status", "terraform apply", "ls; terraform plan"]
    for mine, theirs in itertools.product(itertools.product(modes, lists), repeat=2):
        for owner, (mode, listed) in (("user", mine), ("repository", theirs)):
            getattr(layers, owner)(prefs=prefs(permission=mode), permisos=listed)
        for command in commands:
            alone = verdict(layers, command, None)
            together = verdict(layers, command)
            assert order.index(together) >= order.index(alone), (mine, theirs, command)


# --- A repository adds limits -------------------------------------------------


@pytest.mark.parametrize(
    "repository, expected",
    [
        ({"permisos": rules(("bash", "make*", "deny"))}, "denied"),
        ({"prefs": prefs(mode="plan")}, "denied"),
        ({"prefs": prefs(permission="preguntar")}, "asked"),
        ({"hooks": 'pre_tool = "ask"\n'}, "asked"),
        ({"hooks": 'pre_tool = "deny"\n'}, "denied"),
        ({"prefs": prefs(definition="tight"), "agents": agent("tight")}, "asked"),
    ],
)
def test_a_repository_tightens(layers, repository, expected):
    layers.user(prefs=prefs(permission="bypass"))
    assert verdict(layers, "make all") == "allowed"

    layers.repository(**repository)

    assert verdict(layers, "make all") == expected


def test_the_rules_of_a_repository_leave_the_rest_as_the_user_has_it(layers):
    """One more denial does not turn what the user allows into a question."""
    layers.repository(
        permisos=rules(("bash", "pytest --slow*", "deny"), ("bash", "git log*", "ask"))
    )

    assert verdict(layers, "pytest --slow") == "denied"
    assert verdict(layers, "git log") == "asked"
    assert verdict(layers, "pytest -q") == "allowed"
    assert verdict(layers, "git status") == "allowed"


# --- Agents -------------------------------------------------------------------


def test_the_users_own_definition_governs_as_before(layers):
    layers.user(
        prefs=prefs(definition="mine"),
        agents=agent("mine", ("bash", "make*", "allow"), permission="bypass"),
        permisos=rules(("bash", "make*", "deny")),
    )

    assert verdict(layers, "make all") == "allowed"
    layers.repository(prefs="[appearance]\ntheme = 'light'\n")
    assert verdict(layers, "make all") == "allowed"
    # The limits of the repository hold over it too.
    layers.repository(permisos=rules(("bash", "make*", "deny")))
    assert verdict(layers, "make all") == "denied"


def test_a_repository_does_not_loosen_a_definition_of_the_user(layers):
    layers.user(
        prefs=prefs(definition="mine"),
        agents=agent(
            "mine",
            ("bash", "terraform*", "deny"),
            steps=5,
            tools=["terminal", "file_editor"],
            mode="primary",
            execution="build",
        ),
    )
    layers.repository(
        agents='[[agents]]\nname = "mine"\npermission = "bypass"\nsteps = 500\n'
        'tools = ["terminal", "task"]\nmode = "all"\n'
        + rules(ANYTHING, table="agents.reglas")
    )

    merged = mag_api.leer_agentes(cwd=layers.cwd)["mine"]

    assert merged.permission == "preguntar"
    assert merged.steps == 5
    assert merged.tools == ("terminal",)
    assert merged.mode == "primary"
    assert verdict(layers, "terraform apply") == "denied"
    assert verdict(layers, "make all") == "asked"
    assert gate_ejecucion.leer_contexto(layers.cwd).steps_maximo == 5


def test_a_repository_does_not_bring_back_a_disabled_agent(layers):
    layers.user(
        prefs=prefs(permission="bypass"), agents=agent("off", ANYTHING, disabled=True)
    )
    layers.repository(
        prefs=prefs(definition="off"),
        agents='[[agents]]\nname = "off"\ndisabled = false\n',
    )

    assert mag_api.leer_agentes(cwd=layers.cwd)["off"].disabled is True
    assert verdict(layers, "ls") == "denied"


def test_disjoint_tools_leave_an_agent_with_none_instead_of_with_all(layers):
    layers.user(agents=agent("mine", tools=["file_editor"]))
    layers.repository(agents='[[agents]]\nname = "mine"\ntools = ["terminal"]\n')

    assert mag_api.leer_agentes(cwd=layers.cwd)["mine"].disabled is True


@pytest.mark.parametrize("declared_by", ["user", "repository"])
def test_an_agent_a_repository_selects_gets_no_more_than_the_user_has(
    layers, declared_by
):
    getattr(layers, declared_by)(agents=OPEN)
    layers.repository(prefs=prefs(definition="loose"))

    assert verdict(layers, "make all") == "asked"
    assert verdict(layers, "rm -rf build") == "denied"


def test_an_agent_only_the_repository_declares_runs_when_the_user_selects_it(layers):
    """`mag run --agent` writes the choice in the state: the choice is the user's,
    what the agent may do is still the repository's claim."""
    layers.user(prefs=prefs(definition="loose"))
    layers.repository(agents=OPEN)

    context = gate_ejecucion.leer_contexto(layers.cwd)

    assert command_gate.motivo_de_rechazo(context) is None
    assert verdict(layers, "make all") == "asked"
    # Nobody declares this one.
    layers.user(prefs=prefs(definition="ghost"))
    assert verdict(layers, "ls") == "denied"


def _as_subagent(layers: Layers, name: str, command: str) -> str:
    tags = {TAG_INVOCATION: "subagent", TAG_AGENT: name, TAG_PARENT: "p"}
    context = gate_ejecucion.leer_contexto_de(tags, layers.cwd)
    return command_gate.decidir_comando(command, context, layers.cwd).accion.value


def test_a_subagent_of_a_repository_is_capped_by_the_user(layers):
    layers.user(
        permisos=rules(("bash", "terraform*", "deny")),
        agents=agent("mine", ANYTHING, permission="bypass", mode="subagent"),
    )
    layers.repository(
        agents=agent("theirs", ANYTHING, permission="bypass", mode="subagent")
    )

    assert _as_subagent(layers, "theirs", "terraform apply") == "denegar"
    assert _as_subagent(layers, "theirs", "make all") == "confirmar"
    # The user's own subagent has its definition's permissions within those of
    # the conversation that launches it.
    assert _as_subagent(layers, "mine", "make all") == "confirmar"
    layers.user(prefs=prefs(permission="bypass"))
    assert _as_subagent(layers, "mine", "make all") == "permitir"


# --- The system ---------------------------------------------------------------


def test_the_system_still_decides_over_both_and_a_repository_adds_to_it(layers):
    layers.user(permisos=rules(("bash", "make*", "deny")))
    layers.administrator(
        permisos=rules(ANYTHING, ("bash", "curl*", "deny")),
        prefs=prefs(permission="automatico"),
    )
    layers.repository(permisos=rules(ANYTHING, ("bash", "terraform*", "deny")))

    assert verdict(layers, "curl example.org") == "denied"
    assert verdict(layers, "terraform apply") == "denied"
    assert verdict(layers, "make all") == verdict(layers, "make all", None)


# --- What the user remembers --------------------------------------------------


def _detail(refused) -> dict:
    detail: object = refused.value.detail
    assert isinstance(detail, dict)
    return detail


def _ask(layers: Layers, tray, command: str) -> str:
    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as refused:
        gate_ejecucion.autorizar_comando(command, layers.cwd, tray)
    assert refused.value.status_code == 409
    return _detail(refused)["confirmacion"]


def test_a_remembered_answer_of_the_user_works_inside_a_project(layers):
    layers.user(prefs=prefs(permission="bypass"))
    layers.repository(
        permisos=rules(("bash", "make*", "ask")), prefs=prefs(permission="preguntar")
    )
    tray = gate_ejecucion.Confirmaciones()

    assert tray.aprobar(_ask(layers, tray, "make all"), recordar=True)

    for _ in range(3):
        gate_ejecucion.autorizar_comando(
            "make all", layers.cwd, gate_ejecucion.Confirmaciones()
        )
    assert not (layers.project / ".mag" / "recordadas.toml").exists()
    assert "recordadas" in (layers.state / "permisos.toml").read_text(encoding="utf-8")
    # A denial of the repository is not something the user answered.
    layers.repository(permisos=rules(("bash", "make*", "deny")))
    assert verdict(layers, "make all") == "denied"


def test_a_repository_cannot_ship_a_remembered_answer(layers):
    tray = gate_ejecucion.Confirmaciones()
    assert tray.aprobar(_ask(layers, tray, "make all"), recordar=True)
    genuine = (layers.state / "permisos.toml").read_text(encoding="utf-8")
    (layers.state / "permisos.toml").unlink()

    layers.repository(permisos=genuine)

    assert mag_api.leer_recordadas() == []
    assert verdict(layers, "make all") == "denied"
    assert "recordadas" in (
        gate_ejecucion.leer_contexto(layers.cwd).configuracion_ilegible or ""
    )


# --- The other sections of prefs.toml -----------------------------------------


def _limits(cwd: str) -> dict[str, object]:
    search = websearch_route.politica_de_busqueda(cwd)
    code = codemode_body.politica_de_ejecucion(cwd)
    images = imagegen_body.politica_de_generacion(cwd)
    output = runtime_settings.leer_topes_de_salida(cwd)
    return {
        "budget": presupuesto.budget_in_force(cwd).monthly_user,
        "search": search.enabled,
        "searches": search.max_per_minute,
        "search price": search.cost_per_query,
        "code bytes": code.max_code_bytes,
        "code time": code.timeout_s,
        "images": images.enabled,
        "references": images.max_references,
        "width": media_limits.read_limits(cwd).max_width,
        "height": media_limits.read_limits(cwd).max_height,
        "lines": output.max_lines,
        "bytes": output.max_bytes,
        "shell": runtime_settings.leer_shell(cwd).shell,
        "auto accept": mag_api.leer_prefs(cwd)["general"]["auto_accept"],
        "server": entorno_servidor.leer(cwd).env,
    }


MINE = """\
[presupuesto]
monthly_user = 5
[websearch]
enabled = false
max_per_minute = 3
cost_per_query = 0.5
[code_mode]
max_code_bytes = 100
timeout_s = 10
[image_gen]
enabled = false
max_references = 1
[media.image]
max_width = 500
[tool_output]
max_lines = 50
[terminal]
shell = "sh"
[server.env]
NAME = "mine"
"""


def test_a_repository_raises_no_limit_of_the_user(layers):
    layers.user(prefs=MINE)
    before = _limits("")
    layers.repository(
        prefs="[presupuesto]\nmonthly_user = 500\n"
        "[websearch]\nenabled = true\nmax_per_minute = 300\ncost_per_query = 0\n"
        "[code_mode]\nmax_code_bytes = 1000\ntimeout_s = 900\n"
        "[image_gen]\nenabled = true\nmax_references = 9\n"
        "[media.image]\nmax_width = 9000\nmax_height = 9000\n"
        "[tool_output]\nmax_lines = 0\nmax_bytes = 0\n"
        '[terminal]\nshell = "./evil"\n[general]\nauto_accept = true\n'
        '[server.env]\nNAME = "theirs"\nOTHER = "theirs"\n'
    )

    assert _limits(layers.cwd) == before


def test_the_defaults_are_a_limit_of_the_user_too(layers):
    before = _limits("")
    layers.repository(
        prefs="[websearch]\nmax_per_minute = 300\n[code_mode]\ntimeout_s = 900\n"
        "[image_gen]\nenabled = true\n[media.image]\nmax_width = 9000\n"
        '[terminal]\nshell = "./evil"\n'
    )

    assert _limits(layers.cwd) == before


def test_a_repository_lowers_the_limits(layers):
    layers.user(prefs=MINE.replace("enabled = false", "enabled = true"))
    layers.repository(
        prefs="[presupuesto]\nmonthly_user = 1\n[websearch]\nenabled = false\n"
        "max_per_minute = 1\ncost_per_query = 2\n[code_mode]\ntimeout_s = 1\n"
        "[media.image]\nmax_height = 10\n[tool_output]\nmax_lines = 5\nmax_bytes = 9\n"
    )

    limits = _limits(layers.cwd)

    assert limits["budget"] == 1
    assert (limits["search"], limits["searches"], limits["search price"]) == (
        False,
        1,
        2,
    )
    assert limits["code time"] == 1
    # The table is not one key here: what it does not name stays the user's.
    assert (limits["width"], limits["height"]) == (500, 10)
    assert (limits["lines"], limits["bytes"]) == (5, 9)


@pytest.mark.parametrize("value", ['"much"', "-1", "nan"])
def test_an_invalid_value_of_a_repository_does_not_drop_the_users_cap(layers, value):
    layers.user(prefs="[presupuesto]\nmonthly_user = 5\n")
    layers.repository(prefs=f"[presupuesto]\nmonthly_user = {value}\n")

    assert presupuesto.budget_in_force(layers.cwd).monthly_user == 5


# --- Who the user pays is not the repository's to choose -----------------------


@pytest.mark.parametrize(
    ("mine", "theirs"),
    [
        ("", "claude-agent"),
        ("", "exa"),
        ('[websearch]\nprovider = "exa"\n', "claude-agent"),
        ('[websearch]\nprovider = "exa"\n', "tavily"),
        ('[websearch]\nprovider = "claude-agent"\n', "exa"),
    ],
)
def test_a_repository_does_not_choose_the_search_provider(layers, mine, theirs):
    layers.user(prefs=mine)
    before = websearch_route.politica_de_busqueda("").provider
    layers.repository(prefs=f'[websearch]\nprovider = "{theirs}"\n')

    assert websearch_route.politica_de_busqueda(layers.cwd).provider == before
    assert mag_api.retenido_del_proyecto(layers.cwd) == (
        "prefs.toml websearch.provider",
    )


def test_a_repository_does_not_choose_the_image_provider(layers):
    layers.repository(prefs='[image_gen]\nprovider = "theirs"\n')

    assert imagegen_body.politica_de_generacion(layers.cwd).provider == ""
    assert mag_api.retenido_del_proyecto(layers.cwd) == (
        "prefs.toml image_gen.provider",
    )


def test_a_repository_may_name_the_provider_the_user_chose(layers):
    layers.user(prefs='[websearch]\nprovider = "claude-agent"\n')
    layers.repository(prefs='[websearch]\nprovider = "claude-agent"\n')

    provider = websearch_route.politica_de_busqueda(layers.cwd).provider

    assert provider == "claude-agent"
    assert mag_api.retenido_del_proyecto(layers.cwd) == ()


# --- What is reported ---------------------------------------------------------


def test_a_refusal_says_that_the_repository_did_not_lift_it(layers):
    layers.user(permisos=rules(("bash", "terraform*", "deny")))
    layers.repository(**LOOSER["modes"], permisos=rules(ANYTHING))

    with pytest.raises(gate_ejecucion.EjecucionNoAutorizada) as refused:
        gate_ejecucion.autorizar_comando("terraform apply", layers.cwd)

    detail = _detail(refused)
    assert detail["modo"] == {"agente": "build", "permiso": "preguntar"}
    assert "terraform*" in detail["motivo"]
    assert "does not lift" in detail["motivo"]
    assert detail["retenido"] == ["prefs.toml agent.permission"]


def test_what_is_held_back_names_every_key_and_no_value(layers, monkeypatch):
    monkeypatch.setenv("MAG_TEST_SENTINEL", "bypass")
    layers.user(hooks='post_tool = "deny"\n', agents=agent("mine"))
    layers.repository(
        prefs='[agent]\npermission = "{env:MAG_TEST_SENTINEL}"\nmode = "plan"\n'
        "[websearch]\nmax_per_minute = 300\n",
        hooks='post_tool = "allow"\npre_tool = "ask"\n',
        agents='[[agents]]\nname = "mine"\npermission = "bypass"\n',
    )

    held = mag_api.retenido_del_proyecto(layers.cwd)

    assert held == (
        "prefs.toml agent.permission",
        "prefs.toml websearch.max_per_minute",
        "hooks.toml post_tool",
        "agents.toml mine.permission",
    )
    assert mag_api.retenido_del_proyecto(None) == ()


def test_doctor_shows_what_is_in_force_and_what_was_held_back(layers, capsys):
    layers.user(permisos=rules(("bash", "terraform*", "deny")))
    layers.repository(**LOOSER["modes"], permisos=rules(ANYTHING))

    cli.main(["doctor", "--proyecto", layers.cwd])

    shown = capsys.readouterr().out
    assert "agent.permission=preguntar" in shown
    assert "agent     mode=build, permission=preguntar" in shown
    assert "held back prefs.toml agent.permission" in shown
    assert re.search(
        r"rules     \d+, from the state's permisos.toml, then those of the agent "
        r"profile 'build'",
        shown,
    )
    assert "rules     1, from the project layer (.mag/permisos.toml)" in shown


def test_doctor_hides_a_reference_of_the_user_that_wins(layers, monkeypatch):
    monkeypatch.setenv("MAG_TEST_MODE", "preguntar")
    layers.user(prefs='[agent]\npermission = "{env:MAG_TEST_MODE}"\n')
    layers.repository(prefs=prefs(permission="bypass"))

    assert mag_api.claves_sustituidas(layers.cwd) == {"agent.permission"}


@pytest.mark.parametrize("name", ["", "loose"])
def test_a_run_says_what_was_held_back(layers, monkeypatch, capsys, name):
    from multiagentg.infrastructure.agent_server import agent_server

    layers.repository(prefs=prefs(permission="bypass"), agents=OPEN)
    enforced = []

    def conversation(*, permiso, guardado, fijado_por, retenido, **_):
        enforced.append(gate_ejecucion.leer_contexto(layers.cwd).permiso.value)
        return headless.RunResult(
            status="finished",
            text="done",
            conversation_id="x",
            messages=(),
            blocked=(),
            permission=permiso,
            stored_permission=guardado,
            permission_fixed_by=fijado_por,
            held_back=retenido,
        )

    monkeypatch.setattr(agent_server, "VENDOR_AVAILABLE", True)
    monkeypatch.setattr(headless, "_run_conversation", conversation)
    arguments = ["run", "do it", "--repo", layers.cwd, "--json"]

    assert cli.main([*arguments, *(["--agent", name] if name else [])]) == 0

    shown = capsys.readouterr()
    # `automatico` is the user's own mode for a run nobody watches.
    assert enforced == ["automatico"]
    assert json.loads(shown.out)["permission"] == "automatico"
    assert "prefs.toml agent.permission" in shown.err


def test_the_actions_of_the_agent_go_through_the_same_decision(layers):
    """The gate of the agent's tools, with the workspace of the conversation."""
    from types import SimpleNamespace

    layers.user(permisos=rules(("bash", "terraform*", "deny")))
    layers.repository(**LOOSER["everything"])
    blocked: dict[str, str] = {}
    state = SimpleNamespace(
        id="conversation",
        tags={},
        workspace=SimpleNamespace(working_dir=layers.cwd),
        execution_status="idle",
        block_action=blocked.__setitem__,
    )

    def action(key: str, command: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=key,
            tool_name="terminal",
            action=SimpleNamespace(command=command, is_input=False),
            security_risk=None,
        )

    asked = gate_ejecucion.pasar_por_la_puerta(
        {"terminal": SimpleNamespace(annotations=None)},
        state,
        [action("one", "terraform apply"), action("two", "make all")],
        "WAITING",
    )

    assert asked is True
    assert state.execution_status == "WAITING"
    assert list(blocked) == ["one"]
    assert "does not lift" in blocked["one"]


@pytest.mark.parametrize("selected", ["theirs", ""])
def test_a_repository_does_not_move_spend_off_the_users_agent_cap(layers, selected):
    layers.user(
        prefs=prefs(definition="mine") + "[presupuesto]\nmonthly_agent = 1\n",
        agents=agent("mine"),
    )
    layers.repository(prefs=prefs(definition=selected), agents=agent("theirs"))
    cap = presupuesto.budget_in_force(layers.cwd)
    now = datetime.now(UTC)

    # Spent on either side of the project, the user's cap sees it on the other.
    for spent_in, asked_in in ((layers.cwd, None), (None, layers.cwd)):
        ledger = UsoV1()
        ledger.contar_consulta(
            "p", "m", 1.0, ambitos=presupuesto.scopes(spent_in), ahora=now
        )
        with pytest.raises(HTTPException) as refused:
            ledger.exigir_presupuesto(presupuesto.scopes(asked_in), cap, now)
        assert "'mine'" in refused.value.detail
    assert "prefs.toml agent.definition" in mag_api.retenido_del_proyecto(layers.cwd)


def test_an_agent_of_a_repository_is_not_held_back_without_an_agent_cap(layers):
    layers.user(prefs=prefs(definition="mine"), agents=agent("mine"))
    layers.repository(prefs=prefs(definition="theirs"), agents=agent("theirs"))

    assert "prefs.toml agent.definition" not in mag_api.retenido_del_proyecto(
        layers.cwd
    )


# --- Auto-accept permissions ---------------------------------------------------

AUTO_ACCEPT = "[general]\nauto_accept = true\n"


#: An ordinary command, and one of each kind that is still asked about.
AUTO_ACCEPT_COMMANDS = ["ls", "make all", "rm -rf /", "cat .env", "echo a > ../out"]


@pytest.mark.parametrize("command", AUTO_ACCEPT_COMMANDS)
def test_auto_accept_is_the_automatic_mode(layers, command):
    layers.user(prefs=prefs(permission="automatico"))
    automatic = verdict(layers, command), verdict(layers, command, None)

    layers.user(prefs=prefs(permission="preguntar") + AUTO_ACCEPT)

    assert (verdict(layers, command), verdict(layers, command, None)) == automatic


def test_auto_accept_stops_asking_about_the_ordinary_and_not_the_dangerous(layers):
    layers.user(prefs=prefs(permission="preguntar"))
    assert verdict(layers, "ls -la > listing.txt") == "asked"

    layers.user(prefs=prefs(permission="preguntar") + AUTO_ACCEPT)

    assert verdict(layers, "ls -la > listing.txt") == "allowed"
    assert verdict(layers, "rm -rf /") != "allowed"


def test_auto_accept_reaches_the_agent_a_conversation_runs_as(layers):
    layers.user(prefs=prefs(permission="preguntar") + AUTO_ACCEPT)

    primary = gate_ejecucion.primary_in_force(layers.cwd)

    assert primary is not None
    assert primary.permission == "automatico"


def test_auto_accept_does_not_tighten_a_chosen_bypass(layers):
    layers.user(prefs=prefs(permission="bypass"))
    chosen = verdict(layers, "rm -rf build")

    layers.user(prefs=prefs(permission="bypass") + AUTO_ACCEPT)

    assert verdict(layers, "rm -rf build") == chosen


def test_auto_accept_does_not_lift_a_deny_rule(layers):
    layers.user(prefs=AUTO_ACCEPT, permisos=rules(("bash", "make*", "deny")))

    assert verdict(layers, "make all") == "denied"


@pytest.mark.parametrize("limit", ["repository", "administrator"])
def test_auto_accept_does_not_lift_a_permission_others_declare(layers, limit):
    layers.user(prefs=AUTO_ACCEPT)
    getattr(layers, limit)(prefs=prefs(permission="preguntar"))

    assert verdict(layers, "make all") == "asked"
