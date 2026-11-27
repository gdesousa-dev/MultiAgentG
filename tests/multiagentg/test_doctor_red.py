"""The network and TLS section `mag doctor` prints (B-14).

The product has no proxy setting of its own: both outbound paths read the
environment. `mag doctor` reports that reading —which variables are set, which
proxies come out of them, which CA bundle a TLS call would use and the loopback
rule— and the report is not allowed to become a leak: a proxy URL carries its
credentials, and printing them would put the password on the terminal.
"""

import argparse
import io

import pytest

from multiagentg.infrastructure.brain_health import red
from multiagentg.presentation import cli


def _sin_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in (*red.PROXY_VARS, *red.CA_VARS):
        monkeypatch.delenv(nombre, raising=False)


def test_doctor_dice_que_variables_de_proxy_hay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The report names the variables it sees and the proxies that come out."""
    monkeypatch.setenv(
        "HTTP_PROXY", "http://usuario:clave-secreta@proxy.corp.test:3128"
    )
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp.test:3129")
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1,.interno.test")
    monkeypatch.delenv("ALL_PROXY", raising=False)
    texto = "\n".join(red.lineas())
    assert "HTTP_PROXY" in texto and "proxy.corp.test:3128" in texto
    assert "HTTPS_PROXY" in texto and "proxy.corp.test:3129" in texto
    assert "NO_PROXY" in texto and "localhost,127.0.0.1,.interno.test" in texto


def test_doctor_no_ensena_la_contrasena_del_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The password never appears; the account that owns it still identifies it."""
    monkeypatch.setenv(
        "HTTP_PROXY", "http://usuario:clave-secreta@proxy.corp.test:3128"
    )
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.delenv("ALL_PROXY", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    texto = "\n".join(red.lineas())
    assert "clave-secreta" not in texto, "the proxy password is never printed"
    assert "usuario" in texto


def test_doctor_dice_cuando_no_hay_proxy_en_el_entorno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No variable at all is a configuration too: it says requests go direct."""
    _sin_nada(monkeypatch)
    texto = "\n".join(red.lineas())
    assert "HTTP_PROXY" not in texto
    assert "direct" in texto.lower()


def test_doctor_dice_que_bundle_de_ca_privada_esta_puesto(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The CA bundle variable, and what it points at, is part of the report."""
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "corp-ca.pem"))
    texto = "\n".join(red.lineas())
    assert "SSL_CERT_FILE" in texto
    assert "corp-ca.pem" in texto


def test_doctor_nombra_la_exclusion_de_loopback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The report states the rule, so a corporate user knows it is not luck."""
    _sin_nada(monkeypatch)
    texto = "\n".join(red.lineas())
    assert "loopback" in texto.lower()


def test_mag_doctor_imprime_la_configuracion_de_red(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`mag doctor` prints the section after its own checks, exit code intact."""
    monkeypatch.setattr(
        cli.doctor,
        "run_all",
        lambda **kw: (cli.doctor.Check("python", cli.doctor.Status.OK, "ok"),),
    )
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.corp.test:3128")
    monkeypatch.delenv("NO_PROXY", raising=False)
    salida = io.StringIO()
    codigo = cli._print_doctor(argparse.Namespace(port=1, host="127.0.0.1"), salida)
    assert codigo == 0
    assert "proxy.corp.test:3128" in salida.getvalue()
    assert "1 comprobaciones" in salida.getvalue()
