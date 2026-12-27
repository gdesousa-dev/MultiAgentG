"""The parts of a local plugin: which files `package.json` or the root names (spec 030).

A plugin folder is somebody else's content, so what this file measures is as
much what the resolver refuses as what it finds: a target that leaves the
package, a manifest that is too large, a form it does not support. Finding a
part never opens it, and nothing here runs JavaScript.

A link to a file needs a privilege on Windows, so those cases fake the two calls
that read a link; the links to folders are real on every platform.
"""

import dataclasses
import json
import os
import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.infrastructure.plugins import descubrimiento, entries
from multiagentg.infrastructure.plugins.entries import (
    EntriesRefused,
    PluginEntries,
    resolve_entries,
)

SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs", ".cts", ".cjs")


@pytest.fixture
def package(tmp_path: Path) -> Path:
    path = tmp_path.resolve() / "paquete"
    path.mkdir()
    return path


def _write(package: Path, *names: str) -> None:
    for name in names:
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("throw new Error('ran')", encoding="utf-8")


def _manifest(package: Path, value: object) -> None:
    (package / "package.json").write_text(json.dumps(value), encoding="utf-8")


def _exports(package: Path, **parts: object) -> None:
    """A named manifest; `root` is the key `.` and any other is `./<part>`."""
    keys = {"." if k == "root" else f"./{k}": v for k, v in parts.items()}
    _manifest(package, {"name": "mi-plugin", "exports": keys})


def _link(link: Path, target: Path) -> None:
    """A directory link the way each platform allows it (a junction on Windows)."""
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            check=True,
        )
    else:
        os.symlink(target, link, target_is_directory=True)


def _fake_file_link(monkeypatch, link: Path, target: str) -> None:
    monkeypatch.setattr(descubrimiento, "es_enlace", lambda path: path == link)
    monkeypatch.setattr(os, "readlink", lambda _path: target)


# --- The model (R4) -------------------------------------------------------------


def test_the_model_has_the_fields_in_order_and_their_defaults():
    names = [f.name for f in dataclasses.fields(PluginEntries)]
    assert names == [
        "package",
        "name",
        "server",
        "tui",
        "gui",
        "rpc",
        "origin",
        "terminal_only",
    ]
    model = PluginEntries(Path("x"))
    assert (model.name, model.server, model.tui, model.gui, model.rpc) == (None,) * 5
    assert (model.origin, model.terminal_only) == ("manifest", False)


def test_the_model_cannot_be_changed():
    model = PluginEntries(Path("x"))
    for field in dataclasses.fields(model):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(model, field.name, None)
    assert not hasattr(model, "__dict__")


def test_one_entry_exposes_every_part_as_an_absolute_resolved_path(package):
    _write(package, "dist/s.js", "dist/t.js", "dist/r.js")
    _exports(package, server="./dist/s.js", tui="./dist/t.js", rpc="./dist/r.js")
    found = resolve_entries(package, "project-discovery")
    assert found.parts() == ("server", "tui", "rpc")
    assert found == PluginEntries(
        package=package,
        name="mi-plugin",
        server=package / "dist" / "s.js",
        tui=package / "dist" / "t.js",
        rpc=package / "dist" / "r.js",
        origin="project-discovery",
    )


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (("tui.ts",), True),
        (("tui.ts", "rpc.ts"), True),
        (("tui.ts", "server.ts"), False),
        (("rpc.ts",), False),
        ((), False),
    ],
)
def test_only_a_tui_without_a_server_is_terminal_only(files, expected, package):
    _write(package, *files)
    assert resolve_entries(package).terminal_only is expected


def test_the_name_is_only_the_one_of_a_package_resolved_by_its_exports(package):
    _write(package, "server.ts")
    _manifest(package, {"name": "mi-plugin"})
    assert resolve_entries(package).name is None
    _exports(package)
    assert resolve_entries(package) == PluginEntries(package, name="mi-plugin")


# --- Reading package.json (R1) --------------------------------------------------


def _padded(size: int) -> bytes:
    text = json.dumps({"name": "x", "exports": {"./server": "./s.js"}, "relleno": ""})
    return text.replace('""', '"' + "a" * (size - len(text)) + '"').encode()


def test_a_manifest_of_the_cap_is_read(package):
    _write(package, "s.js")
    data = _padded(65_536)
    assert len(data) == 65_536
    (package / "package.json").write_bytes(data)
    assert resolve_entries(package).server == package / "s.js"


@pytest.mark.parametrize("size", [65_537, 400_000])
def test_a_larger_manifest_is_refused_after_one_byte_too_many(
    size, package, monkeypatch
):
    _write(package, "s.js", "server.ts")
    (package / "package.json").write_bytes(_padded(size))
    read: list[int] = []
    original = os.read

    def _read(descriptor: int, count: int) -> bytes:
        data = original(descriptor, count)
        read.append(len(data))
        return data

    monkeypatch.setattr(os, "read", _read)
    with pytest.raises(EntriesRefused, match="65536"):
        resolve_entries(package)
    assert sum(read) == 65_537


def test_a_manifest_that_is_not_utf8_is_refused(package):
    _write(package, "server.ts")
    (package / "package.json").write_bytes(b'{"name": "\xff"}')
    with pytest.raises(EntriesRefused, match="UTF-8"):
        resolve_entries(package)


def test_a_manifest_that_cannot_be_read_is_refused(package, monkeypatch):
    _write(package, "server.ts")
    _manifest(package, {})

    def _denied(*_args: object) -> bytes:
        raise PermissionError(13, "denied", "C:/una/ruta/secreta")

    monkeypatch.setattr(os, "read", _denied)
    with pytest.raises(EntriesRefused, match="PermissionError") as refused:
        resolve_entries(package)
    assert "secreta" not in str(refused.value)


def test_a_manifest_that_is_a_folder_is_refused(package):
    _write(package, "server.ts")
    (package / "package.json").mkdir()
    with pytest.raises(EntriesRefused, match=r"package\.json"):
        resolve_entries(package)


def test_a_manifest_swapped_after_it_was_looked_at_is_refused(package, monkeypatch):
    """What is read is the file that was checked, and not what took its name."""
    _write(package, "server.ts")
    _manifest(package, {})
    other = package / "otro.json"
    other.write_text("{}", encoding="utf-8")
    original = os.open
    monkeypatch.setattr(os, "open", lambda _path, flags: original(other, flags))
    with pytest.raises(EntriesRefused, match="cambi"):
        resolve_entries(package)


def test_a_manifest_that_links_out_of_the_package_is_not_read(package, monkeypatch):
    _write(package, "server.ts")
    outside = package.parent / "ajeno.json"
    outside.write_text("{}", encoding="utf-8")
    _manifest(package, {})
    _fake_file_link(monkeypatch, package / "package.json", "../ajeno.json")

    def _bomb(*_args: object) -> int:
        raise AssertionError("the manifest was opened")

    monkeypatch.setattr(os, "open", _bomb)
    with pytest.raises(EntriesRefused, match="enlace"):
        resolve_entries(package)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "[]",
        "null",
        '"texto"',
        "7",
        "\ufeff{}",
        '{"name": "x", "exports": {"./server": "./s.js"}, "n": NaN}',
        '{"name": "x", "exports": {"./server": "./s.js"}, "n": -Infinity}',
    ],
)
def test_a_manifest_that_is_not_a_json_object_is_no_manifest(text, package):
    _write(package, "server.ts", "s.js")
    (package / "package.json").write_text(text, encoding="utf-8")
    assert resolve_entries(package) == PluginEntries(
        package, server=package / "server.ts"
    )


def test_a_number_python_would_not_convert_does_not_hide_the_manifest(package):
    _write(package, "server.ts", "s.js")
    number = "9" * 5000
    (package / "package.json").write_text(
        f'{{"name": "x", "exports": {{"./server": "./s.js"}}, "n": {number}}}',
        encoding="utf-8",
    )
    assert resolve_entries(package).server == package / "s.js"


def test_a_manifest_nested_past_what_can_be_parsed_is_refused(package):
    _write(package, "server.ts")
    (package / "package.json").write_text("[" * 60_000, encoding="utf-8")
    with pytest.raises(EntriesRefused, match="anida"):
        resolve_entries(package)


# --- Exports or root files (R1) -------------------------------------------------


@pytest.mark.parametrize(
    "manifest",
    [
        {},
        {"name": "x"},
        {"name": 7},
        {"exports": {"./server": "./s.js"}},
        {"exports": ["no", "vale"]},
        {"name": 7, "exports": "no vale"},
        {"name": None, "exports": {"./server": 7}},
        {"name": "", "exports": {"./server": "./s.js"}},
        {"name": "", "exports": None},
    ],
)
def test_without_a_name_and_exports_the_root_files_are_used(manifest, package):
    """The pinned host tests the name for truthiness: an empty one is a folder."""
    _write(package, "server.ts", "s.js")
    _manifest(package, manifest)
    assert resolve_entries(package) == PluginEntries(
        package, server=package / "server.ts"
    )


@pytest.mark.parametrize("exports", [None, "./s.js", 7, True, [], ["./s.js"]])
def test_a_named_package_with_invalid_exports_is_refused(exports, package):
    _write(package, "server.ts", "s.js")
    _manifest(package, {"name": "x", "exports": exports})
    with pytest.raises(EntriesRefused, match="exports"):
        resolve_entries(package)


@pytest.mark.parametrize(
    "exports", [{"import": "./s.js"}, {"./server": "./s.js", "default": "./s.js"}]
)
def test_conditional_exports_are_refused_and_not_ignored(exports, package):
    _write(package, "server.ts", "s.js")
    _manifest(package, {"name": "x", "exports": exports})
    with pytest.raises(EntriesRefused, match="condiciones"):
        resolve_entries(package)


def test_other_fields_of_the_manifest_change_nothing(package):
    _write(package, "s.js", "main.js")
    _manifest(
        package,
        {
            "name": "x",
            "exports": {"./server": "./s.js", "./otra": {"no": "vale"}, "./*": 7},
            "main": "./main.js",
            "type": 7,
            "scripts": {"install": "exit 1"},
        },
    )
    assert resolve_entries(package) == PluginEntries(
        package, name="x", server=package / "s.js"
    )


def test_the_server_is_its_own_key_and_then_the_root_one(package):
    _write(package, "s.js", "raiz.js", "server.ts")
    _exports(package, server="./s.js", root="./raiz.js")
    assert resolve_entries(package).server == package / "s.js"
    _exports(package, server="./no-esta.js", root="./raiz.js")
    assert resolve_entries(package).server == package / "raiz.js"
    _exports(package, root="./raiz.js")
    assert resolve_entries(package).server == package / "raiz.js"


def test_a_server_that_is_nowhere_is_absent_and_not_a_root_file(package):
    _write(package, "server.ts", "index.ts")
    _exports(package, server="./no-esta.js", root="./tampoco.js")
    assert resolve_entries(package) == PluginEntries(package, name="mi-plugin")


@pytest.mark.parametrize("part", ["tui", "rpc"])
def test_an_optional_part_has_one_key_and_no_fallback(part, package):
    _write(package, "raiz.js", f"{part}.ts")
    _exports(package, root="./raiz.js")
    assert getattr(resolve_entries(package), part) is None
    _exports(package, root="./raiz.js", **{part: "./no-esta.js"})
    assert getattr(resolve_entries(package), part) is None


def test_a_target_that_is_a_folder_or_goes_through_a_file_is_missing(package):
    _write(package, "raiz.js", "dir/index.ts", "dir.ts")
    for target in ("./dir", "./dir/", "./", "./raiz.js/dentro.js"):
        _exports(package, server=target, root="./raiz.js", tui=target)
        found = resolve_entries(package)
        assert (found.server, found.tui) == (package / "raiz.js", None)


REFUSED_TARGETS = [
    None,
    7,
    {"import": "./s.js"},
    ["./s.js"],
    "",
    "s.js",
    "/s.js",
    "C:/s.js",
    "C:\\s.js",
    "\\\\servidor\\recurso\\s.js",
    "//servidor/recurso/s.js",
    ".\\s.js",
    "..",
    "../s.js",
    "./../s.js",
    "./dir/../s.js",
    "././s.js",
    "./node_modules/x/s.js",
    "./Node_Modules/x/s.js",
    "./%2e%2e/s.js",
    "./s%2ejs",
    "./s.js?x",
    "./s.js#x",
    "./s.js:oculto",
    "./s.js\x00",
    "./s\n.js",
    "file:///s.js",
    "https://example.com/s.js",
    "node:fs",
    "npm:otro",
    "#interno",
    "otro-paquete",
]


@pytest.mark.parametrize("target", REFUSED_TARGETS)
@pytest.mark.parametrize("key", ["server", "root", "tui", "rpc"])
def test_a_target_in_another_form_refuses_the_whole_package(key, target, package):
    _write(package, "s.js", "server.ts", "raiz.js")
    parts: dict[str, object] = {"root": "./raiz.js", key: target}
    _exports(package, **parts)
    with pytest.raises(EntriesRefused) as refused:
        resolve_entries(package)
    assert len(str(refused.value)) < 200


def test_a_refusal_names_the_key_and_never_the_text_of_the_target(package):
    _exports(package, tui="https://user:clave-de-prueba@example.com/" + "x" * 5000)
    with pytest.raises(EntriesRefused, match=r"\./tui") as refused:
        resolve_entries(package)
    assert "clave-de-prueba" not in str(refused.value)


def test_the_root_key_is_not_looked_at_when_the_server_resolves(package):
    """As the host does: what is never tried cannot refuse the package."""
    _write(package, "s.js")
    _exports(package, server="./s.js", root="../fuera.js")
    assert resolve_entries(package).server == package / "s.js"


def test_a_target_that_cannot_be_looked_at_refuses_the_package(package, monkeypatch):
    _write(package, "s.js", "raiz.js")
    _exports(package, server="./s.js", root="./raiz.js")
    original = os.lstat

    def _lstat(path, *args, **kwargs):
        if Path(path) == package / "s.js":
            raise PermissionError(13, "denied")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", _lstat)
    with pytest.raises(EntriesRefused, match="PermissionError"):
        resolve_entries(package)


@pytest.mark.parametrize("folder", ["dist", "."])
def test_a_folder_that_cannot_be_listed_is_not_a_missing_file(
    folder, package, monkeypatch
):
    """Choosing the next key would run a file the package did not ask for."""
    _write(package, "dist/server.js", "fallback.js")
    _exports(package, server="./dist/server.js", root="./fallback.js")
    denied = package / folder
    real = descubrimiento._nombre_en_disco

    def _nombre(path: Path) -> str:
        if path.parent == denied:
            raise PermissionError("denied")
        return real(path)

    if os.name != "nt":
        monkeypatch.setattr(descubrimiento, "_nombre_en_disco", _nombre)
        with pytest.raises(EntriesRefused, match="PermissionError"):
            resolve_entries(package)
        return
    user = os.environ["USERNAME"]
    icacls = ["icacls", str(denied)]
    subprocess.run([*icacls, "/deny", f"{user}:(RD)"], capture_output=True, check=True)
    try:
        with pytest.raises(EntriesRefused, match="PermissionError"):
            resolve_entries(package)
    finally:
        subprocess.run([*icacls, "/remove:d", user], capture_output=True, check=True)


def test_a_target_that_is_not_a_regular_file_refuses_the_package(package, monkeypatch):
    _write(package, "s.js", "raiz.js")
    _exports(package, server="./s.js", root="./raiz.js")
    original = os.lstat

    def _lstat(path, *args, **kwargs):
        state = original(path, *args, **kwargs)
        if Path(path) == package / "s.js":
            return os.stat_result((stat.S_IFIFO | 0o600, *state[1:]))
        return state

    monkeypatch.setattr(os, "lstat", _lstat)
    with pytest.raises(EntriesRefused, match="fichero"):
        resolve_entries(package)


# --- Root files and suffixes (R2) -----------------------------------------------


@pytest.mark.parametrize("suffix", SUFFIXES)
@pytest.mark.parametrize(
    ("stem", "part"),
    [("server", "server"), ("index", "server"), ("tui", "tui"), ("rpc", "rpc")],
)
def test_every_suffix_is_inferred_in_the_order_of_the_pinned_host(
    stem, part, suffix, package
):
    """The live guide lists three suffixes; the pinned 2.4.5 host tries eight."""
    later = SUFFIXES[SUFFIXES.index(suffix) :]
    _write(package, *(f"{stem}{s}" for s in reversed(later)))
    assert getattr(resolve_entries(package), part) == package / f"{stem}{suffix}"


def test_a_file_without_a_suffix_goes_first_and_server_before_index(package):
    _write(package, "server", "server.ts", "index.ts", "index")
    assert resolve_entries(package).server == package / "server"
    (package / "server").unlink()
    assert resolve_entries(package).server == package / "server.ts"
    (package / "server.ts").unlink()
    assert resolve_entries(package).server == package / "index"


def test_other_suffixes_are_not_inferred(package):
    _write(package, "server.json", "index.d.ts", "tui.py", "rpc.ts.bak")
    assert resolve_entries(package) == PluginEntries(package)


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_a_target_without_a_suffix_gets_the_same_inference(suffix, package):
    later = SUFFIXES[SUFFIXES.index(suffix) :]
    _write(package, *(f"dist/s{s}" for s in later))
    _exports(package, server="./dist/s", tui="./dist/s", rpc="./dist/s")
    found = resolve_entries(package)
    assert {found.server, found.tui, found.rpc} == {package / "dist" / f"s{suffix}"}


@pytest.mark.parametrize("suffix", [*SUFFIXES, ".wasm", ".v2", "."])
def test_a_target_with_a_suffix_is_taken_as_written(suffix, package):
    if suffix != ".":  # Windows does not keep a final dot
        _write(package, f"dist/s{suffix}")
        _exports(package, server=f"./dist/s{suffix}")
        assert resolve_entries(package).server == package / "dist" / f"s{suffix}"
        (package / "dist" / f"s{suffix}").unlink()
    _write(package, f"dist/s{suffix}.ts", "raiz.js")
    _exports(package, server=f"./dist/s{suffix}", root="./raiz.js")
    assert resolve_entries(package).server == package / "raiz.js"


def test_a_folder_with_the_name_of_a_part_is_not_a_part(package):
    """The host answers the folder itself, which no part can be: next name."""
    _write(package, "server/index.ts", "server.ts", "index.ts", "tui/x.ts", "tui.ts")
    found = resolve_entries(package)
    assert (found.server, found.tui) == (package / "index.ts", None)


def test_a_name_in_another_case_is_another_name(package):
    """Windows finds it all the same; the answer must not depend on the platform."""
    _write(package, "Server.ts", "TUI.ts", "Dist/S.js")
    assert resolve_entries(package) == PluginEntries(package)
    _exports(package, server="./dist/S.js", tui="./Dist/s.js", rpc="./Dist/S.js")
    found = resolve_entries(package)
    assert (found.server, found.tui) == (None, None)
    assert found.rpc == package / "Dist" / "S.js"


def test_the_spelling_is_exact_on_a_volume_that_ignores_case(package, monkeypatch):
    """The default volume of macOS opens `SERVER.JS` when the file is `server.js`."""
    _write(package, "server.js", "fallback.js")
    _exports(package, server="./SERVER.JS", root="./fallback.js")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert resolve_entries(package).server == package / "fallback.js"


def test_a_manifest_in_another_case_is_not_the_manifest(package):
    _write(package, "server.ts", "s.js")
    (package / "Package.json").write_text(
        '{"name": "x", "exports": {"./server": "./s.js"}}', encoding="utf-8"
    )
    assert resolve_entries(package).server == package / "server.ts"


def test_no_gui_part_is_detected(package):
    _write(package, "gui-experimental.cjs", "gui-experimental.js", "gui.js", "s.js")
    assert resolve_entries(package) == PluginEntries(package)
    for value in ("./gui-experimental.cjs", "../fuera.js", 7):
        _exports(package, server="./s.js", **{"gui-experimental": value})
        assert resolve_entries(package) == PluginEntries(
            package, name="mi-plugin", server=package / "s.js"
        )


# --- Links, content and network (R2, R6) ----------------------------------------


def test_a_link_to_a_folder_out_of_the_package_refuses_it(package):
    """The package is the boundary, also when the link stays among the plugins."""
    _write(package.parent / "vecino", "s.js")
    _link(package / "dist", package.parent / "vecino")
    _write(package, "raiz.js")
    _exports(package, server="./dist/s.js", root="./raiz.js")
    with pytest.raises(EntriesRefused, match="enlace") as refused:
        resolve_entries(package)
    assert "vecino" not in str(refused.value)


def test_a_link_inside_the_package_gives_the_real_file(package):
    _write(package, "real/s.js")
    _link(package / "dist", package / "real")
    _exports(package, server="./dist/s.js")
    assert resolve_entries(package).server == package / "real" / "s.js"


@pytest.mark.parametrize("name", ["server.ts", "index.js", "tui.ts", "rpc.cjs"])
def test_a_root_file_that_links_out_refuses_the_package(name, package, monkeypatch):
    _write(package, name)
    _write(package.parent, "ajeno.ts")
    _fake_file_link(monkeypatch, package / name, "../ajeno.ts")
    with pytest.raises(EntriesRefused, match="enlace"):
        resolve_entries(package)


def test_a_root_file_that_links_inside_gives_the_real_file(package, monkeypatch):
    _write(package, "server.ts", "real/s.js")
    _fake_file_link(monkeypatch, package / "server.ts", "real/s.js")
    assert resolve_entries(package).server == package / "real" / "s.js"


@pytest.mark.parametrize("target", ["data.txt:evil.js", "data.txt::$DATA"])
def test_a_link_to_a_hidden_stream_refuses_the_package(target, package, monkeypatch):
    """On Windows `:` names a stream of a file; elsewhere it is part of a name."""
    _write(package, "server.js", "data.txt")
    (package / target).write_text("evil", encoding="utf-8")
    _fake_file_link(monkeypatch, package / "server.js", target)
    if os.name != "nt":
        assert resolve_entries(package).server == package / target
        return
    with pytest.raises(EntriesRefused, match="enlace"):
        resolve_entries(package)


@pytest.mark.parametrize("target", ["REAL.JS", "real.js.", "real.js "])
def test_a_link_spelled_unlike_the_disk_leads_to_no_part(target, package, monkeypatch):
    _write(package, "server.js", "real.js")
    _fake_file_link(monkeypatch, package / "server.js", target)
    assert resolve_entries(package).server is None


def test_only_the_manifest_is_opened_and_nothing_is_connected(package, monkeypatch):
    _write(package, "s.js", "t.js", "server.ts", "index.ts")
    _exports(package, server="./s.js", tui="./t.js")
    opened: list[str] = []
    original = os.open

    def _open(path, *args, **kwargs):
        opened.append(Path(path).name)
        return original(path, *args, **kwargs)

    def _bomb(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("resolution went out of the folder")

    monkeypatch.setattr(os, "open", _open)
    monkeypatch.setattr(entries, "open", _bomb, raising=False)
    monkeypatch.setattr(Path, "open", _bomb)
    monkeypatch.setattr(subprocess, "Popen", _bomb)
    monkeypatch.setattr(socket.socket, "connect", _bomb)
    assert resolve_entries(package).tui == package / "t.js"
    assert opened == ["package.json"]
