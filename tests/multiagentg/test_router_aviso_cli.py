"""`mag comando run` avisa en la sesión cuando la escalera baja de banda (PC-03).

El plan §6.3 pide avisar "en la sesión, no en un log": si el failover salta a
un perfil de otra banda, el operador lo ve en la salida del comando. Sin salto
a otra banda, la salida no lleva ningún aviso.
"""

import litellm

from multiagentg.presentation import cli

PLANTILLA_PERFIL = (
    'default_profile = "{defecto}"\n[[profiles]]\nname = "{nombre}"\n'
    'kind = "local"\nbase_url = "{url}"\nmodel = "m-{nombre}"\nband = "{banda}"\n'
    'api_key_env = ""\n'
)


def _estado(tmp_path, perfiles):
    """brains.toml con los perfiles [nombre, url, banda] y el comando eco."""
    (tmp_path / "comandos").mkdir()
    (tmp_path / "comandos" / "eco.md").write_text("Repite: $1", encoding="utf-8")
    (tmp_path / "brains.toml").write_text(
        "".join(
            PLANTILLA_PERFIL.format(nombre=n, url=u, banda=b, defecto=perfiles[0][0])
            for n, u, b in perfiles
        ),
        encoding="utf-8",
    )


def _run(tmp_path, perfiles, monkeypatch, cae):
    _estado(tmp_path, perfiles)

    def fake_completion(*, model, messages, api_base, api_key, **_limites):
        if api_base in cae:
            raise litellm.APIConnectionError("sin conexión", "openai", "m")
        assert messages
        return {"choices": [{"message": {"content": "respuesta del vivo"}}]}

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
    return rc


def test_el_aviso_de_bajada_de_banda_sale_en_la_sesion(capsys, tmp_path, monkeypatch):
    """S cae y contesta C: la salida lleva el aviso de bajada de banda."""
    caido = ("caido", "http://127.0.0.1:1/v1", "S")
    vivo = ("vivo", "http://127.0.0.1:2/v1", "C")
    rc = _run(tmp_path, [caido, vivo], monkeypatch, cae={caido[1]})
    salida = capsys.readouterr().out
    assert rc == 0
    assert "respuesta del vivo" in salida
    assert "aviso: bajada de banda S → C" in salida
    assert "vivo" in salida.split("aviso:")[-1]


def test_sin_bajada_de_banda_no_hay_aviso(capsys, tmp_path, monkeypatch):
    """Salto dentro de la misma banda: se contesta y no se avisa de bajada."""
    caido = ("caido", "http://127.0.0.1:1/v1", "A")
    vivo = ("vivo", "http://127.0.0.1:2/v1", "A")
    rc = _run(tmp_path, [caido, vivo], monkeypatch, cae={caido[1]})
    salida = capsys.readouterr().out
    assert rc == 0
    assert "respuesta del vivo" in salida
    assert "bajada de banda" not in salida


def test_sin_salto_tampoco_hay_aviso(capsys, tmp_path, monkeypatch):
    """Un solo perfil que contesta: ni salto ni aviso."""
    rc = _run(
        tmp_path, [("solo", "http://127.0.0.1:3/v1", "A")], monkeypatch, cae=set()
    )
    salida = capsys.readouterr().out
    assert rc == 0
    assert "respuesta del vivo" in salida
    assert "bajada de banda" not in salida
