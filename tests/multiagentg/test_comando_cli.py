"""CLI mag comando: list, init y run contraFakeTransport (inyectado)."""

import pytest

from multiagentg.presentation import cli
from tests.multiagentg.servidor_falso import ServidorFalso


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


def test_init_write_crea_agents_md_y_no_pisa(capsys, tmp_path):
    args = ["comando", "--state-dir", str(tmp_path), "init", "--repo", str(tmp_path)]
    assert cli.main([*args, "--write"]) == 0
    salida = capsys.readouterr().out
    assert "AGENTS.md" in salida
    creado = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "Verificación" in creado
    assert cli.main([*args, "--write"]) == 1
    assert "ya existe" in capsys.readouterr().out
    assert (tmp_path / "AGENTS.md").read_text(encoding="utf-8") == creado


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


def test_run_con_pre_message_en_deny_no_llama_al_cerebro(capsys, tmp_path):
    """P-043: `mag comando run` también pasa por el hook `pre_message`.

    Lee el hooks.toml del --state-dir (no el del directorio por defecto) y el
    servidor del cerebro, por socket de verdad, no recibe ningún chat.
    """
    (tmp_path / "comandos").mkdir()
    (tmp_path / "comandos" / "eco.md").write_text("Repite: $1", encoding="utf-8")
    (tmp_path / "hooks.toml").write_text('pre_message = "deny"\n', encoding="utf-8")
    with ServidorFalso() as servidor:
        (tmp_path / "brains.toml").write_text(
            'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
            f'base_url = "{servidor.url}"\nmodel = "m"\n'
            'band = "A"\napi_key_env = ""\n',
            encoding="utf-8",
        )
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
        chats = len(servidor.chats())
    assert rc == 1
    assert "pre_message" in capsys.readouterr().out
    assert chats == 0


def test_run_con_pre_message_en_ask_frena_sin_interfaz(capsys, tmp_path):
    """P-043: sin nadie delante que confirme, `ask` es un freno, nunca un pase.

    La CLI no tiene dónde aprobar una confirmación: el mensaje no sale y la
    orden acaba con error, en vez de dar por buena una autorización que nadie dio.
    """
    (tmp_path / "comandos").mkdir()
    (tmp_path / "comandos" / "eco.md").write_text("Repite: $1", encoding="utf-8")
    (tmp_path / "hooks.toml").write_text('pre_message = "ask"\n', encoding="utf-8")
    with ServidorFalso() as servidor:
        (tmp_path / "brains.toml").write_text(
            'default_profile = "l"\n[[profiles]]\nname = "l"\nkind = "local"\n'
            f'base_url = "{servidor.url}"\nmodel = "m"\n'
            'band = "A"\napi_key_env = ""\n',
            encoding="utf-8",
        )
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
        chats = len(servidor.chats())
    assert rc == 1
    salida = capsys.readouterr().out
    assert "pre_message" in salida
    assert "ask" in salida
    assert chats == 0


def test_help_menciona_comando(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["comando", "--help"])
    assert exc.value.code == 0
