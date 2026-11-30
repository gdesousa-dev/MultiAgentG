"""CLI `mag cerebro auth`: several accounts per provider (B-09).

The provider is FAKE and marked as fake (`fake-openai`), and so is the
credential (`sk-falso-...`), which only ever enters through the standard
input: these tests drive `cli.main` with `sys.stdin` replaced, and assert the
secret reaches neither the output nor the registry file.
"""

import io
import logging
import os
import sys

import pytest

from multiagentg.presentation import cli


@pytest.fixture
def estado(tmp_path, monkeypatch):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    return tmp_path


def _entrada(monkeypatch, texto: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(texto))


def _perfil(estado) -> None:
    (estado / "brains.toml").write_text(
        'default_profile = "fake-openai"\n[[profiles]]\nname = "fake-openai"\n'
        'kind = "openai_compatible"\nbase_url = "https://fake.example/v1"\n'
        'model = "fake-model"\nband = "B"\napi_key_env = "FAKE_OPENAI_API_KEY"\n',
        encoding="utf-8",
    )


def _perfiles_de(estado) -> dict:
    from multiagentg.infrastructure.brain_profiles.profiles import (
        load_brain_profiles,
    )

    return load_brain_profiles(estado).profiles


def test_help_menciona_cerebro(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["cerebro", "--help"])
    assert exc.value.code == 0
    assert "cerebro" in capsys.readouterr().out


def test_usage_sin_subcomando(estado, capsys):
    assert cli.main(["cerebro"]) == 1
    assert "mag cerebro auth" in capsys.readouterr().out


def test_list_sin_cuentas(estado, capsys):
    assert cli.main(["cerebro", "auth", "list"]) == 0
    assert "sin cuentas" in capsys.readouterr().out


def test_add_list_activate_rename_remove(estado, capsys, monkeypatch):
    _entrada(monkeypatch, "sk-falso-clave-de-prueba-0123456789\n")
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "personal",
                "--method",
                "clave",
                "--env",
                "FAKE_OPENAI_API_KEY",
            ]
        )
        == 0
    )
    salida = capsys.readouterr().out
    assert "no se muestra" in salida
    assert "sk-falso" not in salida
    # El proveedor no es ningún perfil: se avisa, y la cuenta se guarda igual.
    assert "aviso" in salida

    _entrada(monkeypatch, "sk-falso-segunda-clave-9876543210\n")
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "trabajo",
                "--method",
                "clave",
                "--env",
                "FAKE_OPENAI_API_KEY_TRABAJO",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "del-entorno",
                "--method",
                "entorno",
                "--env",
                "FAKE_OPENAI_API_KEY_LOCAL",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert cli.main(["cerebro", "auth", "list"]) == 0
    salida = capsys.readouterr().out
    assert "fake-openai (activa: personal)" in salida
    assert "* personal  clave  FAKE_OPENAI_API_KEY" in salida
    assert "trabajo  clave  FAKE_OPENAI_API_KEY_TRABAJO" in salida
    assert "sk-falso" not in salida

    assert cli.main(["cerebro", "auth", "activate", "fake-openai", "trabajo"]) == 0
    assert "responde trabajo" in capsys.readouterr().out

    assert cli.main(["cerebro", "auth", "list", "fake-openai"]) == 0
    assert "* trabajo" in capsys.readouterr().out

    assert (
        cli.main(["cerebro", "auth", "rename", "fake-openai", "trabajo", "oficina"])
        == 0
    )
    assert "ahora se llama oficina" in capsys.readouterr().out
    assert cli.main(["cerebro", "auth", "list"]) == 0
    salida = capsys.readouterr().out
    assert "* oficina" in salida

    assert cli.main(["cerebro", "auth", "remove", "fake-openai", "oficina"]) == 0
    assert "ahora responde personal" in capsys.readouterr().out
    assert cli.main(["cerebro", "auth", "remove", "fake-openai", "personal"]) == 0
    assert "ahora responde del-entorno" in capsys.readouterr().out
    assert cli.main(["cerebro", "auth", "remove", "fake-openai", "del-entorno"]) == 0
    assert "sin cuentas" in capsys.readouterr().out
    assert cli.main(["cerebro", "auth", "list"]) == 0
    assert "sin cuentas" in capsys.readouterr().out


def test_la_credencial_entra_por_stdin_y_queda_fuera_del_fichero(
    estado, capsys, monkeypatch
):
    _entrada(monkeypatch, "  sk-falso-clave-de-prueba-0123456789  \n")
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "personal",
                "--method",
                "clave",
                "--env",
                "FAKE_OPENAI_API_KEY",
            ]
        )
        == 0
    )
    salida = capsys.readouterr().out
    assert "sk-falso" not in salida
    texto = (estado / "cuentas.toml").read_text(encoding="utf-8")
    assert "sk-falso-clave-de-prueba-0123456789" not in texto
    from multiagentg.domain.secretos import hallazgos

    assert hallazgos(texto) == ()


def test_el_metodo_comando_guarda_el_comando_para_la_puerta(
    estado, capsys, monkeypatch, tmp_path
):
    guion = tmp_path / "guion_falso.py"
    guion.write_text("print('sk-falso-clave-de-prueba-0123456789')\n", encoding="utf-8")
    comando = f'"{sys.executable}" "{guion}"'
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "personal",
                "--method",
                "comando",
                "--env",
                "FAKE_OPENAI_API_KEY",
                "--command",
                comando,
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert cli.main(["cerebro", "auth", "list"]) == 0
    salida = capsys.readouterr().out
    assert "* personal  comando  FAKE_OPENAI_API_KEY" in salida
    assert comando in salida


def test_add_con_errores_claros(estado, capsys, monkeypatch):
    _entrada(monkeypatch, "sk-falso-clave-de-prueba-0123456789\n")
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "personal",
                "--method",
                "clave",
                "--env",
                "FAKE_OPENAI_API_KEY",
            ]
        )
        == 0
    )
    capsys.readouterr()
    # Nombre repetido dentro del proveedor.
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "personal",
                "--method",
                "entorno",
                "--env",
                "FAKE_OPENAI_API_KEY_2",
            ]
        )
        == 1
    )
    assert "ya existe" in capsys.readouterr().out
    # La misma variable en otro proveedor.
    _entrada(monkeypatch, "sk-falso-segunda-clave-9876543210\n")
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-anthropic",
                "personal",
                "--method",
                "clave",
                "--env",
                "FAKE_OPENAI_API_KEY",
            ]
        )
        == 1
    )
    assert "ya guarda la credencial" in capsys.readouterr().out
    # Un comando que lleva la clave dentro.
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-anthropic",
                "otro",
                "--method",
                "comando",
                "--env",
                "FAKE_ANTHROPIC_API_KEY",
                "--command",
                "echo sk-falso-clave-1234567890",
            ]
        )
        == 1
    )
    assert "lleva una credencial" in capsys.readouterr().out
    # Una cuenta que no existe.
    assert cli.main(["cerebro", "auth", "activate", "fantasma", "x"]) == 1
    assert "no tiene cuentas" in capsys.readouterr().out
    assert cli.main(["cerebro", "auth", "list", "fantasma"]) == 1


def test_una_cuenta_clave_sin_stdin_no_se_crea(estado, capsys, monkeypatch):
    _entrada(monkeypatch, "   \n")
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "personal",
                "--method",
                "clave",
                "--env",
                "FAKE_OPENAI_API_KEY",
            ]
        )
        == 1
    )
    assert "entrada estándar" in capsys.readouterr().out
    assert not (estado / "cuentas.toml").exists()


# --- The two startup paths that fill the profile's variable -------------------


def test_el_arranque_del_servidor_llena_la_variable_del_perfil(
    estado, capsys, monkeypatch
):
    from multiagentg.presentation.cli import _persistencia_vendor

    _perfil(estado)
    _entrada(monkeypatch, "sk-falso-clave-de-prueba-0123456789\n")
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "personal",
                "--method",
                "clave",
                "--env",
                "FAKE_OPENAI_API_KEY_TRABAJO",
            ]
        )
        == 0
    )
    capsys.readouterr()
    entorno: dict[str, str] = {}
    _persistencia_vendor(estado, entorno)
    assert entorno["FAKE_OPENAI_API_KEY"] == "sk-falso-clave-de-prueba-0123456789"
    assert entorno["OH_PERSISTENCE_DIR"].endswith("agente")


def test_en_una_corrida_la_credencial_de_comando_se_deniega_sin_correr(
    estado, capsys, monkeypatch, caplog
):
    """A headless run registers its workspace as an unsupervised space, so the
    ask of the credential command is denied with the policy's own reason and
    the command never runs."""
    from multiagentg.infrastructure.agent_server import headless
    from multiagentg.infrastructure.automatizaciones import politica

    _perfil(estado)
    guion = estado / "guion_falso.py"
    marca = estado / "prueba-de-run.txt"
    guion.write_text(
        "from pathlib import Path\n"
        f"Path({str(marca)!r}).write_text('corrio', encoding='utf-8')\n"
        "print('sk-falso-clave-de-prueba-0123456789')\n",
        encoding="utf-8",
    )
    assert (
        cli.main(
            [
                "cerebro",
                "auth",
                "add",
                "fake-openai",
                "personal",
                "--method",
                "comando",
                "--env",
                "FAKE_OPENAI_API_KEY",
                "--command",
                f'"{sys.executable}" "{guion}"',
            ]
        )
        == 0
    )
    capsys.readouterr()
    trabajo = estado / "trabajo"
    trabajo.mkdir(exist_ok=True)
    politica.registrar_raiz_de_corridas(trabajo)
    try:
        monkeypatch.delenv("FAKE_OPENAI_API_KEY", raising=False)
        with caplog.at_level(
            logging.WARNING, logger="multiagentg.infrastructure.cerebros.cuentas"
        ):
            headless._aplicar_cuentas(estado, trabajo, _perfiles_de(estado))
    finally:
        politica.retirar_raiz_de_corridas(trabajo)
    assert not marca.exists()
    assert "FAKE_OPENAI_API_KEY" not in os.environ
    assert "no autorizó su comando" in caplog.text
    assert politica.MOTIVO_SIN_SUPERVISION in caplog.text
