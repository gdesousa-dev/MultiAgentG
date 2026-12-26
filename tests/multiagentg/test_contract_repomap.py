"""What `RepoMap` promises beyond `test_context_repomap.py`: rendering, refresh, ranking."""

import os
from pathlib import Path
from typing import Any

import pytest

from multiagentg.application.repomap import (
    RepoMap,
    Tag,
    TagCacheError,
    filter_important_files,
    is_important,
)
from multiagentg.infrastructure.repomap import DiskTagCache


class Tokens:
    def token_count(self, text: str) -> int:
        return max(1, len(text) // 4)


class RecordingIO:
    """Reads the disk and keeps every message, by level."""

    def __init__(self) -> None:
        self.output: list[str] = []
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.reads: list[str] = []

    def read_text(self, path: str) -> str | None:
        self.reads.append(path)
        return Path(path).read_text(encoding="utf-8")

    def tool_output(self, message: str) -> None:
        self.output.append(message)

    def tool_warning(self, message: str) -> None:
        self.warnings.append(message)

    def tool_error(self, message: str) -> None:
        self.errors.append(message)


def _write(root: Path, files: dict[str, str]) -> list[str]:
    paths = []
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        paths.append(str(path))
    return paths


def _repo_map(root: Path, io: RecordingIO | None = None, **options) -> RepoMap:
    return RepoMap(
        root=str(root), main_model=Tokens(), io=io or RecordingIO(), **options
    )


SMALL = {
    "lib.py": "import os\n\n\nclass Box:\n    size = 1\n\n    def open_box(self):\n"
    "        a = 1\n        return a\n\n    def close(self):\n        pass\n",
    "use.py": "from lib import Box\n\n\ndef main():\n    Box().open_box()\n",
    "notes.txt": "hi\n",
}


# ------------------------------------------------------------------- rendering
def test_the_map_lists_each_file_with_its_definition_lines(tmp_path: Path):
    text = _repo_map(tmp_path).get_repo_map([], _write(tmp_path, SMALL))
    assert text == (
        "\nlib.py:\n⋮\n│class Box:\n│    size = 1\n│\n│    def open_box(self):\n"
        "⋮\n│    def close(self):\n⋮\n"
        "\nnotes.txt\n"
        "\nuse.py:\n⋮\n│def main():\n⋮\n"
    )


def test_a_rendered_line_has_at_most_one_hundred_characters(tmp_path: Path):
    files = _write(tmp_path, {"a.py": f"def f_{'x' * 200}():\n    pass\n"})
    text = _repo_map(tmp_path).get_repo_map([], files)
    assert text is not None
    assert max(len(line) for line in text.splitlines()) == 100


def test_the_prefix_says_other_only_when_there_are_chat_files(tmp_path: Path):
    lib, use, _ = _write(tmp_path, SMALL)
    repo_map = _repo_map(tmp_path, repo_content_prefix="The {other}files:\n")
    alone = repo_map.get_repo_map([], [lib, use])
    beside = repo_map.get_repo_map([use], [lib])
    assert alone is not None and alone.startswith("The files:\n\nlib.py:")
    assert beside is not None and beside.startswith("The other files:\n\nlib.py:")


def test_a_file_in_a_folder_is_named_relative_to_the_root(tmp_path: Path):
    files = _write(tmp_path, {"pkg/mod.py": "def f():\n    pass\n"})
    text = _repo_map(tmp_path).get_repo_map([], files)
    assert text is not None and f"\n{os.path.join('pkg', 'mod.py')}:\n" in text


# ----------------------------------------------------------------- no map at all
def test_without_other_files_there_is_no_map(tmp_path: Path):
    files = _write(tmp_path, SMALL)
    assert _repo_map(tmp_path).get_repo_map(files, []) is None


@pytest.mark.parametrize("missing", ["io", "main_model"])
def test_the_ports_are_required(tmp_path: Path, missing: str):
    ports: dict[str, Any] = {"io": RecordingIO(), "main_model": Tokens()}
    ports[missing] = None
    with pytest.raises(ValueError, match="main_model"):
        RepoMap(root=str(tmp_path), **ports)


def test_a_recursion_error_disables_the_map(tmp_path: Path):
    class Deep(RecordingIO):
        def read_text(self, path: str) -> str | None:
            raise RecursionError

    io = Deep()
    files = _write(tmp_path, SMALL)
    repo_map = _repo_map(tmp_path, io)
    assert repo_map.get_repo_map([], files) is None
    assert len(io.errors) == 1
    assert repo_map.get_repo_map([], files) is None
    assert len(io.errors) == 1


# ------------------------------------------------------------------------ tags
def test_a_missing_file_is_warned_about_once_and_skipped(tmp_path: Path):
    io = RecordingIO()
    files = [*_write(tmp_path, SMALL), str(tmp_path / "gone.py")]
    repo_map = _repo_map(tmp_path, io, refresh="always")
    for _ in range(2):
        text = repo_map.get_repo_map([], files)
        assert text is not None and "lib.py:" in text
    assert len([w for w in io.warnings if "gone.py" in w]) == 1


def test_a_file_without_a_known_language_has_no_tags(tmp_path: Path):
    path, empty = _write(tmp_path, {"data.unknown": "def f(): pass\n", "e.py": ""})
    repo_map = _repo_map(tmp_path)
    assert repo_map.get_tags(path, "data.unknown") == []
    assert repo_map.get_tags(empty, "e.py") == []


def test_each_captured_name_gives_one_tag(tmp_path: Path):
    (path,) = _write(tmp_path, {"a.js": "run();\n"})
    tags = _repo_map(tmp_path).get_tags(path, "a.js")
    assert [(tag.line, tag.name, tag.kind) for tag in tags] == [(0, "run", "ref")]


def test_a_missing_file_has_no_tags_and_is_warned_about(tmp_path: Path):
    io = RecordingIO()
    assert _repo_map(tmp_path, io).get_tags(str(tmp_path / "gone.py"), "gone.py") == []
    assert len(io.warnings) == 1 and "gone.py" in io.warnings[0]


@pytest.mark.parametrize("last_time_seen", [1, 2])
def test_a_file_deleted_while_the_map_is_made_does_not_stop_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, last_time_seen: int
):
    io = RecordingIO()
    files = _write(tmp_path, {**SMALL, "gone.py": "def gone():\n    pass\n"})
    genuine, asked = os.path.isfile, []

    def vanishing(path: str) -> bool:
        """The file is there when it is asked for, and not a moment later."""
        found = genuine(path)
        if found and os.path.basename(path) == "gone.py":
            asked.append(path)
            if len(asked) == last_time_seen:
                os.unlink(path)
        return found

    monkeypatch.setattr(os.path, "isfile", vanishing)
    text = _repo_map(tmp_path, io).get_repo_map([], files)
    assert text is not None and "lib.py:" in text
    if not os.path.exists(tmp_path / "gone.py"):
        assert len([w for w in io.warnings if "gone.py" in w]) == 1


def test_the_tags_of_an_older_version_are_not_served(tmp_path: Path):
    (path,) = _write(tmp_path, {"a.py": "LIMIT = 1\n"})
    old = Tag("a.py", path, 0, "stale", "def")
    entry = {"mtime": os.path.getmtime(path), "data": [old]}
    with DiskTagCache(tmp_path, tmp_path / ".multiagentg.repomap.v2") as cache:
        cache[path] = entry
    with DiskTagCache(tmp_path) as cache:
        tags = _repo_map(tmp_path, tags_cache=cache).get_tags(path, "a.py")
    assert "LIMIT" in {tag.name for tag in tags}


def test_tags_are_parsed_again_only_when_the_file_changes(tmp_path: Path):
    io = RecordingIO()
    (path,) = _write(tmp_path, {"a.py": "def one():\n    pass\n"})
    repo_map = _repo_map(tmp_path, io)
    first = repo_map.get_tags(path, "a.py")
    assert repo_map.get_tags(path, "a.py") == first
    assert io.reads == [path]
    _write(tmp_path, {"a.py": "def two():\n    pass\n"})
    os.utime(path, (1, 1))
    assert {t.name for t in repo_map.get_tags(path, "a.py")} == {"two"}


def test_a_failing_cache_is_recreated_before_falling_back_to_memory(tmp_path: Path):
    class Failing(dict):
        """Fails on every read until it is recreated."""

        recreated = 0

        def get(self, key, default=None):
            raise TagCacheError("broken")

        def recreate(self):
            Failing.recreated += 1
            return Sound()

    class Sound(dict):
        def recreate(self):
            raise AssertionError("a sound cache is not recreated")

    # `dict` itself is the in-memory fallback, so the double must not be one.
    class Cache:
        def __init__(self, inner):
            self.inner = inner

        def get(self, key):
            return self.inner.get(key)

        def __getitem__(self, key):
            return self.inner[key]

        def __setitem__(self, key, value):
            self.inner[key] = value

        def __len__(self):
            return len(self.inner)

        def recreate(self):
            return Cache(self.inner.recreate())

    (path,) = _write(tmp_path, {"a.py": "def one():\n    pass\n"})
    repo_map = _repo_map(tmp_path, tags_cache=Cache(Failing()))
    for _ in range(2):
        assert {t.name for t in repo_map.get_tags(path, "a.py")} == {"one"}
    assert Failing.recreated == 1


# --------------------------------------------------------------------- refresh
def test_manual_refresh_returns_the_last_map_until_forced(tmp_path: Path):
    lib, use, _ = _write(tmp_path, SMALL)
    repo_map = _repo_map(tmp_path, refresh="manual")
    first = repo_map.get_repo_map([], [lib])
    assert repo_map.get_repo_map([], [lib, use]) == first
    forced = repo_map.get_repo_map([], [lib, use], force_refresh=True)
    assert forced is not None and "use.py:" in forced


def test_files_refresh_reuses_the_map_of_the_same_files(tmp_path: Path):
    files = _write(tmp_path, SMALL)
    repo_map = _repo_map(tmp_path, refresh="files")
    first = repo_map.get_repo_map([], files)
    _write(tmp_path, {"use.py": "def renamed():\n    pass\n"})
    os.utime(files[1], (1, 1))
    assert repo_map.get_repo_map([], files) == first
    other = repo_map.get_repo_map([], files[:2])
    assert other is not None and "renamed" in other


def test_always_refresh_sees_a_change(tmp_path: Path):
    files = _write(tmp_path, SMALL)
    repo_map = _repo_map(tmp_path, refresh="always")
    repo_map.get_repo_map([], files)
    _write(tmp_path, {"use.py": "def renamed():\n    pass\n"})
    os.utime(files[1], (1, 1))
    text = repo_map.get_repo_map([], files)
    assert text is not None and "renamed" in text


# ---------------------------------------------------------------------- budget
def test_without_chat_files_the_budget_grows_inside_the_context_window(tmp_path: Path):
    files = _write(
        tmp_path,
        {
            f"m{i:02}.py": "".join(f"def f{i}_{j}():\n    pass\n\n\n" for j in range(9))
            for i in range(40)
        },
    )
    plain = _repo_map(tmp_path, map_tokens=200).get_repo_map([], files)
    wide = _repo_map(
        tmp_path, map_tokens=200, max_context_window=100_000, map_mul_no_files=4
    ).get_repo_map([], files)
    capped = _repo_map(
        tmp_path, map_tokens=200, max_context_window=4096 + 400, map_mul_no_files=4
    ).get_repo_map([], files)
    beside = _repo_map(
        tmp_path, map_tokens=200, max_context_window=100_000, map_mul_no_files=4
    ).get_repo_map(files[:1], files[1:])
    assert plain and wide and capped and beside
    count = Tokens().token_count
    assert count(plain) <= 200 * 1.15 and count(beside) <= 200 * 1.15
    assert 200 * 1.15 < count(capped) <= 400 * 1.15 < count(wide) <= 800 * 1.15


# --------------------------------------------------------------------- ranking
def _survivors(root: Path, files: dict[str, str], budget: int, **call) -> str:
    """The map of `files` under a budget that cannot hold all of them."""
    paths = _write(root, files)
    chat = [p for p in paths if Path(p).name in call.pop("chat", ())]
    text = _repo_map(root, map_tokens=budget).get_repo_map(
        chat, [p for p in paths if p not in chat], **call
    )
    assert text is not None
    return text


def _peers(names: list[str]) -> dict[str, str]:
    """One file per name that defines it, and one user that calls them all once."""
    files = {
        f"d{i:02}.py": f"def {name}():\n    pass\n" for i, name in enumerate(names)
    }
    calls = "".join(f"{name}()\n" for name in names)
    return {**files, "zuser.py": calls}


NAMES = [f"plain{i:02}" for i in range(30)]
# The order of equals is free, so each boost is tried at both ends and in the middle.
PLACES = [0, 15, 29]


def test_the_ranking_budget_leaves_most_peers_out(tmp_path: Path):
    text = _survivors(tmp_path, _peers(NAMES), 60)
    assert 0 < sum(f"{name}()" in text for name in NAMES) < 15


@pytest.mark.parametrize("place", PLACES)
def test_a_mentioned_identifier_outranks_its_peers(tmp_path: Path, place: int):
    name = NAMES[place]
    text = _survivors(tmp_path, _peers(NAMES), 60, mentioned_idents={name})
    assert f"{name}()" in text


@pytest.mark.parametrize("place", PLACES)
def test_a_mentioned_file_outranks_its_peers(tmp_path: Path, place: int):
    files = {
        f"d{i:02}.py": f"def fn{i:02}():\n    pass\n\n\nfn{i:02}()\n" for i in range(30)
    }
    name = f"d{place:02}"
    by_file = _survivors(tmp_path, files, 60, mentioned_fnames={f"{name}.py"})
    assert f"{name}.py:" in by_file
    by_word = _survivors(tmp_path, files, 60, mentioned_idents={name})
    assert f"{name}.py:" in by_word


@pytest.mark.parametrize("place", PLACES)
def test_what_the_chat_files_use_outranks_its_peers(tmp_path: Path, place: int):
    files = {**_peers(NAMES), "chat.py": f"{NAMES[place]}()\n"}
    text = _survivors(tmp_path, files, 60, chat=("chat.py",))
    assert f"{NAMES[place]}()" in text


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("name", ["load_settings", "loadSettings"])
def test_a_long_structured_name_outranks_a_plain_one(
    tmp_path: Path, name: str, place: int
):
    names = [*NAMES[:place], name, *NAMES[place:]]
    assert f"{name}()" in _survivors(tmp_path, _peers(names), 60)


@pytest.mark.parametrize("place", PLACES)
def test_a_private_name_ranks_below_its_peers(tmp_path: Path, place: int):
    names = [*NAMES[:place], "_hidden", *NAMES[place:]]
    assert "_hidden()" not in _survivors(tmp_path, _peers(names), 60)


# ------------------------------------------------------------- important files
@pytest.mark.parametrize(
    "path",
    [
        "README",
        "README.md",
        "CHANGELOG.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        ".gitattributes",
        "requirements.txt",
        "setup.py",
        "package.json",
        "go.mod",
        "Cargo.toml",
        "pom.xml",
        "Gemfile",
        "composer.json",
        "tsconfig.json",
        ".editorconfig",
        ".pre-commit-config.yaml",
        "tox.ini",
        "pytest.ini",
        "Dockerfile",
        "docker-compose.yml",
        "Jenkinsfile",
        ".gitlab-ci.yml",
        ".circleci/config.yml",
        ".github/dependabot.yml",
        ".github/workflows/any-name.yml",
        "mkdocs.yml",
        "./README.md",
    ],
)
def test_a_file_that_explains_a_repository_is_important(path: str):
    assert is_important(path) is True
    assert is_important(path.replace("/", os.sep)) is True


@pytest.mark.parametrize(
    "path",
    [
        "docs/README.md",
        "src/package.json",
        "main.py",
        "readme.md",
        "workflows/ci.yml",
        "sub/.github/workflows/ci.yml",
        ".github/workflows/notes.md",
        "config.yml",
    ],
)
def test_only_the_root_copy_of_an_important_file_counts(path: str):
    assert is_important(path) is False


def test_the_filter_keeps_order_and_repetitions():
    paths = ["setup.py", "a.py", "README.md", "setup.py"]
    assert filter_important_files(paths) == ["setup.py", "README.md", "setup.py"]
    assert filter_important_files([]) == []
