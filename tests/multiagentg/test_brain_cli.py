"""CLI mag brain: listar, conectar, toggles y modelo por defecto."""

import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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


@contextlib.contextmanager
def _ollama_falso(prefijo="/v1"):
    """Servidor local que solo contesta bajo `prefijo` (como Ollama bajo /v1)."""

    class Manejador(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != prefijo + "/models":
                self.send_response(404)
                self.end_headers()
                return
            cuerpo = json.dumps({"data": [{"id": "qwen3:8b"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def log_message(self, format, *args):
            pass

    servidor = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{servidor.server_port}"
    finally:
        servidor.shutdown()
        servidor.server_close()


def _conectar(nombre, base_url, tmp_path, monkeypatch, *extra):
    from multiagentg.infrastructure import doctor
    from multiagentg.infrastructure.brain_profiles.profiles import load_brain_profiles

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    rc = cli.main(
        ["brain", "connect", nombre, "--base-url", base_url, "--kind", "local", *extra]
    )
    return rc, load_brain_profiles(tmp_path).profiles[nombre]


def test_connect_ollama_sin_v1_descubre_en_vivo(capsys, tmp_path, monkeypatch):
    """P-032: sin /v1 decía «0 en vivo» y dejaba por defecto un modelo del
    catálogo que no está instalado; además el perfil guardaba una URL a la
    que Ollama no contesta."""
    with _ollama_falso() as base:
        rc, perfil = _conectar("ollama", base, tmp_path, monkeypatch)
    out = capsys.readouterr().out
    assert rc == 0
    assert "1 modelos (1 en vivo)" in out
    assert perfil.base_url == base + "/v1"
    assert perfil.model == "qwen3:8b"
    assert [m.id for m in perfil.models] == ["qwen3:8b"]
    assert "aviso" not in out


@pytest.mark.parametrize("sufijo", ["/v1", "/v1/"])
def test_connect_ollama_con_v1_no_lo_duplica(capsys, tmp_path, monkeypatch, sufijo):
    with _ollama_falso() as base:
        rc, perfil = _conectar("ollama", base + sufijo, tmp_path, monkeypatch)
    assert rc == 0
    assert perfil.base_url == base + "/v1"
    assert perfil.model == "qwen3:8b"


def test_connect_otro_proveedor_no_toca_la_url(capsys, tmp_path, monkeypatch):
    with _ollama_falso(prefijo="") as base:
        rc, perfil = _conectar("nvidia", base, tmp_path, monkeypatch)
    assert rc == 0
    assert perfil.base_url == base
    assert perfil.model == "qwen3:8b"


def test_connect_avisa_cuando_ningun_modelo_esta_en_vivo(capsys, tmp_path, monkeypatch):
    rc, perfil = _conectar("ollama", "http://127.0.0.1:1", tmp_path, monkeypatch)
    out = capsys.readouterr().out
    assert rc == 0
    assert "0 en vivo" in out
    assert "aviso" in out and "catálogo" in out
    assert perfil.base_url == "http://127.0.0.1:1/v1"


def test_providers_muestra_catalogo_y_filtro(capsys, tmp_path, monkeypatch):
    from multiagentg.infrastructure import doctor

    monkeypatch.setattr(doctor, "default_state_dir", lambda: tmp_path)
    assert cli.main(["brain", "providers"]) == 0
    out = capsys.readouterr().out
    assert "openai" in out and "gemini" in out and "connect" in out
    assert cli.main(["brain", "providers", "--buscar", "gem"]) == 0
    out2 = capsys.readouterr().out
    assert "gemini" in out2 and "openai" not in out2
