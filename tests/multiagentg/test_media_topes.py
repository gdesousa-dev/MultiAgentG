"""The caps of `media.image`: what each limit does, and what breaks it.

The images are generated here (no file is committed): PIL builds the bytes and
base64 turns them into the `data:` URL the vendored paths carry, so every cap is
measured against an image that exists only inside the test. The caps decide
resize, re-encode or reject; this is the policy, without the vendored tree.
"""

import base64
import io
import random

import pytest
from PIL import Image, PngImagePlugin

from multiagentg.domain.media import ImageCaps, ImageCapsError, cap_image


def png(width: int, height: int, seed: int = 7, extra: dict | None = None) -> str:
    """A `data:` URL of a generated PNG, optionally with textual metadata."""
    rnd = random.Random(seed)
    image = Image.frombytes("RGB", (width, height), rnd.randbytes(width * height * 3))
    buffer = io.BytesIO()
    info = None
    if extra:
        info = PngImagePlugin.PngInfo()
        for key, value in extra.items():
            info.add_text(key, value)
    image.save(buffer, format="PNG", pnginfo=info)
    payload = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{payload}"


def pesada(width: int, height: int) -> str:
    """A `data:` URL of a big generated PNG whose pixels do not compress.

    Only the byte cap can force a scale down here, which is what the ladder of
    encodings is for: the dimension caps do not touch it.
    """
    rnd = random.Random(11)
    image = Image.frombytes("RGB", (width, height), rnd.randbytes(width * height * 3))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    payload = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/png;base64,{payload}"


def decoded(url: str) -> Image.Image:
    payload = url.partition(";base64,")[2].encode("ascii")
    return Image.open(io.BytesIO(base64.b64decode(payload)))


def base64_bytes(url: str) -> int:
    return len(url.partition(";base64,")[2])


def test_defaults_are_the_documented_values():
    caps = ImageCaps()
    assert caps.auto_resize is True
    assert caps.max_width == 2000
    assert caps.max_height == 2000
    assert caps.max_base64_bytes == 5 * 1024 * 1024


def test_un_documento_parcial_completa_con_los_defectos():
    caps = ImageCaps.from_dict({"max_height": 500})
    assert caps.auto_resize is True
    assert caps.max_width == 2000
    assert caps.max_height == 500
    assert caps.max_base64_bytes == 5 * 1024 * 1024


def test_una_clave_desconocida_no_es_un_tope_y_no_rompe():
    caps = ImageCaps.from_dict({"jpeg": 3, "max_width": 10})
    assert caps.max_width == 10


@pytest.mark.parametrize(
    "table",
    [
        5,
        {"auto_resize": "si"},
        {"auto_resize": 1},
        {"max_width": 0},
        {"max_height": -1},
        {"max_base64_bytes": True},
        {"max_width": 20.5},
    ],
)
def test_un_valor_que_no_es_un_tope_es_error_con_su_clave(table):
    with pytest.raises(ImageCapsError):
        ImageCaps.from_dict(table)


def test_una_imagen_dentro_de_los_topes_viaja_igual():
    url = png(1200, 800)
    adjust = cap_image(url, ImageCaps())
    assert adjust.url == url
    assert adjust.changed is False
    assert adjust.rejected is False


def test_una_imagen_sobre_las_dimensiones_se_reduce_y_guarda_la_proporcion():
    url = png(4000, 2000)
    adjust = cap_image(url, ImageCaps())
    assert adjust.changed is True
    assert adjust.rejected is False
    image = decoded(adjust.url)
    assert image.size == (2000, 1000)
    assert base64_bytes(adjust.url) <= ImageCaps().max_base64_bytes
    assert adjust.url.startswith("data:image/")


def test_auto_resize_false_rechaza_una_imagen_grande_sin_tocarla():
    url = png(2400, 600)
    adjust = cap_image(url, ImageCaps(auto_resize=False))
    assert adjust.rejected is True
    assert adjust.changed is False
    assert "2400x600" in adjust.reason
    assert "2000x2000" in adjust.reason


def test_max_width_y_max_height_mandan_cada_uno_en_su_eje():
    adjust = cap_image(png(300, 100), ImageCaps(max_width=200, max_height=200))
    assert decoded(adjust.url).size == (200, 67)

    tall = cap_image(png(100, 900), ImageCaps(max_width=2000, max_height=100))
    assert decoded(tall.url).size == (11, 100)


def test_el_tope_de_bytes_baja_la_escala_hasta_caber():
    url = pesada(1500, 1500)
    big = base64_bytes(url)
    # Primero la calidad, sin cambiar de tamaño: la imagen cabe en JPEG.
    calidad = cap_image(url, ImageCaps(max_base64_bytes=big // 4))
    assert calidad.changed is True
    assert calidad.rejected is False
    assert base64_bytes(calidad.url) <= big // 4
    assert decoded(calidad.url).size == (1500, 1500)
    assert decoded(calidad.url).format == "JPEG"
    # Después la escala, cuando ninguna calidad cabe ya.
    escala = cap_image(url, ImageCaps(max_base64_bytes=big // 40))
    assert escala.changed is True
    assert escala.rejected is False
    assert base64_bytes(escala.url) <= big // 40
    assert decoded(escala.url).size[0] < 1500


def test_un_tope_de_bytes_que_no_cabe_en_ninguna_escala_rechaza():
    url = png(4000, 2000)
    adjust = cap_image(url, ImageCaps(max_base64_bytes=10))
    assert adjust.rejected is True
    assert adjust.url == url
    assert "topes" in adjust.reason


def test_las_dimensiones_y_los_bytes_avisan_juntos_cuando_ambos_se_pasan():
    url = png(4000, 2000)
    adjust = cap_image(url, ImageCaps(auto_resize=False))
    assert "píxeles" in adjust.reason
    assert "base64" in adjust.reason


def test_una_carga_que_no_es_imagen_se_rechaza():
    adjust = cap_image(
        "data:image/png;base64," + base64.b64encode(b"not an image at all").decode(),
        ImageCaps(),
    )
    assert adjust.rejected is True
    assert adjust.changed is False


def test_una_carga_base64_ilegible_se_rechaza():
    adjust = cap_image("data:image/png;base64,not base64!!", ImageCaps())
    assert adjust.rejected is True


def test_un_data_url_de_texto_y_una_url_http_viajan_sin_que_los_topes_los_miren():
    texto = "data:text/plain;base64,SG9sYQ=="
    http = "https://127.0.0.1/imagen.png"
    for url in (texto, http):
        adjust = cap_image(url, ImageCaps())
        assert adjust.url == url
        assert adjust.changed is False
        assert adjust.rejected is False


def test_sin_codec_los_topes_no_se_aplican_y_la_imagen_viaja(monkeypatch):
    monkeypatch.setattr("multiagentg.domain.media._codec", lambda: None)
    url = png(4000, 2000)
    adjust = cap_image(url, ImageCaps())
    assert adjust.rejected is False
    assert adjust.changed is False
    assert adjust.url == url
    assert "codec" in adjust.reason


def test_un_reajuste_no_deja_los_metadatos_que_traia_la_imagen():
    url = png(2000, 2000, extra={"Author": "credencial-de-prueba"})
    needle = b"credencial-de-prueba"
    assert needle in base64.b64decode(url.partition(";base64,")[2].encode("ascii"))
    adjust = cap_image(url, ImageCaps(max_width=400, max_height=400))
    assert adjust.changed is True
    assert needle not in base64.b64decode(
        adjust.url.partition(";base64,")[2].encode("ascii")
    )


def test_una_imagen_dentro_de_los_topes_conserva_sus_bytes_y_sus_metadatos():
    url = png(300, 200, extra={"Author": "credencial-de-prueba"})
    adjust = cap_image(url, ImageCaps())
    assert adjust.url == url
