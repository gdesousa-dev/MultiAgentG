"""The Canvas package manifest must remain readable by the SVG import transform."""

from pathlib import Path

UTF8_BOM = b"\xef\xbb\xbf"


def test_canvas_package_json_has_no_utf8_bom():
    manifest = (
        Path(__file__).resolve().parents[2] / "vendor" / "agent-canvas" / "package.json"
    )

    assert not manifest.read_bytes().startswith(UTF8_BOM), (
        "a UTF-8 BOM makes JSON.parse reject package.json during SVG ?react transforms"
    )
