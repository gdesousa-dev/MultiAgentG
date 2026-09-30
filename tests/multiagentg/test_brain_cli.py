"""CLI mag brain: listar, conectar, toggles y modelo por defecto."""

import pytest

from multiagentg.presentation import cli


def test_help_menciona_brain(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["brain", "--help"])
    assert exc.value.code == 0
    assert "brain" in capsys.readouterr().out


def test_list_muestra_perfiles_y_modelos(capsys, tmp_path, monkeypatch):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    (tmp_path / "brains.toml").write_text(
        'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    assert cli.main(["brain", "list"]) == 0
    out = capsys.readouterr().out
    assert "l" in out and "qwen3:8b" in out


def test_toggle_apaga_y_enciende(capsys, tmp_path, monkeypatch):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    (tmp_path / "brains.toml").write_text(
        'default_profile = "g"\n[[profiles]]\nname = "g"\n'
        'kind = "openai_compatible"\nbase_url = "https://x.example/v1"\n'
        'model = "m-1"\nband = "B"\napi_key_env = ""\n'
        '[[profiles.models]]\nid = "m-1"\nenabled = true\n'
        'status = "active"\norigen = "manual"\n',
        encoding="utf-8",
    )
    assert cli.main(["brain", "toggle", "g", "m-1", "--off"]) == 0
    assert "off" in capsys.readouterr().out
    assert cli.main(["brain", "toggle", "g", "m-1", "--on"]) == 0
    assert "on" in capsys.readouterr().out


def test_use_fija_por_defecto(capsys, tmp_path, monkeypatch):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    (tmp_path / "brains.toml").write_text(
        'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    assert cli.main(["brain", "use", "l", "qwen3:8b"]) == 0
    assert "qwen3:8b" in capsys.readouterr().out


def test_connect_rellena_modelos_del_catalogo(capsys, tmp_path, monkeypatch):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    (tmp_path / "brains.toml").write_text(
        'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )
    rc = cli.main(
        [
            "brain",
            "connect",
            "openai",
            "--base-url",
            "http://127.0.0.1:1/v1",
            "--key",
            "k-falsa",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "openai" in out and "modelos" in out


def test_connect_sin_toml_previo_hace_bootstrap(capsys, tmp_path, monkeypatch):
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.brain_profiles.profiles import load_brain_profiles

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    rc = cli.main(
        [
            "brain",
            "connect",
            "openai",
            "--base-url",
            "http://127.0.0.1:1/v1",
            "--key",
            "k-falsa",
        ]
    )
    assert rc == 0
    tienda = load_brain_profiles(tmp_path)
    assert tienda.default_profile == "openai"
    assert tienda.profiles["openai"].models != ()


def test_providers_muestra_catalogo_y_filtro(capsys, tmp_path, monkeypatch):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    assert cli.main(["brain", "providers"]) == 0
    out = capsys.readouterr().out
    assert "openai" in out and "gemini" in out and "connect" in out
    assert cli.main(["brain", "providers", "--buscar", "gem"]) == 0
    out2 = capsys.readouterr().out
    assert "gemini" in out2 and "openai" not in out2
