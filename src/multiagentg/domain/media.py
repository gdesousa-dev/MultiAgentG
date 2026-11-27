"""Image caps (`media.image`) for the vendored read and attachment path.

The vendored read tool returns images whole: an image file read with `view`
becomes a `data:` URL of every byte the file had. The vendored attachment path
does the same for an image attached to a prompt: the bytes the client sends are
the bytes the model receives. Neither has a configurable cap of its own; the
only resize the vendored tree applies is fixed and provider-specific
(`sdk/llm/utils/image_resize.py`, dimensions hardcoded per provider), so an
image over a product limit still travels whole today.

`ImageCaps` is the product-side cap model — `auto_resize`, `max_width`,
`max_height`, `max_base64_bytes` — and `cap_image` is the single place where a
URL is measured against it:

- within the caps, the URL passes through byte for byte;
- over the caps with `auto_resize`, the image is re-encoded from its pixels at
  a smaller scale until it fits: the aspect ratio is preserved, the encoded
  length is measured in base64 bytes excluding the `data:` header, and the
  media type may change from the one the URL arrived with;
- over the caps without `auto_resize`, or when no encoding fits, the image is
  rejected with the reason that says which limit it broke.

The read stays in the vendored tool, so no file is opened twice and no second
reader or resizer is written: what this module decides is policy (which limit,
which scale), and the pixel work reuses the same codec the vendored resize
already uses. Without a codec in the environment the caps do not apply and the
image travels as it came: they are processing limits, not a boundary.

Metadata does not survive a re-encode (EXIF, XMP and the textual chunks of a
PNG are dropped when the image is rebuilt from its pixels), and it does not
appear where there was none: an image within the caps keeps the bytes it came
with, including whatever it carried.
"""

import base64
import io
from dataclasses import dataclass
from typing import Any

#: Scales tried under the dimension caps, only used while an encoding still
#: exceeds `max_base64_bytes`: 1.0 is the dimension-capped image itself.
_SCALES: tuple[float, ...] = (1.0, 0.75, 0.5, 0.35, 0.25)

#: JPEG qualities tried at each scale, after the PNG encoding of that scale.
_JPEG_QUALITIES: tuple[int, ...] = (92, 80, 60, 40, 25)


class ImageCapsError(ValueError):
    """Caps that are not a boolean decision or a positive whole number."""


#: The defaults, named once because a `slots` dataclass does not expose a
#: field's default through the class (the class attribute is the slot
#: descriptor, not the value).
_AUTO_RESIZE_POR_DEFECTO = True
_MAX_WIDTH_POR_DEFECTO = 2000
_MAX_HEIGHT_POR_DEFECTO = 2000
_MAX_BASE64_BYTES_POR_DEFECTO = 5 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ImageCaps:
    """The four knobs of `media.image`, with the documented defaults.

    `auto_resize` decides what happens to an image over a limit: resize it when
    true, reject it when false. `max_width` and `max_height` are in pixels and
    keep the aspect ratio (an image inside the box fits). `max_base64_bytes`
    measures the base64 payload alone, without the `data:` header, because that
    is what a provider's own limit counts.
    """

    auto_resize: bool = _AUTO_RESIZE_POR_DEFECTO
    max_width: int = _MAX_WIDTH_POR_DEFECTO
    max_height: int = _MAX_HEIGHT_POR_DEFECTO
    max_base64_bytes: int = _MAX_BASE64_BYTES_POR_DEFECTO

    @classmethod
    def from_dict(cls, data: Any) -> "ImageCaps":
        """The caps a document declares, or the defaults where it says nothing.

        A missing key takes the default, an unknown key is ignored (the
        document's other readers behave the same way) and a malformed value is
        an error carrying its key and the reason.
        """
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ImageCapsError("media.image debe ser una tabla de topes")
        return cls(
            auto_resize=_flag(data, _AUTO_RESIZE_POR_DEFECTO),
            max_width=_count(data, "max_width", _MAX_WIDTH_POR_DEFECTO),
            max_height=_count(data, "max_height", _MAX_HEIGHT_POR_DEFECTO),
            max_base64_bytes=_count(
                data, "max_base64_bytes", _MAX_BASE64_BYTES_POR_DEFECTO
            ),
        )


@dataclass(frozen=True, slots=True)
class CappedImage:
    """What a URL became after the caps read it.

    `url` always carries a usable answer: the same string when nothing applied
    or the image could not be processed, the re-encoded one when it was
    resized. `changed` says the bytes are not the ones that arrived,
    `rejected` says the image may not travel, and `reason` is the text for a
    user (why it was rejected, or that no resizer was available).
    """

    url: str
    changed: bool = False
    rejected: bool = False
    reason: str = ""


def cap_image(url: str, caps: ImageCaps) -> CappedImage:
    """Apply `caps` to one image URL and return what the model may receive."""
    header, marker, encoded = url.partition(";base64,")
    if not marker or not header.startswith("data:image/"):
        # Not a base64 image (a text `data:` URL, an http address): the caps
        # are not about it.
        return CappedImage(url=url)
    try:
        raw = base64.b64decode(encoded)
    except Exception:
        return CappedImage(
            url=url,
            rejected=True,
            reason="la carga base64 de la imagen no es decodificable",
        )
    decoded = _decode(raw)
    if decoded is None:
        return CappedImage(
            url=url,
            rejected=True,
            reason="la carga de la imagen no es una imagen decodificable",
        )
    if decoded is _NO_CODEC:
        # No codec here: the caps do not apply and the image travels as it
        # came, because they are a processing policy and not a boundary.
        return CappedImage(
            url=url, reason="sin codec de imagen: los topes no se aplican"
        )
    if _within_limits(decoded, len(encoded), caps):
        return CappedImage(url=url)
    if not caps.auto_resize:
        return CappedImage(
            url=url, rejected=True, reason=_over(decoded, len(encoded), caps)
        )
    fitted = _encode_within(raw, caps)
    if fitted is None:
        return CappedImage(
            url=url,
            rejected=True,
            reason="ninguna codificación de la imagen cabe en los topes",
        )
    return CappedImage(url=fitted, changed=True)


def _flag(data: dict, default: bool) -> bool:
    value = data.get("auto_resize", default)
    if not isinstance(value, bool):
        raise ImageCapsError("media.image.auto_resize debe ser true o false")
    return value


def _count(data: dict, key: str, default: int) -> int:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ImageCapsError(f"media.image.{key} debe ser un número entero")
    if value < 1:
        raise ImageCapsError(f"media.image.{key} debe ser positivo")
    return value


@dataclass(frozen=True, slots=True)
class _Measured:
    """The two measurements of a decoded image: box and encoded length."""

    width: int
    height: int


#: The sentinel of a missing codec: `None` from `_decode` means "not an image",
#: and "there is no resizer here" must not be confused with it.
_NO_CODEC = _Measured(-1, -1)


def _codec():
    """The image codec, or None when this environment does not carry one.

    Imported per call on purpose: the product runs on platforms where the codec
    is not a runtime dependency, and a module-level import would turn that into
    an import error instead of caps that do not apply.
    """
    try:
        from PIL import Image

        return Image
    except ImportError:
        return None


def _decode(raw: bytes) -> _Measured | None:
    """The box of the decoded image, None if it is not an image, or no-codec."""
    image_module = _codec()
    if image_module is None:
        return _NO_CODEC
    try:
        with image_module.open(io.BytesIO(raw)) as image:
            return _Measured(image.size[0], image.size[1])
    except Exception:
        return None


def _within_limits(measured: _Measured, base64_bytes: int, caps: ImageCaps) -> bool:
    over_box = measured.width > caps.max_width or measured.height > caps.max_height
    return not over_box and base64_bytes <= caps.max_base64_bytes


def _over(measured: _Measured, base64_bytes: int, caps: ImageCaps) -> str:
    parts = []
    if measured.width > caps.max_width or measured.height > caps.max_height:
        parts.append(
            f"mide {measured.width}x{measured.height} y los topes son "
            f"{caps.max_width}x{caps.max_height} píxeles"
        )
    if base64_bytes > caps.max_base64_bytes:
        parts.append(
            f"ocupa {base64_bytes} bytes en base64 y el tope es {caps.max_base64_bytes}"
        )
    return "la imagen se pasa de los topes: " + "; ".join(parts)


def _encode_within(raw: bytes, caps: ImageCaps) -> str | None:
    """A `data:` URL of the image small enough for the caps, or None.

    The image is first shrunk into the dimension box, keeping the aspect
    ratio; from there the scale ladder tries the PNG encoding and then the
    JPEG qualities, so a small enough encoding exists whenever the pixels can
    carry one.
    """
    image_module = _codec()
    if image_module is None:
        return None
    try:
        with image_module.open(io.BytesIO(raw)) as image:
            boxed = image.copy()
            boxed.thumbnail(
                (caps.max_width, caps.max_height),
                image_module.Resampling.LANCZOS,
            )
            for scale in _SCALES:
                attempt = boxed.copy()
                attempt.thumbnail(
                    (
                        max(1, round(boxed.width * scale)),
                        max(1, round(boxed.height * scale)),
                    ),
                    image_module.Resampling.LANCZOS,
                )
                encoded = _encode(attempt, None)
                if _fits(encoded, caps):
                    return encoded
                for quality in _JPEG_QUALITIES:
                    encoded = _encode(attempt, quality)
                    if _fits(encoded, caps):
                        return encoded
    except Exception:
        return None
    return None


def _fits(encoded: str | None, caps: ImageCaps) -> bool:
    if encoded is None:
        return False
    return len(encoded.partition(";base64,")[2]) <= caps.max_base64_bytes


def _encode(image, quality: int | None) -> str | None:
    """One encoding of `image` as a `data:` URL, or None when it cannot be made."""
    buffer = io.BytesIO()
    picture = image
    if quality is None:
        picture.save(buffer, format="PNG")
        mime = "image/png"
    else:
        if picture.mode not in ("RGB", "L"):
            picture = picture.convert("RGB")
        picture.save(buffer, format="JPEG", quality=quality)
        mime = "image/jpeg"
    payload = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:{mime};base64,{payload}"
