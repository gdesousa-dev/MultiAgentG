"""The opt-in and the resident-secret refusal of aggregate diagnostics."""

from collections.abc import Mapping
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from multiagentg.domain.diagnostics import DiagnosticsPolicy
from multiagentg.infrastructure import managed_config
from multiagentg.infrastructure.agent_server import mag_api
from multiagentg.infrastructure.diagnostics import policy

SENTINEL = "sk-" + "s" * 24
ON = "[diagnostics]\nenabled = true\n"
OFF = "[diagnostics]\nenabled = false\n"


@pytest.fixture
def layers(tmp_path, monkeypatch):
    folders = {name: tmp_path / name for name in ("state", "project", "system")}
    for folder in folders.values():
        folder.mkdir()
    monkeypatch.setenv("MULTIAGENTG_HOME", str(folders["state"]))
    monkeypatch.setattr(
        managed_config, "current_system_directory", lambda: folders["system"]
    )

    def write(layer: str, text: str) -> None:
        folder = folders[layer]
        if layer == "project":
            folder = folder / mag_api.CARPETA_MAG
            folder.mkdir(exist_ok=True)
        (folder / "prefs.toml").write_text(text, encoding="utf-8")

    return SimpleNamespace(write=write, cwd=str(folders["project"]))


def enabled(layers) -> bool:
    return policy.enabled_in_force(layers.cwd, sections=mag_api.seccion_en_capas)


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ({}, False),
        ({"state": ON}, True),
        ({"system": ON}, True),
        ({"state": OFF, "system": ON}, True),
        ({"state": ON, "system": OFF}, False),
        ({"project": ON, "system": OFF}, False),
        ({"project": ON}, False),
        ({"state": ON, "project": OFF}, False),
        ({"system": ON, "project": OFF}, False),
    ],
)
def test_the_opt_in_follows_the_layers(layers, declared, expected):
    for layer, text in declared.items():
        layers.write(layer, text)

    assert enabled(layers) is expected


@pytest.mark.parametrize("layer", ["state", "project", "system"])
@pytest.mark.parametrize(
    "text",
    ['[diagnostics]\nenabled = "true"\n', "[diagnostics]\nraw = true\n"],
)
def test_an_unknown_key_or_type_refuses(layers, layer, text):
    layers.write("state", ON)
    layers.write(layer, text)

    with pytest.raises(policy.DiagnosticPolicyError):
        enabled(layers)


def test_an_unreadable_system_file_refuses(layers):
    layers.write("system", "[diagnostics\n")

    with pytest.raises(policy.DiagnosticPolicyError):
        enabled(layers)


def test_the_model_takes_one_boolean():
    assert DiagnosticsPolicy().payload() == {"enabled": False}
    assert DiagnosticsPolicy.from_dict({"enabled": True}).enabled is True


class _Sealed(Mapping):
    """An environment whose exempt values may not be read."""

    def __init__(self, values, sealed):
        self.values_, self.sealed = values, sealed

    def __getitem__(self, name):
        assert name not in self.sealed, f"{name} was read"
        return self.values_[name]

    def __iter__(self):
        return iter(self.values_)

    def __len__(self):
        return len(self.values_)


def registry(sources=(), exported=()):
    class Source:
        def get_value(self):
            raise AssertionError("a getter was called")

    return SimpleNamespace(
        secret_sources={name: Source() for name in sources},
        _exported_values=dict.fromkeys(exported, SENTINEL),
    )


def clean(**changes) -> policy.ResidencySnapshot:
    fields: dict[str, Any] = {
        "environment": {"PATH": "/usr/bin", "MAX_TOKENS": "4096"},
        "registries": (registry(),),
        "stored_secrets": (),
        "overlays": ({},),
        "bindings": (),
        "vault": policy.VAULT_LOCKED,
    }
    return replace(policy.ResidencySnapshot(**fields), **changes)


def test_a_server_with_nothing_resident_is_admitted():
    policy.admit(clean())


def test_the_server_key_is_never_read():
    environment = _Sealed(
        {policy.SERVER_KEY: SENTINEL, "PATH": "x"}, {policy.SERVER_KEY}
    )

    policy.admit(clean(environment=environment))


@pytest.mark.parametrize(
    ("changes", "store", "name"),
    [
        ({"environment": {"OPENAI_API_KEY": "x"}}, "environment", "OPENAI_API_KEY"),
        ({"environment": {"MAG_AUTH_TOKEN": "x"}}, "environment", "MAG_AUTH_TOKEN"),
        ({"environment": {"HARMLESS": SENTINEL}}, "environment", "HARMLESS"),
        ({"environment": {"PGPASSWORD": "x"}}, "environment", "PGPASSWORD"),
        ({"environment": {"GITHUBTOKEN": "x"}}, "environment", "GITHUBTOKEN"),
        ({"environment": {"MYSQL_PWD": "x"}}, "environment", "MYSQL_PWD"),
        ({"overlays": ({"X-Auth-Key": "x"},)}, policy.OVERLAY, "X-Auth-Key"),
        (
            {"overlays": ({"Ocp-Apim-Subscription-Key": "x"},)},
            policy.OVERLAY,
            "Ocp-Apim-Subscription-Key",
        ),
        (
            {"overlays": ({"AWS_ACCESS_KEY_ID": "x"},)},
            policy.OVERLAY,
            "AWS_ACCESS_KEY_ID",
        ),
        ({"registries": (registry(sources=["MINE"]),)}, policy.REGISTRY, "MINE"),
        ({"registries": (registry(exported=["MINE"]),)}, policy.REGISTRY, "MINE"),
        ({"stored_secrets": ("KEPT",)}, policy.REGISTRY, "KEPT"),
        ({"overlays": ({"Authorization": "x"},)}, policy.OVERLAY, "Authorization"),
        ({"overlays": ({"trace": SENTINEL},)}, policy.OVERLAY, "trace"),
        ({"overlays": ({"a": {"api_key": "x"}},)}, policy.OVERLAY, "api_key"),
        ({"overlays": ({"a": [SENTINEL]},)}, policy.OVERLAY, "a"),
        ({"bindings": (policy.Binding("mcp.x.auth"),)}, policy.BINDING, "mcp.x.auth"),
    ],
)
def test_a_resident_secret_refuses_by_name(changes, store, name):
    with pytest.raises(policy.ResidencyRefused) as refused:
        policy.admit(clean(**changes))

    assert refused.value.refusals == (policy.Refusal(store, policy.PRESENT, (name,)),)
    assert SENTINEL not in str(refused.value)


@pytest.mark.parametrize(
    "field",
    ["environment", "registries", "stored_secrets", "overlays", "bindings", "vault"],
)
def test_a_store_nobody_told_is_unknown(field):
    found = policy.refusals(clean(**{field: None}))

    assert [r.reason for r in found] == [policy.UNKNOWN]


@pytest.mark.parametrize(
    "changes",
    [
        {"overlays": ({"a": object()},)},
        {"registries": (SimpleNamespace(),)},
        {"vault": "perhaps"},
    ],
)
def test_what_cannot_be_looked_into_is_unknown(changes):
    found = policy.refusals(clean(**changes))

    assert [r.reason for r in found] == [policy.UNKNOWN]


def test_an_unlocked_vault_refuses():
    found = policy.refusals(clean(vault=policy.VAULT_UNLOCKED))

    assert found == (policy.Refusal(policy.VAULT, policy.UNLOCKED),)


def test_the_export_excuses_provider_keys_and_nothing_else():
    resident = clean(
        environment={"OPENAI_API_KEY": "x", "GITHUB_TOKEN": "y"},
        bindings=(policy.Binding("llm.api_key", provider=True),),
    )

    found = policy.refusals(resident, provider_names={"OPENAI_API_KEY"})

    assert found == (
        policy.Refusal(policy.ENVIRONMENT, policy.PRESENT, ("GITHUB_TOKEN",)),
    )


def test_names_that_only_look_alike_are_admitted():
    policy.admit(
        clean(
            environment={"PWD": "/x", "OLDPWD": "/y", "TOKENIZERS_PARALLELISM": "0"},
            overlays=({"prompt_cache_key": "a", "max_tokens": 1},),
        )
    )
