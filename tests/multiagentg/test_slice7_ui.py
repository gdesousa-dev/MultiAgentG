"""Slice 7 — UI sin build step."""

from pathlib import Path


def test_ui_files_exist():
    from multiagentg.ui import UI_DIR

    assert UI_DIR.exists()
    assert (UI_DIR / "index.html").exists()
    assert (UI_DIR / "style.css").exists()
    assert (UI_DIR / "app.js").exists()


def test_ui_no_build_step():
    """Verify UI has no build artifacts — plain HTML+JS+CSS."""
    from multiagentg.ui import UI_DIR

    # Should NOT have package.json, webpack, node_modules, etc.
    assert not (UI_DIR / "package.json").exists()
    assert not (UI_DIR / "node_modules").exists()
    assert not (UI_DIR / "dist").exists()
    assert not (UI_DIR / "build").exists()

    # Should NOT have .tsx, .jsx (React)
    tsx_files = list(UI_DIR.glob("*.tsx")) + list(UI_DIR.glob("*.jsx"))
    assert len(tsx_files) == 0

    # Should have only html, css, js
    files = list(UI_DIR.iterdir())
    for f in files:
        assert f.suffix in (".html", ".css", ".js"), f"Unexpected file {f}"


def test_ui_html_has_no_cdn():
    from multiagentg.ui import UI_DIR

    html = (UI_DIR / "index.html").read_text()
    # No CDN references (unpkg, cdnjs, etc.) — offline capable
    assert "unpkg.com" not in html
    assert "cdn.jsdelivr.net" not in html
    assert "cdnjs.cloudflare.com" not in html
    # Should reference local files
    assert 'href="style.css"' in html
    assert 'src="app.js"' in html


def test_ui_js_is_vanilla():
    from multiagentg.ui import UI_DIR

    js = (UI_DIR / "app.js").read_text()
    # No React, no webpack, no import statements for frameworks
    assert "import React" not in js
    assert "from 'react'" not in js
    assert "require('react')" not in js
    # Should be vanilla JS with fetch and EventSource
    assert "fetch" in js
    assert "EventSource" in js


def test_ui_served_by_same_process():
    """UI should be servable by same process — check that server can find it."""
    from multiagentg.ui import UI_DIR

    # Simulate what server would do: serve static files from UI_DIR
    assert UI_DIR.is_dir()
    # Index.html should be readable and contain expected elements
    html = (UI_DIR / "index.html").read_text()
    assert "MultiAgentG" in html
    assert "sessions-list" in html
    assert "items-container" in html
