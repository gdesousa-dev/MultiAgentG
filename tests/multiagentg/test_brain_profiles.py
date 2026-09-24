import pytest

from multiagentg.domain.brain import BrainProfile
from multiagentg.infrastructure.brain_profiles.profiles import (
    BrainProfilesError,
    load_brain_profiles,
    resolve_api_key,
)


def test_load_profiles_from_toml(tmp_path):
    (tmp_path / "brains.toml").write_text(
        'default_profile = "local"\n'
        '[[profiles]]\nname = "local"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    store = load_brain_profiles(tmp_path)
    assert store.default_profile == "local"
    assert isinstance(store.profiles["local"], BrainProfile)
    assert store.profiles["local"].model == "qwen3:8b"
    assert store.profiles["local"].band == "A"


def test_missing_default_profile_is_an_error(tmp_path):
    (tmp_path / "brains.toml").write_text(
        'default_profile = "local"\n', encoding="utf-8"
    )
    with pytest.raises(BrainProfilesError):
        load_brain_profiles(tmp_path)


def test_arena_kind_rejected_until_arena_api(tmp_path):
    (tmp_path / "brains.toml").write_text(
        'default_profile = "a"\n[[profiles]]\nname = "a"\nkind = "arena"\n'
        'base_url = ""\nmodel = ""\nband = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    with pytest.raises(BrainProfilesError, match="arena reservado"):
        load_brain_profiles(tmp_path)


def test_invalid_profile_name_is_an_error(tmp_path):
    (tmp_path / "brains.toml").write_text(
        'default_profile = "NO VÁLIDO"\n[[profiles]]\nname = "NO VÁLIDO"\n'
        'kind = "local"\nbase_url = "http://127.0.0.1:11434/v1"\n'
        'model = "qwen3:8b"\nband = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    with pytest.raises(BrainProfilesError, match="name no válido"):
        load_brain_profiles(tmp_path)


def test_api_key_resolves_only_from_environment(tmp_path, monkeypatch):
    (tmp_path / "brains.toml").write_text(
        'default_profile = "r"\n[[profiles]]\nname = "r"\n'
        'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
        'model = "m"\nband = "B"\napi_key_env = "MAG_BRAIN_R_API_KEY"\n',
        encoding="utf-8",
    )
    store = load_brain_profiles(tmp_path)
    assert resolve_api_key(store.profiles["r"]) is None
    monkeypatch.setenv("MAG_BRAIN_R_API_KEY", "secreto")
    assert resolve_api_key(store.profiles["r"]) == "secreto"


def test_bom_prefixed_toml_loads(tmp_path):
    # Editores Windows guardan BOM: el loader no debe quejarse.
    (tmp_path / "brains.toml").write_bytes(
        b'\xef\xbb\xbfdefault_profile = "local"\n'
        b'[[profiles]]\nname = "local"\nkind = "local"\n'
        b'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        b'band = "A"\napi_key_env = ""\n'
    )
    store = load_brain_profiles(tmp_path)
    assert store.default_profile == "local"
