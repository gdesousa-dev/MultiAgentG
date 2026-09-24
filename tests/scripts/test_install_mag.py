import tomllib
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[2] / "installer" / "third_party.toml"

REQUIRED_TOOLS = ("git", "python", "uv", "node", "ollama")


def _manifest():
    return tomllib.loads(MANIFEST.read_text(encoding="utf-8"))


def test_manifest_exists_with_all_tools():
    data = _manifest()
    for tool in REQUIRED_TOOLS:
        assert tool in data["tool"], f"falta {tool}"


def test_every_tool_has_pinned_version_two_urls_and_hash():
    for name, spec in _manifest()["tool"].items():
        assert spec["version"], f"{name} sin version"
        assert len(spec["urls"]) >= 2, f"{name} sin espejo"
        assert all(u.startswith("https://") for u in spec["urls"]), f"{name} con URL no https"
        assert len(spec["sha256"]) == 64, f"{name} sin sha256"


def test_brain_defaults_have_review_date():
    brains = _manifest()["brains"]
    assert brains["revisado"]
    for profile in ("local", "openrouter", "gemini", "nvidia", "openai", "anthropic"):
        assert brains[profile]["modelo"], f"{profile} sin modelo sugerido"
