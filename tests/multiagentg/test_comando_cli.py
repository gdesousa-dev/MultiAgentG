"""CLI mag comando: list, init y run contraFakeTransport (inyectado)."""

import pytest

from multiagentg.presentation import cli


def test_list_e_init(capsys, tmp_path):
    assert cli.main(["comando", "--state-dir", str(tmp_path), "list"]) == 0
    assert "init" in capsys.readouterr().out
    (tmp_path / "x.txt").write_text("hola\n", encoding="utf-8")
    assert (
        cli.main(
            ["comando", "--state-dir", str(tmp_path), "init", "--repo", str(tmp_path)]
        )
        == 0
    )
    assert "Verificación" in capsys.readouterr().out


def test_run_desconocido_es_1(capsys, tmp_path):
    assert cli.main(["comando", "--state-dir", str(tmp_path), "run", "nope"]) == 1
    assert "no existe" in capsys.readouterr().out


def test_run_ejecuta_con_transporte_real_parcheado(capsys, tmp_path, monkeypatch):
    import litellm

    (tmp_path / "comandos").mkdir()
    (tmp_path / "comandos" / "eco.md").write_text("Repite: $1", encoding="utf-8")
    (tmp_path / "brains.toml").write_text(
        'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
        'base_url = "http://127.0.0.1:11434/v1"\nmodel = "qwen3:8b"\n'
        'band = "A"\napi_key_env = ""\n',
        encoding="utf-8",
    )

    def fake_completion(*, model, messages, api_base, api_key, **_limites):
        assert messages == [{"role": "user", "content": "Repite: hola"}]
        return {"choices": [{"message": {"content": "hola"}}]}

    monkeypatch.setattr(litellm, "completion", fake_completion)
    rc = cli.main(
        [
            "comando",
            "--state-dir",
            str(tmp_path),
            "run",
            "eco",
            "hola",
            "--repo",
            str(tmp_path),
        ]
    )
    assert rc == 0
    assert "hola" in capsys.readouterr().out


def test_help_menciona_comando(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["comando", "--help"])
    assert exc.value.code == 0
