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


def test_perfil_con_modelos_y_toggles(tmp_path):
    from multiagentg.domain.brain import modelos_activos

    (tmp_path / "brains.toml").write_text(
        'default_profile = "g"\n[[profiles]]\nname = "g"\n'
        'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
        'model = "m-1"\nband = "B"\napi_key_env = ""\n'
        '[[profiles.models]]\nid = "m-1"\nenabled = true\n'
        'status = "active"\norigen = "vivo"\n'
        '[[profiles.models]]\nid = "m-2"\nenabled = false\n'
        'status = "active"\norigen = "catalogo"\n',
        encoding="utf-8",
    )
    perfil = load_brain_profiles(tmp_path).profiles["g"]
    assert [m.id for m in perfil.models] == ["m-1", "m-2"]
    assert modelos_activos(perfil) == ["m-1"]


def test_perfil_sin_modelos_usa_el_modelo_unico(tmp_path):
    from multiagentg.domain.brain import modelos_activos

    (tmp_path / "brains.toml").write_text(
        'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    perfil = load_brain_profiles(tmp_path).profiles["l"]
    assert perfil.models == ()
    assert modelos_activos(perfil) == ["qwen3:8b"]


def test_modelo_con_status_malo_es_error(tmp_path):
    (tmp_path / "brains.toml").write_text(
        'default_profile = "g"\n[[profiles]]\nname = "g"\n'
        'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
        'model = "m-1"\nband = "B"\napi_key_env = ""\n'
        '[[profiles.models]]\nid = "m-1"\nenabled = true\n'
        'status = "raro"\norigen = "vivo"\n',
        encoding="utf-8",
    )
    with pytest.raises(BrainProfilesError):
        load_brain_profiles(tmp_path)


_PERFIL_BASE = (
    'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
    'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
    'band = "A"\napi_key_env = ""\n'
)


def test_limites_por_defecto_estan_acotados(tmp_path):
    from multiagentg.domain.brain import MAX_TOKENS_DEFECTO, TIMEOUT_S_DEFECTO

    (tmp_path / "brains.toml").write_text(_PERFIL_BASE, encoding="utf-8")
    perfil = load_brain_profiles(tmp_path).profiles["l"]
    assert perfil.timeout_s == TIMEOUT_S_DEFECTO
    assert perfil.max_tokens == MAX_TOKENS_DEFECTO
    # Nada de esperar los 6000 s de litellm ni de dejar la salida sin tope.
    assert 0 < TIMEOUT_S_DEFECTO <= 600
    assert 0 < MAX_TOKENS_DEFECTO <= 16_384


def test_limites_se_leen_del_perfil(tmp_path):
    (tmp_path / "brains.toml").write_text(
        _PERFIL_BASE + "timeout_s = 45.5\nmax_tokens = 2048\n", encoding="utf-8"
    )
    perfil = load_brain_profiles(tmp_path).profiles["l"]
    assert perfil.timeout_s == 45.5
    assert perfil.max_tokens == 2048


@pytest.mark.parametrize(
    "linea",
    [
        "timeout_s = 0\n",
        "timeout_s = -5\n",
        'timeout_s = "rapido"\n',
        "timeout_s = true\n",
        "max_tokens = 0\n",
        "max_tokens = -1\n",
        "max_tokens = 1.5\n",
        'max_tokens = "muchos"\n',
        "max_tokens = false\n",
    ],
)
def test_limites_invalidos_son_error(tmp_path, linea):
    (tmp_path / "brains.toml").write_text(_PERFIL_BASE + linea, encoding="utf-8")
    with pytest.raises(BrainProfilesError, match=r"timeout_s|max_tokens"):
        load_brain_profiles(tmp_path)


def test_perfil_sin_ventana_declarada_no_la_inventa(tmp_path):
    (tmp_path / "brains.toml").write_text(_PERFIL_BASE, encoding="utf-8")
    perfil = load_brain_profiles(tmp_path).profiles["l"]
    assert perfil.contexto_tokens is None


def test_la_ventana_declarada_se_lee(tmp_path):
    (tmp_path / "brains.toml").write_text(
        _PERFIL_BASE + "contexto_tokens = 131072\n", encoding="utf-8"
    )
    perfil = load_brain_profiles(tmp_path).profiles["l"]
    assert perfil.contexto_tokens == 131072


@pytest.mark.parametrize(
    "linea",
    [
        "contexto_tokens = 4095\n",
        "contexto_tokens = 0\n",
        "contexto_tokens = -1\n",
        "contexto_tokens = 1.5\n",
        'contexto_tokens = "grande"\n',
        "contexto_tokens = true\n",
    ],
)
def test_ventana_invalida_es_error(tmp_path, linea):
    """La ventana que el servidor vendido rechazaría al construir su LLM es un
    error del perfil, no un perfil que arranca sin LLM de agente (P-119)."""
    (tmp_path / "brains.toml").write_text(_PERFIL_BASE + linea, encoding="utf-8")
    with pytest.raises(BrainProfilesError, match="contexto_tokens"):
        load_brain_profiles(tmp_path)
