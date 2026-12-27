import pytest

from multiagentg.domain.brain import BrainProfile
from multiagentg.infrastructure.brain_profiles.profiles import (
    BrainProfilesError,
    conectar_perfil,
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


_PERFIL_B40 = (
    'default_profile = "g"\n[[profiles]]\nname = "g"\n'
    'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
    'model = "gpt-5"\nband = "B"\napi_key_env = ""\n'
    'transport = "websocket"\nvariants = { high = "-high", mini = "-mini" }\n'
    "cache = { ttl_s = 900 }\n"
)


def test_perfil_de_un_modelo_declara_variante_transporte_y_cache(tmp_path):
    (tmp_path / "brains.toml").write_text(_PERFIL_B40, encoding="utf-8")
    perfil = load_brain_profiles(tmp_path).profiles["g"]
    assert perfil.transport == "websocket"
    assert perfil.cache_ttl_s == 900.0
    assert [v.name for v in perfil.variants] == ["high", "mini"]
    assert perfil.variants[0].suffix == "-high"


def test_modelo_declara_las_tres_cosas_y_los_lectores_las_ven(tmp_path):
    from multiagentg.domain.brain import cache_ttl_of, transport_of, variants_of

    (tmp_path / "brains.toml").write_text(
        'default_profile = "g"\n[[profiles]]\nname = "g"\n'
        'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
        'model = "m-1"\nband = "B"\napi_key_env = ""\n'
        '[[profiles.models]]\nid = "m-1"\nenabled = true\n'
        'status = "active"\norigen = "manual"\n'
        'transport = "websocket"\nvariants = { high = "-high" }\n'
        "cache = { ttl_s = 60 }\n",
        encoding="utf-8",
    )
    perfil = load_brain_profiles(tmp_path).profiles["g"]
    assert transport_of(perfil, "m-1") == "websocket"
    assert cache_ttl_of(perfil, "m-1") == 60.0
    assert [v.name for v in variants_of(perfil, "m-1")] == ["high"]


def test_sin_declarar_nada_los_valores_son_los_de_siempre(tmp_path):
    from multiagentg.domain.brain import TRANSPORTE_HTTP, cache_ttl_of, transport_of

    (tmp_path / "brains.toml").write_text(_PERFIL_BASE, encoding="utf-8")
    perfil = load_brain_profiles(tmp_path).profiles["l"]
    assert perfil.variants == ()
    assert perfil.transport == TRANSPORTE_HTTP
    assert perfil.cache_ttl_s is None
    assert transport_of(perfil, "qwen3:8b") == TRANSPORTE_HTTP
    assert cache_ttl_of(perfil, "qwen3:8b") is None


def test_las_tres_declaraciones_no_cambian_la_escalera(tmp_path):
    """B-40: declararlas no reordena la escalera ni cambia el perfil elegido.

    Este test carga brains.toml tal cual lo usa el producto y deja los ids y
    las bandas como están."""
    (tmp_path / "brains.toml").write_text(
        'default_profile = "a"\n[[profiles]]\nname = "a"\n'
        'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
        'model = "gpt-5"\nband = "A"\napi_key_env = ""\n'
        'transport = "websocket"\nvariants = { high = "-high" }\n'
        "cache = { ttl_s = 900 }\n"
        '[[profiles]]\nname = "b"\n'
        'kind = "openai_compatible"\nbase_url = "https://y.example/v1"\n'
        'model = "gpt-5-mini"\nband = "B"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    store = load_brain_profiles(tmp_path)
    assert store.default_profile == "a"
    assert store.profiles["a"].band == "A"
    assert store.profiles["b"].band == "B"
    assert store.profiles["b"].variants == ()


@pytest.mark.parametrize(
    "linea",
    [
        'transport = "grpc"\n',
        "transport = 5\n",
        "variants = []\n",
        'variants = { high = "" }\n',
        'variants = { "" = "-x" }\n',
        'variants = { high = "#high" }\n',
        "cache = { ttl_s = 0 }\n",
        "cache = { ttl_s = -1 }\n",
        'cache = { ttl_s = "mucho" }\n',
        "cache = 900\n",
    ],
)
def test_declaraciones_invalidas_de_b40_son_error(tmp_path, linea):
    (tmp_path / "brains.toml").write_text(_PERFIL_BASE + linea, encoding="utf-8")
    with pytest.raises(BrainProfilesError, match=r"transport|variante|nombre|cache"):
        load_brain_profiles(tmp_path)


def test_modelo_con_la_marca_en_el_id_es_error(tmp_path):
    """La variante se pide al usar el modelo; declararla dentro del id haría
    ambiguo el partido (B-40)."""
    (tmp_path / "brains.toml").write_text(
        'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b#high"\n'
        'band = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    with pytest.raises(BrainProfilesError, match="#"):
        load_brain_profiles(tmp_path)


def test_modelo_con_id_marcado_es_error(tmp_path):
    (tmp_path / "brains.toml").write_text(
        'default_profile = "g"\n[[profiles]]\nname = "g"\n'
        'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
        'model = "m-1"\nband = "B"\napi_key_env = ""\n'
        '[[profiles.models]]\nid = "m-1#high"\nenabled = true\n'
        'status = "active"\norigen = "manual"\n',
        encoding="utf-8",
    )
    with pytest.raises(BrainProfilesError, match="#"):
        load_brain_profiles(tmp_path)


def test_conectar_perfil_guarda_las_declaraciones_del_modelo(tmp_path):
    from multiagentg.domain.brain import BrainModel, ModelVariant

    # Sin fichero: `conectar_perfil` lo crea con su default_profile.
    conectar_perfil(
        tmp_path,
        name="g",
        kind="openai_compatible",
        base_url="https://x.example/v1",
        band="B",
        api_key_env="",
        modelos=[
            BrainModel(
                id="gpt-5",
                enabled=True,
                status="active",
                origen="manual",
                variants=(ModelVariant(name="high", suffix="-high"),),
                transport="websocket",
                cache_ttl_s=900.0,
            )
        ],
        modelo_por_defecto="gpt-5",
    )
    perfil = load_brain_profiles(tmp_path).profiles["g"]
    modelo = perfil.models[0]
    assert modelo.transport == "websocket"
    assert modelo.cache_ttl_s == 900.0
    assert [(v.name, v.suffix) for v in modelo.variants] == [("high", "-high")]


# --- cache.ttl: la ventana que el ttl declarado respeta (B-40) ---------------


def test_el_ttl_de_cada_modelo_manda_en_su_ventana(tmp_path):
    """La vida de caché es del modelo: 60 s para uno y 900 s para el otro."""
    from multiagentg.domain.brain import cache_a_punto_de_caducar, cache_ttl_of

    (tmp_path / "brains.toml").write_text(
        'default_profile = "g"\n[[profiles]]\nname = "g"\n'
        'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
        'model = "m-1"\nband = "B"\napi_key_env = ""\n'
        '[[profiles.models]]\nid = "m-1"\nenabled = true\n'
        'status = "active"\norigen = "manual"\ncache = { ttl_s = 60 }\n'
        '[[profiles.models]]\nid = "m-2"\nenabled = true\n'
        'status = "active"\norigen = "manual"\ncache = { ttl_s = 900 }\n',
        encoding="utf-8",
    )
    perfil = load_brain_profiles(tmp_path).profiles["g"]
    # Los dos modelos recibieron su última llamada en el instante 0.
    for modelo, ttl in (("m-1", 60.0), ("m-2", 900.0)):
        assert cache_ttl_of(perfil, modelo) == ttl
        assert not cache_a_punto_de_caducar(ttl, ultimo_contacto_s=0.0, ahora_s=ttl - 1)
        assert cache_a_punto_de_caducar(ttl, ultimo_contacto_s=0.0, ahora_s=ttl)


def test_la_anticipacion_adelanta_la_ventana_y_no_la_retrasa():
    """La misma cuenta que el calentamiento (B-16): sale ANTES de la caducidad.

    Un keep-alive que sale tarde no sirve: el proveedor ya tiró la caché y la
    primera llamada real paga el arranque en frío igual.
    """
    from multiagentg.domain.brain import cache_a_punto_de_caducar

    ttl = 900.0
    assert not cache_a_punto_de_caducar(
        ttl, ultimo_contacto_s=0.0, ahora_s=869.0, anticipacion_s=30.0
    )
    assert cache_a_punto_de_caducar(
        ttl, ultimo_contacto_s=0.0, ahora_s=870.0, anticipacion_s=30.0
    )
    assert cache_a_punto_de_caducar(
        ttl, ultimo_contacto_s=0.0, ahora_s=901.0, anticipacion_s=30.0
    )


def test_reasoning_effort_de_un_modelo_se_lee_sin_normalizar(tmp_path):
    (tmp_path / "brains.toml").write_text(
        _PERFIL_BASE + 'reasoning_effort = "  future-effort  "\n',
        encoding="utf-8",
    )
    perfil = load_brain_profiles(tmp_path).profiles["l"]
    assert perfil.reasoning_effort == "  future-effort  "


@pytest.mark.parametrize(
    "linea",
    [
        'reasoning_effort = ""\n',
        'reasoning_effort = "   "\n',
        "reasoning_effort = 5\n",
        "reasoning_effort = true\n",
    ],
)
def test_reasoning_effort_invalido_del_perfil_es_error(tmp_path, linea):
    (tmp_path / "brains.toml").write_text(_PERFIL_BASE + linea, encoding="utf-8")
    with pytest.raises(BrainProfilesError, match="reasoning_effort"):
        load_brain_profiles(tmp_path)


def test_reasoning_effort_de_un_modelo_del_bloque_se_lee(tmp_path):
    (tmp_path / "brains.toml").write_text(
        _PERFIL_BASE
        + '[[profiles.models]]\nid = "qwen3:8b"\nenabled = true\n'
        + 'status = "active"\norigen = "manual"\n'
        + 'reasoning_effort = "model-choice"\n',
        encoding="utf-8",
    )
    perfil = load_brain_profiles(tmp_path).profiles["l"]
    assert perfil.models[0].reasoning_effort == "model-choice"


@pytest.mark.parametrize(
    "linea",
    [
        'reasoning_effort = ""\n',
        'reasoning_effort = "   "\n',
        "reasoning_effort = 5\n",
        "reasoning_effort = true\n",
    ],
)
def test_reasoning_effort_invalido_del_modelo_es_error(tmp_path, linea):
    (tmp_path / "brains.toml").write_text(
        _PERFIL_BASE
        + '[[profiles.models]]\nid = "qwen3:8b"\nenabled = true\n'
        + 'status = "active"\norigen = "manual"\n'
        + linea,
        encoding="utf-8",
    )
    with pytest.raises(BrainProfilesError, match="reasoning_effort"):
        load_brain_profiles(tmp_path)


def test_conectar_perfil_hace_round_trip_del_reasoning_de_cada_modelo(tmp_path):
    from multiagentg.domain.brain import BrainModel

    conectar_perfil(
        tmp_path,
        name="g",
        kind="openai_compatible",
        base_url="https://x.example/v1",
        band="B",
        api_key_env="",
        modelos=[
            BrainModel(
                "m-1",
                True,
                "active",
                "manual",
                reasoning_effort="model-one",
            ),
            BrainModel("m-2", True, "active", "manual"),
        ],
        modelo_por_defecto="m-1",
    )
    perfil = load_brain_profiles(tmp_path).profiles["g"]
    assert [modelo.reasoning_effort for modelo in perfil.models] == [
        "model-one",
        None,
    ]
