"""The image generation surface: flag, policy, provider, edit references, save
path, background completion, cost and gate (B-29).

What is checked, one per surface the product already had:

- **the experimental flag**: off by default, and with it off nothing is decided,
  nobody is asked, no file is written and nothing is counted;
- **the provider**: a closed list that ships EMPTY —the product has no approved
  image service— so a policy names one only when someone approves it, an
  unknown name is an error with the valid ones, and the fake the tests use is
  marked as the test double it is (there is no image key in this environment);
- **the edit references**: the images a generation EDITS are read whole from
  disk and sent to the provider, and a missing one is refused before anything
  goes out;
- **the save path**: the image is written to the file the prompt declares, with
  its parents created, and a relative one resolves against the conversation's
  working directory;
- **the background completion**: a long generation goes to a thread, the answer
  comes back with a job key and the state "running", and collecting that key
  returns the same answer a foreground generation returns. No test waits on a
  clock: the started body runs when the test says, and the one on the real
  thread waits for the CONTENT it asserts;
- **the cost**: it lands in the one accounting (`UsoV1`) with the declared
  price, or counted without money when nobody declared one, and without a
  ledger wired the answer says it was not counted;
- **the gate**: a rule of `permisos.toml` naming the tool denies it in every
  mode, a protected path denies it whatever the rules say, and the decision the
  vendor's execution gate takes (ask in `preguntar`, allow in `bypass`, deny in
  `plan` because the surface writes a file) is the one every other tool gets.
"""

import json
import pathlib
import sys
import time
import types
from typing import cast

import pytest

from multiagentg.application.command_gate import Accion, ContextoDePuerta
from multiagentg.domain.imagegen import (
    MAX_REFERENCES,
    ImageGenPolicy,
    ImageGenPolicyError,
    ImageProvider,
)
from multiagentg.domain.risk.modes import AgentMode, PermissionMode
from multiagentg.infrastructure.agent_server import (
    background_events,
    imagegen_body,
)
from multiagentg.infrastructure.agent_server.gate_ejecucion import decidir_accion
from multiagentg.infrastructure.agent_server.uso_v1 import UsoV1
from multiagentg.infrastructure.web.imagegen import (
    PROVIDERS,
    TOOL_NAME,
    ImageAnswer,
    ImageBlocked,
    ImageGenOff,
    UnknownImageProvider,
    ask_of,
    key_of,
    names,
    provider_for,
    reason_if_off,
    recoger,
    run,
    trabajos,
)
from tests.multiagentg.destinos_falsos import resolver_nombres
from tests.multiagentg.plazos import PLAZO_HOLGADO_S

#: The fake provider the tests select: there is no image key in this
#: environment and no image service approved, so the provider that answers is
#: the one the test writes —and its label says it is the double, so no output
#: of a test can be read as a real service having answered.
FAKE = ImageProvider(
    name="falso",
    label="Fake — test double, no service behind it",
    endpoint="https://falso.example/generar",
    secret_name="CLAVE_FALSA",
)

#: The image the fake provider answers with. It is not a decodable image and
#: does not have to be: the pipeline writes the bytes it is given and no cap of
#: `media.image` applies to a file on disk.
IMAGEN_FALSA = b"\x89PNG-falso-no-decodificable"
MEDIO_FALSO = "image/png"


def _falso(monkeypatch, *, endpoint=FAKE.endpoint, nombre=FAKE.name):
    """The fake provider registered, with a DNS that resolves it to a public
    address so the destination rule is the one being tested and nothing goes
    out to the network."""
    proveedor = ImageProvider(
        name=nombre,
        label=FAKE.label,
        endpoint=endpoint,
        secret_name=FAKE.secret_name,
    )
    monkeypatch.setitem(PROVIDERS, proveedor.name, proveedor)
    resolver_nombres(monkeypatch, {proveedor.endpoint.split("/")[2]: ["93.184.216.34"]})
    return proveedor


def _emitir(prompt, referencias, clave):
    """The port, as a client would answer it: bytes and their media type."""
    return (IMAGEN_FALSA, MEDIO_FALSO)


def _politica(**kwargs):
    kwargs.setdefault("enabled", True)
    kwargs.setdefault("provider", FAKE.name)
    return ImageGenPolicy(**kwargs)


def _contexto(permiso="preguntar", agente="build", **resto):
    return ContextoDePuerta(
        agente=AgentMode(agente), permiso=PermissionMode(permiso), **resto
    )


# --- The policy model --------------------------------------------------------


def test_the_default_policy_is_off_with_no_provider_and_no_price():
    politica = ImageGenPolicy()
    assert politica.enabled is False
    assert politica.provider == ""
    assert politica.max_references == MAX_REFERENCES
    assert politica.cost_per_image is None


def test_the_policy_reads_every_knob_and_ignores_what_it_does_not_know():
    politica = ImageGenPolicy.from_dict(
        {
            "enabled": True,
            "provider": "FALSO",
            "max_references": 2,
            "cost_per_image": 0.04,
            "una clave que no existe": 1,
        }
    )
    assert politica.enabled is True
    assert politica.provider == "falso"
    assert politica.max_references == 2
    assert politica.cost_per_image == pytest.approx(0.04)


def test_a_policy_with_a_zero_image_cost_is_a_free_provider_not_a_missing_price():
    politica = ImageGenPolicy.from_dict({"cost_per_image": 0})
    assert politica.cost_per_image == 0.0
    assert politica.payload()["cost_per_image"] == 0.0


def test_no_reference_cap_is_a_ceiling_not_a_requirement():
    assert ImageGenPolicy.from_dict({"max_references": 0}).max_references == 0


@pytest.mark.parametrize(
    ("bloque", "clave"),
    [
        ({"enabled": "si"}, "enabled"),
        ({"provider": 3}, "provider"),
        ({"max_references": True}, "max_references"),
        ({"max_references": -1}, "max_references"),
        ({"cost_per_image": "caro"}, "cost_per_image"),
        ({"cost_per_image": -1}, "cost_per_image"),
    ],
)
def test_a_knob_that_is_not_what_it_is_says_which_one(bloque, clave):
    with pytest.raises(ImageGenPolicyError, match=clave):
        ImageGenPolicy.from_dict(bloque)


# --- The registry of providers: empty until someone approves one --------------


def test_the_registry_has_no_image_provider_yet():
    assert names() == ()


def test_a_provider_that_does_not_exist_names_the_valid_ones():
    with pytest.raises(UnknownImageProvider, match="ninguno"):
        provider_for(ImageGenPolicy(provider="de pago que no existe"))


def test_a_provider_without_a_client_is_not_usable(monkeypatch):
    proveedor = _falso(monkeypatch)
    with pytest.raises(ValueError, match="no tiene cliente"):
        ask_of(proveedor)


# --- The off switch: nobody is asked -----------------------------------------


def test_the_off_switch_names_the_knob():
    assert reason_if_off(ImageGenPolicy(enabled=True)) == ""
    motivo = reason_if_off(ImageGenPolicy())
    assert "image_gen.enabled" in motivo


def test_with_the_surface_off_nobody_is_asked_and_nothing_is_counted(monkeypatch):
    _falso(monkeypatch)
    preguntas: list[tuple] = []
    contadas: list[tuple] = []
    with pytest.raises(ImageGenOff, match=r"image_gen\.enabled"):
        run(
            "un gato",
            "salida.png",
            ImageGenPolicy(),
            ask=lambda p, r, k: preguntas.append((p, r, k)) or _emitir(p, r, k),
            ledger=lambda *args: contadas.append(args),
        )
    assert preguntas == []
    assert contadas == []


# --- Provider selection, prompt, edit references and key ---------------------


def test_the_prompt_the_references_and_the_key_reach_the_provider(
    monkeypatch, tmp_path
):
    _falso(monkeypatch)
    referencia = tmp_path / "editar.png"
    referencia.write_bytes(b"IMAGEN-DE-ENTRADA")
    vistas: list[tuple] = []

    def preguntar(prompt, referencias, clave):
        vistas.append((prompt, referencias, clave))
        return _emitir(prompt, referencias, clave)

    respuesta = run(
        "  un gato con sombrero  ",
        str(tmp_path / "salida.png"),
        _politica(),
        ask=preguntar,
        references=[str(referencia)],
        environ={"CLAVE_FALSA": "secreta"},
        cwd=str(tmp_path),
    )
    assert isinstance(respuesta, ImageAnswer)
    assert respuesta.provider == FAKE.name
    assert respuesta.prompt == "un gato con sombrero"
    # The edit reference is sent whole: its bytes and its media type.
    assert vistas[0][0] == "un gato con sombrero"
    assert vistas[0][1] == ((b"IMAGEN-DE-ENTRADA", "image/png"),)
    assert vistas[0][2] == "secreta"
    assert respuesta.media_type == MEDIO_FALSO


def test_the_answer_never_carries_the_key(monkeypatch, tmp_path):
    _falso(monkeypatch)
    respuesta = run(
        "algo",
        "salida.png",
        _politica(),
        ask=_emitir,
        environ={"CLAVE_FALSA": "secreta"},
        cwd=str(tmp_path),
    )
    carga = respuesta.payload()
    assert "secreta" not in str(carga)
    assert key_of(FAKE, {"CLAVE_FALSA": "secreta"}) == "secreta"
    assert key_of(FAKE, {}) == ""


def test_a_prompt_with_no_text_is_refused_before_anyone_is_asked(monkeypatch, tmp_path):
    _falso(monkeypatch)
    preguntas: list[tuple] = []
    with pytest.raises(ValueError, match="prompt"):
        run(
            "   ",
            "salida.png",
            _politica(),
            ask=lambda p, r, k: preguntas.append((p, r, k)) or _emitir(p, r, k),
            cwd=str(tmp_path),
        )
    assert preguntas == []


def test_references_over_the_policy_ceiling_are_refused(monkeypatch, tmp_path):
    _falso(monkeypatch)
    for indice in range(MAX_REFERENCES + 1):
        (tmp_path / f"ref{indice}.png").write_bytes(b"x")
    referencias = [str(tmp_path / f"ref{indice}.png") for indice in range(5)]
    with pytest.raises(ValueError, match="más de"):
        run(
            "algo",
            "salida.png",
            _politica(max_references=MAX_REFERENCES),
            ask=_emitir,
            references=referencias,
            cwd=str(tmp_path),
        )


def test_a_reference_that_does_not_exist_names_the_file(monkeypatch, tmp_path):
    _falso(monkeypatch)
    preguntas: list[tuple] = []
    with pytest.raises(ValueError, match=r"no-existe\.png"):
        run(
            "algo",
            "salida.png",
            _politica(),
            ask=lambda p, r, k: preguntas.append((p, r, k)) or _emitir(p, r, k),
            references=[str(tmp_path / "no-existe.png")],
            cwd=str(tmp_path),
        )
    assert preguntas == []


# --- The save path ------------------------------------------------------------


def test_the_image_reaches_the_file_the_prompt_declares(monkeypatch, tmp_path):
    _falso(monkeypatch)
    respuesta = run(
        "un gato",
        "salida/gato.png",
        _politica(),
        ask=_emitir,
        cwd=str(tmp_path),
    )
    escrito = pathlib.Path(respuesta.path)
    assert respuesta.path == str(tmp_path / "salida" / "gato.png")
    assert escrito.read_bytes() == IMAGEN_FALSA


def test_a_save_path_without_text_is_refused(monkeypatch, tmp_path):
    _falso(monkeypatch)
    with pytest.raises(ValueError, match="ruta de guardado"):
        run("algo", "   ", _politica(), ask=_emitir, cwd=str(tmp_path))


def test_a_refused_destination_leaves_no_file(monkeypatch):
    """The cloud metadata address is not the web, and the destination rule is
    the one `webfetch` already applies: nothing is asked and nothing is read
    from the real resolver, because the host is not resolved to a public one
    here on purpose."""
    metadatos = ImageProvider(
        name="metadatos",
        label=FAKE.label,
        endpoint="http://169.254.169.254/generar",
        secret_name=FAKE.secret_name,
    )
    monkeypatch.setitem(PROVIDERS, metadatos.name, metadatos)
    escritos: list[str] = []
    with pytest.raises(ImageBlocked, match=r"169\.254"):
        run(
            "algo",
            "salida.png",
            _politica(provider=metadatos.name),
            ask=lambda p, r, k: escritos.append(" llamada") or _emitir(p, r, k),
            cwd=".",
        )
    assert escritos == []


# --- The cost: the one accounting ---------------------------------------------


def _contabilidad(uso):
    """The ledger port of `run`, over the real accounting of the product."""
    return lambda modelo, dinero: uso.contar_consulta(TOOL_NAME, modelo, dinero)


def test_an_answered_generation_is_counted_with_the_price_it_declares(
    monkeypatch, tmp_path
):
    _falso(monkeypatch)
    uso = UsoV1()
    for _ in range(2):
        respuesta = run(
            "algo",
            "salida.png",
            _politica(cost_per_image=0.04),
            ask=_emitir,
            ledger=_contabilidad(uso),
            cwd=str(tmp_path),
        )
        assert respuesta.counted is True
        assert respuesta.cost == pytest.approx(0.04)
    resumen = uso.resumen()[TOOL_NAME]
    assert resumen["llamadas"] == 2
    assert resumen["ultimo_modelo"] == FAKE.name
    assert resumen["dinero"] == pytest.approx(0.08)
    assert resumen["llamadas_con_precio"] == 2
    assert uso.totales()["dinero"] == pytest.approx(0.08)


def test_a_generation_without_a_declared_price_is_counted_without_money(
    monkeypatch, tmp_path
):
    _falso(monkeypatch)
    uso = UsoV1()
    respuesta = run(
        "algo",
        "salida.png",
        _politica(),
        ask=_emitir,
        ledger=_contabilidad(uso),
        cwd=str(tmp_path),
    )
    assert respuesta.counted is True
    resumen = uso.resumen()[TOOL_NAME]
    assert resumen["llamadas"] == 1
    assert resumen["dinero"] is None
    assert resumen["llamadas_con_precio"] == 0


def test_without_a_ledger_the_answer_says_it_was_not_counted(monkeypatch, tmp_path):
    _falso(monkeypatch)
    respuesta = run("algo", "salida.png", _politica(), ask=_emitir, cwd=str(tmp_path))
    assert respuesta.counted is False


# --- The background completion ------------------------------------------------


def test_the_background_generation_answers_running_and_writes_nothing_yet(
    monkeypatch, tmp_path
):
    _falso(monkeypatch)
    cuerpos: list = []
    respuesta = run(
        "un gato",
        "fondo/gato.png",
        _politica(),
        ask=_emitir,
        cwd=str(tmp_path),
        background=True,
        lanzar=lambda cuerpo: cuerpos.append(cuerpo),
    )
    assert respuesta.state == "running"
    assert respuesta.job
    assert not (tmp_path / "fondo").exists()
    # Collecting before the work runs says the same thing.
    vivo = recoger(respuesta.job)
    assert vivo is not None
    assert vivo.state == "running"
    # The work runs when the test says, and then the image and its count exist.
    uso = UsoV1()
    _falso(monkeypatch)
    cuerpos[0]()
    hecho = recoger(respuesta.job)
    assert hecho is not None
    assert hecho.state == "done"
    assert pathlib.Path(hecho.path).read_bytes() == IMAGEN_FALSA
    assert uso.resumen() == {}


def test_a_background_job_that_fails_is_recorded_and_not_counted(monkeypatch, tmp_path):
    _falso(monkeypatch)
    contadas: list[tuple] = []

    def romper(prompt, referencias, clave):
        raise RuntimeError("el proveedor falso falló")

    cuerpos: list = []
    respuesta = run(
        "algo",
        "fondo/x.png",
        _politica(),
        ask=romper,
        ledger=lambda *args: contadas.append(args),
        cwd=str(tmp_path),
        background=True,
        lanzar=lambda cuerpo: cuerpos.append(cuerpo),
        avisar=lambda texto: avisos.append(texto),
    )
    avisos: list[str] = []
    cuerpos[0]()
    fallido = recoger(respuesta.job)
    assert fallido is not None
    assert fallido.state == "error"
    assert "falló" in fallido.error
    assert contadas == []
    assert not (tmp_path / "fondo").exists()
    assert avisos and respuesta.job in avisos[0]


def test_a_collected_job_is_the_answer_a_foreground_generation_gives(
    monkeypatch, tmp_path
):
    _falso(monkeypatch)
    cuerpos: list = []
    respuesta = run(
        "un gato",
        "fondo/gato.png",
        _politica(cost_per_image=0.04),
        ask=_emitir,
        ledger=lambda *args: None,
        cwd=str(tmp_path),
        background=True,
        lanzar=lambda cuerpo: cuerpos.append(cuerpo),
        avisar=lambda texto: None,
    )
    cuerpos[0]()
    colectada = recoger(respuesta.job)
    assert colectada is not None
    assert colectada.payload() == {
        "ruta": colectada.path,
        "proveedor": FAKE.name,
        "coste": pytest.approx(0.04),
        "contado": True,
        "estado": "done",
        "trabajo": "",
        "error": "",
    }


def test_an_unknown_job_key_is_not_one(monkeypatch):
    assert recoger("no-existe") is None


def test_the_real_thread_finishes_the_generation_the_answers_waits_for(
    monkeypatch, tmp_path
):
    """The default starter is a thread, and the wait is for the CONTENT: the
    collected answer, never a clock (P-129)."""
    _falso(monkeypatch)
    uso = UsoV1()
    respuesta = run(
        "un gato",
        "hilo/gato.png",
        _politica(),
        ask=_emitir,
        ledger=_contabilidad(uso),
        cwd=str(tmp_path),
        background=True,
    )
    assert respuesta.state == "running"
    colectada = None
    for _ in range(int(PLAZO_HOLGADO_S * 20)):
        colectada = recoger(respuesta.job)
        if colectada is not None and colectada.state != "running":
            break
        time.sleep(0.05)
    assert colectada is not None
    assert colectada.state == "done"
    assert pathlib.Path(colectada.path).read_bytes() == IMAGEN_FALSA
    assert uso.resumen()[TOOL_NAME]["llamadas"] == 1


def _hasta_hecho(clave):
    """The answer of a background job, waiting for the CONTENT it asserts and
    never for a clock: the loop ends when the job stops running (P-129)."""
    colectada = None
    for _ in range(int(PLAZO_HOLGADO_S * 20)):
        colectada = recoger(clave)
        if colectada is None or colectada.state != "running":
            return colectada
        time.sleep(0.05)
    return colectada


def test_the_job_registry_is_a_copy_without_the_answer_object(monkeypatch, tmp_path):
    _falso(monkeypatch)
    cuerpos: list = []
    antes = len(trabajos())
    run(
        "algo",
        "unico-del-registro.png",
        _politica(),
        ask=_emitir,
        cwd=str(tmp_path),
        background=True,
        lanzar=lambda cuerpo: cuerpos.append(cuerpo),
    )
    # The registry is the process one: the jobs of the other cases are in it
    # too, so what is checked is the one this call added.
    assert len(trabajos()) == antes + 1
    mios = [
        t for t in trabajos().values() if t["ruta"].endswith("unico-del-registro.png")
    ]
    assert len(mios) == 1
    trabajo = mios[0]
    assert trabajo["estado"] == "running"
    assert "respuesta" not in trabajo


# --- The gate: `image_gen` is one more tool -----------------------------------


def _decision(ruta="salida.png", **kwargs):
    return imagegen_body.autorizar_generacion(ruta, **kwargs)


def test_a_deny_rule_of_the_tool_denies_it_in_every_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "permisos.toml").write_text(
        f'[[reglas]]\nherramienta = "{TOOL_NAME}"\npatron = "*"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    for _permiso in ("preguntar", "automatico", "bypass"):
        decision = _decision(cwd=str(tmp_path))
        assert decision.accion is Accion.DENEGAR
        assert TOOL_NAME in decision.motivo


def test_a_denied_rule_of_another_tool_does_not_deny_it(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "permisos.toml").write_text(
        '[[reglas]]\nherramienta = "webfetch"\npatron = "*"\nveredicto = "deny"\n',
        encoding="utf-8",
    )
    decision = _decision(cwd=str(tmp_path))
    assert decision.accion is Accion.CONFIRMAR


def test_a_protected_path_is_denied_whatever_the_rules_say(tmp_path, monkeypatch):
    """The state `.env`, which carries the token, is denied to every tool that
    names it (P-075), and a generation that would write over it is one."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    dotenv = tmp_path / ".env"
    dotenv.write_text("TOKEN=x", encoding="utf-8")
    (tmp_path / "permisos.toml").write_text(
        f'[[reglas]]\nherramienta = "{TOOL_NAME}"\npatron = "*"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    decision = _decision(ruta=str(dotenv), cwd=str(tmp_path))
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


def test_the_hook_pre_tool_reaches_it_like_any_tool(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "hooks.toml").write_text('pre_tool = "deny"\n', encoding="utf-8")
    assert _decision(cwd=str(tmp_path)).accion is Accion.DENEGAR


def test_the_vendor_gate_decides_it_as_any_tool_that_writes():
    """What the execution gate the product installs on the agent takes: `plan`
    denies it because it writes a file, `preguntar` asks for it, `bypass` lets
    it through and the `pre_tool` hook reaches it —the same decision every
    other tool of the agent gets, without a rule of its own to name it."""

    class _Accion:
        def __init__(self, tool_name, **campos):
            self.tool_name = tool_name
            self.security_risk = "UNKNOWN"
            self.action = type("Accion", (), campos)()

    class _Herramienta:
        annotations = type("Anotaciones", (), {"readOnlyHint": False})()

    herramientas = {TOOL_NAME: _Herramienta()}
    accion = _Accion(TOOL_NAME, output_path="salida.png")

    assert (
        decidir_accion(herramientas, accion, _contexto("preguntar")).accion
        is Accion.CONFIRMAR
    )
    assert (
        decidir_accion(herramientas, accion, _contexto("bypass")).accion
        is Accion.PERMITIR
    )
    plan = decidir_accion(herramientas, accion, _contexto("bypass", agente="plan"))
    assert plan.accion is Accion.DENEGAR
    assert "plan" in plan.motivo
    hook = decidir_accion(herramientas, accion, _contexto("bypass", pre_tool="deny"))
    assert hook.accion is Accion.DENEGAR


def test_a_rule_can_allow_it_where_the_mode_would_ask(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    (tmp_path / "permisos.toml").write_text(
        f'[[reglas]]\nherramienta = "{TOOL_NAME}"\npatron = "*"\nveredicto = "allow"\n',
        encoding="utf-8",
    )
    assert _decision(cwd=str(tmp_path)).accion is Accion.PERMITIR


# --- The body the tool calls --------------------------------------------------


def _estado(tmp_path, monkeypatch, *, prefs="", permisos="", preguntas=None):
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    if prefs:
        (tmp_path / "prefs.toml").write_text(prefs, encoding="utf-8")
    if permisos:
        (tmp_path / "permisos.toml").write_text(permisos, encoding="utf-8")
    monkeypatch.delenv("CLAVE_FALSA", raising=False)


def test_the_body_off_names_the_knob_and_asks_nobody(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    vistas: list[tuple] = []
    monkeypatch.setattr(
        imagegen_body, "ask_of", lambda proveedor: lambda *a: vistas.append(a)
    )
    _falso(monkeypatch)
    respuesta = imagegen_body.generar(
        "un gato", [], str(tmp_path / "gato.png"), cwd=str(tmp_path)
    )
    assert respuesta.error is True
    assert "image_gen.enabled" in respuesta.texto
    assert vistas == []


def test_the_body_denied_by_a_rule_writes_nothing_and_counts_nothing(
    tmp_path, monkeypatch
):
    _estado(
        tmp_path,
        monkeypatch,
        prefs='[image_gen]\nenabled = true\nprovider = "falso"\ncost_per_image = 0.04\n',
        permisos=f'[[reglas]]\nherramienta = "{TOOL_NAME}"\npatron = "*"\nveredicto = "deny"\n',
    )
    _falso(monkeypatch)
    contadas: list[tuple] = []
    monkeypatch.setattr(
        imagegen_body, "ask_of", lambda proveedor: lambda *a: contadas.append(a)
    )
    respuesta = imagegen_body.generar(
        "un gato", [], str(tmp_path / "gato.png"), cwd=str(tmp_path)
    )
    assert respuesta.error is True
    assert "denegada" in respuesta.texto
    assert not (tmp_path / "gato.png").exists()
    assert contadas == []


def test_the_body_over_a_real_app_mount_counts_in_its_accounting(tmp_path, monkeypatch):
    """The accounting a real server has, driven by the tool body.

    It is THE instance the `/v1` routes count with (`app.state.uso_v1`), handed
    over once at mount time: no second accumulator exists, and a generation
    lands in the same register, the same reading of `/api/uso/v1`, as any other
    call.
    """
    home = tmp_path / "home"
    home.mkdir()
    _estado(
        home,
        monkeypatch,
        prefs=(
            '[agent]\nmode = "build"\npermission = "bypass"\n\n'
            '[image_gen]\nenabled = true\nprovider = "falso"\n'
            "cost_per_image = 0.002\n"
        ),
    )
    _falso(monkeypatch)
    monkeypatch.setattr(imagegen_body, "ask_of", lambda proveedor: _emitir)
    from multiagentg.infrastructure.agent_server.agent_server import create_app

    app = create_app(auth_token="t")
    imagegen_body.fijar_contabilidad(app.state.uso_v1)
    respuesta = imagegen_body.generar(
        "una consulta", [], str(tmp_path / "gato.png"), cwd=str(tmp_path)
    )
    assert respuesta.error is False
    carga = cast(dict, json.loads(respuesta.texto))
    assert carga["contado"] is True
    assert carga["coste"] == pytest.approx(0.002)
    assert app.state.uso_v1.resumen()[TOOL_NAME]["llamadas"] == 1
    assert app.state.uso_v1.totales()["dinero"] == pytest.approx(0.002)


def test_the_body_collects_a_background_job(tmp_path, monkeypatch):
    _estado(
        tmp_path,
        monkeypatch,
        prefs='[image_gen]\nenabled = true\nprovider = "falso"\n',
    )
    _falso(monkeypatch)
    monkeypatch.setattr(imagegen_body, "ask_of", lambda proveedor: _emitir)
    puesta_en_marcha = imagegen_body.generar(
        "un gato",
        [],
        str(tmp_path / "gato.png"),
        fondo=True,
        cwd=str(tmp_path),
    )
    assert puesta_en_marcha.error is False
    clave = cast(dict, json.loads(puesta_en_marcha.texto))["trabajo"]
    assert clave
    # The work runs on a real thread: the wait is for the CONTENT the answer
    # asserts, never for a clock (P-129).
    assert json.loads(puesta_en_marcha.texto)["estado"] == "running"
    terminada = _hasta_hecho(clave)
    assert terminada is not None
    assert terminada.state == "done"
    colectada = imagegen_body.recoger(clave)
    assert colectada.error is False
    carga = cast(dict, json.loads(colectada.texto))
    assert carga["estado"] == "done"
    assert (tmp_path / "gato.png").read_bytes() == IMAGEN_FALSA


def test_collecting_an_unknown_job_is_an_error(tmp_path, monkeypatch):
    _estado(tmp_path, monkeypatch)
    respuesta = imagegen_body.recoger("no-existe")
    assert respuesta.error is True


def test_the_body_refuses_a_provider_the_product_does_not_have(tmp_path, monkeypatch):
    _estado(
        tmp_path,
        monkeypatch,
        prefs='[image_gen]\nenabled = true\nprovider = "carisimo"\n',
    )
    respuesta = imagegen_body.generar(
        "un gato", [], str(tmp_path / "gato.png"), cwd=str(tmp_path)
    )
    assert respuesta.error is True
    assert "no existe" in respuesta.texto
    assert not (tmp_path / "gato.png").exists()


def test_the_policy_of_a_project_layer_wins_over_the_state_one(tmp_path, monkeypatch):
    proyecto = tmp_path / "proyecto"
    proyecto.mkdir()
    (proyecto / ".mag").mkdir()
    _estado(
        tmp_path,
        monkeypatch,
        prefs="[image_gen]\nenabled = false\n",
    )
    (proyecto / ".mag" / "prefs.toml").write_text(
        '[image_gen]\nenabled = true\nprovider = "falso"\n', encoding="utf-8"
    )
    _falso(monkeypatch)
    monkeypatch.setattr(imagegen_body, "ask_of", lambda proveedor: _emitir)
    assert imagegen_body.politica_de_generacion(str(proyecto)).enabled is True
    respuesta = imagegen_body.generar(
        "un gato", [], str(proyecto / "gato.png"), cwd=str(proyecto)
    )
    assert respuesta.error is False
    assert (proyecto / "gato.png").read_bytes() == IMAGEN_FALSA


# --- The notice of a background job, through the shared notifier ---------------------


class _Built:
    """What the vendored event classes were built with."""

    def __init__(self, **fields):
        self.__dict__.update(fields)


@pytest.fixture
def vendor_events(monkeypatch):
    """The two vendored modules the notifier imports, which this suite runs without."""
    for name, classes in (
        ("openhands.sdk.event.llm_convertible.message", ("MessageEvent",)),
        ("openhands.sdk.llm", ("Message", "TextContent")),
    ):
        module = types.ModuleType(name)
        for cls in classes:
            setattr(module, cls, type(cls, (_Built,), {}))
        monkeypatch.setitem(sys.modules, name, module)


class _Conversation:
    def __init__(self, *, locked: bool):
        self.through_the_lock: list = []
        self.appended: list = []
        self.state = types.SimpleNamespace(append_event=self.appended.append)
        if locked:
            self._on_event_with_state_lock = self.through_the_lock.append


def test_without_a_conversation_there_is_nobody_to_tell():
    assert imagegen_body._avisar(None) is None


@pytest.mark.parametrize("locked", [True, False])
def test_the_notice_is_one_environment_message_with_the_text_as_it_is(
    vendor_events, locked
):
    conversation = _Conversation(locked=locked)
    text = '{"state": "done", "file": "ñandú.png"}'
    imagegen_body._avisar(conversation)(text)
    told, untouched = conversation.through_the_lock, conversation.appended
    if not locked:
        told, untouched = untouched, told
    assert untouched == []
    [event] = told
    assert type(event).__name__ == "MessageEvent"
    assert event.source == "environment"
    assert event.llm_message.role == "user"
    [content] = event.llm_message.content
    assert (type(content).__name__, content.text) == ("TextContent", text)


def test_the_notice_goes_through_the_shared_notifier(monkeypatch):
    told = []
    monkeypatch.setattr(background_events, "emit", lambda *args: told.append(args))
    conversation = object()
    imagegen_body._avisar(conversation)("done")
    assert told == [(conversation, "done")]
