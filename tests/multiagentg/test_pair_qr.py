"""The terminal QR of the pairing link: the library's code, nothing drawn by hand.

The pairing URL is the only payload. A real pairing code is a one-time secret
and no session or approval token goes with it; the only public code here is the
fixed one of the fixture. The helper is checked on what makes it trustworthy:

- the code is the library's own: automatic fit, the default medium
  correction and the four-module quiet zone the standard asks for;
- a plain stream gets half blocks and no escape sequence, a terminal gets the
  library's inverted TTY form, and both are the same code;
- every character the text form uses (U+00A0, U+2580, U+2584, U+2588) goes
  and comes back on UTF-8 streams, while a legacy stream that cannot carry
  them raises `UnicodeEncodeError` for the caller to fall back on -- with
  stream doubles built in memory, so no platform is skipped;
- the committed matrix is the production helper's own output, it is the only
  matrix artifact, and the helper never reaches for an image factory or the
  Pillow extra.
"""

import ast
import json
import re
from pathlib import Path

import pytest
import qrcode

from multiagentg.infrastructure.agent_server import pair_qr

URL = "http://127.0.0.1:8137/pair/0123456789abcdef0123456789abcdef"
CODIGO = "0123456789abcdef0123456789abcdef"
BLOQUES = ("\u00a0", "\u2580", "\u2584", "\u2588")

RAIZ = Path(__file__).resolve().parents[2]
AYUDANTE = (
    RAIZ / "src" / "multiagentg" / "infrastructure" / "agent_server" / "pair_qr.py"
)
FIXTURE = RAIZ / "tests" / "fixtures" / "pair-qr" / "matrix.json"


class FlujoDoble:
    """A text stream of one encoding that fails exactly where the real one fails.

    It is built in memory, so the same test covers the console of Windows and
    the terminal of POSIX on any machine: `write` encodes first and a character
    the encoding cannot carry raises the same `UnicodeEncodeError` a real stream
    raises. It is never skipped and it does not depend on the running platform.
    """

    def __init__(
        self, encoding: str = "utf-8", *, tty: bool = False, nueva_linea: str = "\n"
    ) -> None:
        self.encoding = encoding
        self._tty = tty
        self._nueva_linea = nueva_linea
        self.escrito = ""

    def write(self, texto: str) -> int:
        texto.encode(self.encoding)  # the failure of the real stream, same type
        self.escrito += texto.replace("\n", self._nueva_linea)
        return len(texto)

    def isatty(self) -> bool:
        return self._tty

    def flush(self) -> None:
        return None


def _fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _arbol() -> ast.Module:
    return ast.parse(AYUDANTE.read_text(encoding="utf-8"))


def test_the_matrix_is_the_library_fit_with_medium_correction_and_border_four():
    codigo = pair_qr.codigo(URL)
    assert codigo.error_correction == qrcode.constants.ERROR_CORRECT_M
    assert codigo.border == pair_qr.BORDE == 4
    matriz = pair_qr.matriz(URL)
    assert len(matriz) == len(matriz[0])
    assert len(matriz) == codigo.modules_count + 2 * pair_qr.BORDE


def test_the_size_fits_the_data_instead_of_being_declared():
    corto = pair_qr.codigo(URL).version
    largo = pair_qr.codigo(URL + "/" + "x" * 400).version
    assert corto >= 1
    assert largo > corto


def test_the_four_module_quiet_zone_is_white_on_every_side():
    matriz = pair_qr.matriz(URL)
    for fila in matriz[:4] + matriz[-4:]:
        assert not any(fila)
    for fila in matriz:
        assert not any(fila[:4])
        assert not any(fila[-4:])


def test_a_terminal_gets_the_inverted_tty_form_of_the_library():
    esperado = FlujoDoble(tty=True)
    directo = qrcode.QRCode(border=4)
    directo.add_data(URL)
    directo.make(fit=True)
    directo.print_ascii(out=esperado, tty=True)

    obtenido = FlujoDoble(tty=True)
    pair_qr.escribir(URL, obtenido)
    assert obtenido.escrito == esperado.escrito
    assert "\x1b[" in obtenido.escrito


def test_a_plain_stream_gets_half_blocks_and_no_escape_sequence():
    llano = FlujoDoble()
    pair_qr.escribir(URL, llano)
    tty = FlujoDoble(tty=True)
    pair_qr.escribir(URL, tty)
    assert "\x1b" not in llano.escrito
    assert set(BLOQUES) <= set(llano.escrito)
    assert llano.escrito != tty.escrito


@pytest.mark.parametrize(
    ("plataforma", "nueva_linea"), [("windows", "\r\n"), ("posix", "\n")]
)
def test_every_character_goes_and_comes_back_on_a_utf8_stream(
    plataforma: str, nueva_linea: str
):
    flujo = FlujoDoble("utf-8", nueva_linea=nueva_linea)
    pair_qr.escribir(URL, flujo)
    for caracter in BLOQUES:
        assert caracter in flujo.escrito
        assert caracter.encode("utf-8").decode("utf-8") == caracter
    assert ("\r\n" in flujo.escrito) is (plataforma == "windows")


def test_the_two_platform_doubles_differ_only_in_their_line_endings():
    windows = FlujoDoble("utf-8", nueva_linea="\r\n")
    posix = FlujoDoble("utf-8")
    pair_qr.escribir(URL, windows)
    pair_qr.escribir(URL, posix)
    assert windows.escrito != posix.escrito
    assert windows.escrito.replace("\r\n", "\n") == posix.escrito


def test_a_stream_without_isatty_is_treated_as_plain():
    class SinIsatty:
        def __init__(self) -> None:
            self.escrito = ""

        def write(self, texto: str) -> int:
            self.escrito += texto
            return len(texto)

        def flush(self) -> None:
            return None

    flujo = SinIsatty()
    pair_qr.escribir(URL, flujo)
    assert "\x1b" not in flujo.escrito
    assert set(BLOQUES) <= set(flujo.escrito)


def test_a_legacy_stream_raises_unicode_encode_error_for_the_caller():
    with pytest.raises(UnicodeEncodeError):
        pair_qr.escribir(URL, FlujoDoble("cp1252"))


def test_the_committed_matrix_is_the_production_helper_output():
    datos = _fixture()
    assert datos["url"] == URL
    assert datos["matrix"] == pair_qr.matriz(datos["url"])


def test_the_fixed_code_is_public_and_not_a_credential():
    codigo = _fixture()["url"].rsplit("/", 1)[1]
    assert codigo == CODIGO
    assert len(codigo) == 32
    assert set(codigo) <= set("0123456789abcdef")


def test_the_root_fixture_is_the_only_matrix_artifact():
    canvas = RAIZ / "vendor" / "agent-canvas"
    assert list(canvas.rglob("pair-qr/*.json")) == []


def test_the_helper_imports_no_image_factory():
    for nodo in ast.walk(_arbol()):
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                assert alias.name != "PIL"
                assert not alias.name.startswith("qrcode.image")
        elif isinstance(nodo, ast.ImportFrom):
            modulo = nodo.module or ""
            assert modulo != "PIL"
            assert not modulo.startswith("qrcode.image")


def test_the_helper_calls_no_image_factory():
    for nodo in ast.walk(_arbol()):
        if not isinstance(nodo, ast.Call):
            continue
        assert not (
            isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "make_image"
        )
        if isinstance(nodo.func, ast.Attribute) and nodo.func.attr == "make":
            assert not (
                isinstance(nodo.func.value, ast.Name) and nodo.func.value.id == "qrcode"
            )


def test_the_pil_extra_is_not_declared():
    pyproject = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    assert "qrcode[" not in pyproject
    assert re.search(r'"qrcode==8\.2"', pyproject)
