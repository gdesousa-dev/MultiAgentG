"""UI package — HTML + JS plain, no build step."""

from pathlib import Path

UI_DIR = Path(__file__).parent / "static"

__all__ = ["UI_DIR"]
