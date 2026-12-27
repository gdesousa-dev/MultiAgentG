"""The map of a repository: its most relevant definitions within a token budget.

Tags (definitions and references of names) come from a tree-sitter query per
language. A graph of which file uses names of which other file is ranked with
PageRank, and the best definitions are drawn with their surrounding lines until
the budget is full. Files are read, messages told and tokens counted through the
ports of `sources`. The same files give the same map in every process, so
everything that shapes it is walked in sorted order.
"""

import functools
import math
import os
import re
import stat
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple, cast

import networkx as nx
from grep_ast import TreeContext, filename_to_lang
from grep_ast.tsl import get_language, get_parser
from pygments.lexers import guess_lexer_for_filename
from pygments.token import Token
from pygments.util import ClassNotFound
from tree_sitter import Query, QueryCursor

from multiagentg.application.repomap.sources import (
    RepoIO,
    TagCache,
    TagCacheError,
    TokenCounter,
)

UPDATING_REPO_MAP_MESSAGE = "Updating the repository map..."

_QUERIES = Path(__file__).parent / "queries"
_KINDS = {"name.definition.": "def", "name.reference.": "ref"}
#: The capture of a name that some pattern takes for a use and is not one.
_UNUSED = "name.unused"

# Ranking weights. Only the order they produce matters.
_MENTIONED_NAME = 10.0
_DESCRIPTIVE_NAME = 8.0
_PRIVATE_NAME = 0.1
_COMMON_NAME = 0.1
_UNUSED_NAME = 0.1
_COMMON_FROM = 6
_DESCRIPTIVE_LENGTH = 8
_USED_BY_CHAT = 50.0
_MENTIONED_FILE = 5.0
_FAVOURED_START = 10.0

_WINDOW_RESERVE = 4096
_LINE_WIDTH = 100
_SLOW_SECONDS = 1.0


class Tag(NamedTuple):
    """One name seen in a file: a definition or a reference, at a 0-based line."""

    rel_fname: str
    fname: str
    line: int
    name: str
    kind: str


#: One entry of the ranking: a file and the lines of one of its definitions, or
#: no lines for a file that is only named.
type _Item = tuple[str, tuple[int, ...]]


class _MemoryTags:
    """The tag cache of a map that was given none, or whose own one broke."""

    def __init__(self) -> None:
        self._entries: dict[str, Any] = {}

    def get(self, key: str) -> Any:
        return self._entries.get(key)

    def __getitem__(self, key: str) -> Any:
        return self._entries[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self._entries[key] = value

    def __len__(self) -> int:
        return len(self._entries)

    def recreate(self) -> "_MemoryTags":
        return _MemoryTags()


def find_src_files(directory: str) -> list[str]:
    """Every file below `directory`; a path that is not one comes back alone."""
    if not os.path.isdir(directory):
        return [directory]
    return sorted(
        os.path.join(parent, name)
        for parent, _, names in os.walk(directory)
        for name in names
    )


def get_scm_fname(lang: str) -> Path | None:
    """The tag query shipped for a language, if there is one."""
    path = _QUERIES / f"{lang}-tags.scm"
    return path if path.is_file() else None


@functools.cache
def _query(lang: str) -> Query | None:
    """The compiled tag query of a language that has both a grammar and a query."""
    path = get_scm_fname(lang)
    if path is None:
        return None
    try:
        language = get_language(cast(Any, lang))
    except LookupError:
        return None
    return Query(language, path.read_text(encoding="utf-8"))


def _lexed_names(fname: str, code: str) -> list[str]:
    """Every name token of a file, for grammars whose query finds no uses."""
    try:
        lexer = guess_lexer_for_filename(fname, code)
    except ClassNotFound:
        return []
    return [value for token, value in lexer.get_tokens(code) if token in Token.Name]


def _is_descriptive(name: str) -> bool:
    """A long name in snake, kebab or camel case says what it is about."""
    if len(name) < _DESCRIPTIVE_LENGTH or not re.search(r"[^\W\d_]", name):
        return False
    camel = any(c.islower() for c in name) and any(c.isupper() for c in name[1:])
    return camel or "_" in name.strip("_") or "-" in name.strip("-")


def _name_weight(name: str, mentioned: set[str], owners: int) -> float:
    weight = 1.0
    if name in mentioned:
        weight *= _MENTIONED_NAME
    if _is_descriptive(name):
        weight *= _DESCRIPTIVE_NAME
    if name.startswith("_"):
        weight *= _PRIVATE_NAME
    if owners >= _COMMON_FROM:
        weight *= _COMMON_NAME
    return weight


def _is_mentioned(rel: str, fnames: set[str], words: set[str]) -> bool:
    path = Path(rel)
    return rel in fnames or not words.isdisjoint((*path.parts, path.stem))


def _rank(
    tags: dict[str, list[Tag]],
    chat: set[str],
    mentioned_fnames: set[str],
    mentioned_idents: set[str],
) -> list[_Item]:
    """The definitions outside the chat, best first, then the other files."""
    declared_in: defaultdict[str, set[str]] = defaultdict(set)
    lines: defaultdict[tuple[str, str], set[int]] = defaultdict(set)
    uses: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for rel in sorted(tags):
        for tag in tags[rel]:
            if tag.kind == "def":
                declared_in[tag.name].add(rel)
                lines[rel, tag.name].add(tag.line)
            else:
                uses[tag.name][rel] += 1
    if not uses:
        for name, files in declared_in.items():
            uses[name].update(files)

    favoured = {
        rel for rel in tags if _is_mentioned(rel, mentioned_fnames, mentioned_idents)
    }

    # Who uses which name of whom, and how much that says about the name.
    edges: list[tuple[str, str, str, float]] = []
    weights: dict[str, float] = {}
    for name in sorted(declared_in):
        owners = sorted(declared_in[name])
        weight = _name_weight(name, mentioned_idents, len(owners))
        users = uses.get(name)
        if users:
            edges += [
                (source, target, name, weight * math.sqrt(users[source]))
                for source in sorted(users)
                for target in owners
            ]
        else:
            weight *= _UNUSED_NAME
            edges += [(target, target, name, weight) for target in owners]
        weights[name] = weight

    links: defaultdict[tuple[str, str], float] = defaultdict(float)
    outgoing: defaultdict[str, float] = defaultdict(float)
    for source, target, _, weight in edges:
        links[source, target] += weight
        outgoing[source] += weight

    graph = nx.DiGraph()
    graph.add_nodes_from(sorted(tags))
    graph.add_weighted_edges_from((*pair, weight) for pair, weight in links.items())
    start = {
        rel: 1.0 + (_FAVOURED_START if rel in chat or rel in favoured else 0.0)
        for rel in sorted(tags)
    }
    ranks = nx.pagerank(graph, personalization=start, dangling=start) if start else {}

    scores: defaultdict[tuple[str, str], float] = defaultdict(float)
    for source, target, name, weight in edges:
        flow = ranks[source] * weight / outgoing[source]
        scores[target, name] += flow * (_USED_BY_CHAT if source in chat else 1.0)
    for target, name in scores:
        scores[target, name] *= weights[name] * (
            _MENTIONED_FILE if target in favoured else 1.0
        )

    items: list[_Item] = [
        (rel, tuple(sorted(lines[rel, name])))
        for rel, name in sorted(scores, key=lambda key: (-scores[key], key))
        if rel not in chat
    ]
    listed = {rel for rel, _ in items}
    others = sorted(
        (rel for rel in tags if rel not in chat and rel not in listed),
        key=lambda rel: (not tags[rel], -ranks.get(rel, 0.0), rel),
    )
    return items + [(rel, ()) for rel in others]


class RepoMap:
    """A map of the files that are not in the chat, ranked and cut to a budget."""

    def __init__(
        self,
        map_tokens: int = 1024,
        root: str | None = None,
        main_model: TokenCounter | None = None,
        io: RepoIO | None = None,
        repo_content_prefix: str | None = None,
        verbose: bool = False,
        max_context_window: int | None = None,
        map_mul_no_files: int = 8,
        refresh: str = "auto",
        tags_cache: TagCache | None = None,
    ) -> None:
        if io is None or main_model is None:
            raise ValueError("RepoMap needs both io and main_model")
        self.io = io
        self.main_model = main_model
        self.root = root or os.getcwd()
        self.map_tokens = map_tokens
        self.repo_content_prefix = repo_content_prefix
        self.verbose = verbose
        self.max_context_window = max_context_window
        self.map_mul_no_files = map_mul_no_files
        self.refresh = refresh
        # Borrowed: whoever made the cache closes it.
        self._cache: TagCache = _MemoryTags() if tags_cache is None else tags_cache
        self._warned: set[str] = set()
        self._drawn: dict[tuple[str, tuple[int, ...]], str] = {}
        self._maps: dict[tuple, str | None] = {}
        self._last: tuple[str | None] | None = None
        self._last_seconds = 0.0
        self._disabled = False

    # ---------------------------------------------------------------- tags
    def get_tags(self, fname: str, rel_fname: str) -> list[Tag]:
        """The tags of a file, parsed again only when the file has changed."""
        path = os.path.abspath(fname)
        # One question to the disk: between two, the file could go away.
        try:
            status = os.stat(path)
        except OSError:
            status = None
        if status is None or not stat.S_ISREG(status.st_mode):
            self._warn_skipped(fname)
            return []
        mtime = status.st_mtime
        entry = self._with_cache(lambda cache: cache.get(path))
        if entry is not None and entry["mtime"] == mtime:
            return entry["data"]
        tags = list(self.get_tags_raw(fname, rel_fname))
        entry = {"mtime": mtime, "data": tags}
        self._with_cache(lambda cache: cache.__setitem__(path, entry))
        return tags

    def get_tags_raw(self, fname: str, rel_fname: str) -> Iterable[Tag]:
        """Parse a file and return its tags."""
        lang = filename_to_lang(fname)
        query = _query(lang) if lang else None
        if lang is None or query is None:
            return []
        code = self.io.read_text(fname)
        if not code:
            return []

        tree = get_parser(lang).parse(code.encode("utf-8", errors="replace"))
        found: dict[tuple[int, int, str], Tag] = {}
        not_uses: set[tuple[int, int]] = set()
        for capture, nodes in QueryCursor(query).captures(tree.root_node).items():
            kind = next(
                (kind for start, kind in _KINDS.items() if capture.startswith(start)),
                None,
            )
            for node in nodes:
                span = (node.start_byte, node.end_byte)
                if capture == _UNUSED:
                    not_uses.add(span)
                if kind is None:
                    continue
                name = (node.text or b"").decode("utf-8", errors="replace")
                line = node.start_point[0]
                found[*span, kind] = Tag(rel_fname, fname, line, name, kind)
        # A declared name is not also a use of it.
        not_uses.update((start, end) for start, end, kind in found if kind == "def")
        tags = [
            found[start, end, kind]
            for start, end, kind in sorted(found)
            if kind == "def" or (start, end) not in not_uses
        ]

        if {tag.kind for tag in tags} == {"def"}:
            tags += [
                Tag(rel_fname, fname, -1, name, "ref")
                for name in _lexed_names(fname, code)
            ]
        return tags

    def _with_cache[T](self, operation: Callable[[TagCache], T]) -> T:
        """Run a cache operation; a broken cache is recreated, then given up."""
        try:
            return operation(self._cache)
        except TagCacheError:
            pass
        try:
            self._cache = self._cache.recreate()
            return operation(self._cache)
        except TagCacheError as error:
            self.io.tool_warning(
                f"Repo map: the tag cache does not work ({error}); using memory."
            )
            self._cache = _MemoryTags()
            return operation(self._cache)

    def _warn_skipped(self, fname: str) -> None:
        if fname not in self._warned:
            self._warned.add(fname)
            self.io.tool_warning(f"Repo map: skipping {fname}, not a regular file.")

    # ----------------------------------------------------------------- map
    def get_repo_map(
        self,
        chat_files: Iterable[str],
        other_files: Iterable[str],
        mentioned_fnames: Iterable[str] | None = None,
        mentioned_idents: Iterable[str] | None = None,
        force_refresh: bool = False,
    ) -> str | None:
        """The map of `other_files` as seen from the chat, or None if empty."""
        chat = sorted(set(chat_files or ()))
        others = sorted(set(other_files or ()))
        if self._disabled or self.map_tokens <= 0 or not others:
            return None

        budget = self._budget(bool(chat))
        fnames = sorted(os.path.normpath(name) for name in mentioned_fnames or ())
        words = sorted(mentioned_idents or ())
        request: tuple = (tuple(chat), tuple(others), budget)
        if self.refresh == "auto":
            request = (*request, tuple(fnames), tuple(words))

        if not force_refresh:
            if self.refresh == "manual" and self._last is not None:
                return self._last[0]
            reuse = self.refresh == "files" or (
                self.refresh == "auto" and self._last_seconds > _SLOW_SECONDS
            )
            if reuse and request in self._maps:
                return self._maps[request]

        if self.verbose:
            self.io.tool_output(UPDATING_REPO_MAP_MESSAGE)
        started = time.monotonic()
        try:
            text = self._build(chat, others, budget, set(fnames), set(words))
        except RecursionError:
            self.io.tool_error("Repo map disabled: the repository is too deep.")
            self._disabled = True
            return None
        self._last_seconds = time.monotonic() - started
        self._last = (text,)
        self._maps[request] = text
        if self.verbose and text:
            tokens = self.main_model.token_count(text)
            self.io.tool_output(f"Repo map: {tokens} tokens.")
        return text

    def _budget(self, has_chat: bool) -> int:
        """With nothing in the chat there is room for a wider map."""
        if not has_chat and self.max_context_window:
            wider = min(
                self.map_tokens * self.map_mul_no_files,
                self.max_context_window - _WINDOW_RESERVE,
            )
            if wider > 0:
                return wider
        return self.map_tokens

    def _relative(self, fname: str) -> str:
        try:
            return os.path.relpath(fname, self.root)
        except ValueError:
            return fname

    def _build(
        self,
        chat: list[str],
        others: list[str],
        budget: int,
        mentioned_fnames: set[str],
        mentioned_idents: set[str],
    ) -> str | None:
        files: dict[str, str] = {}
        tags: dict[str, list[Tag]] = {}
        for fname in sorted({*chat, *others}):
            if not os.path.isfile(fname):
                self._warn_skipped(fname)
                continue
            rel = self._relative(fname)
            files[rel] = fname
            tags[rel] = self.get_tags(fname, rel)

        chat_rels = {self._relative(fname) for fname in chat}
        items = _rank(tags, chat_rels, mentioned_fnames, mentioned_idents)
        prefix = (self.repo_content_prefix or "").replace(
            "{other}", "other " if chat else ""
        )
        self._drawn = {}
        return self._fit(items, files, prefix, budget)

    def _fit(
        self, items: list[_Item], files: dict[str, str], prefix: str, budget: int
    ) -> str | None:
        """Draw the longest start of the ranking that fits the budget.

        The length grows by doubling, so that a huge ranking is never drawn
        whole, and closes in by halves once something is too long.
        """
        best = None
        fits, limit, step = 0, len(items), 1
        while fits < limit:
            count = min(fits + step, limit)
            text = prefix + self._draw(items[:count], files)
            if self.main_model.token_count(text) <= budget:
                best, fits, step = text, count, step * 2
            else:
                limit = count - 1
                step = max(1, (limit - fits + 1) // 2)
        return best

    def _draw(self, items: list[_Item], files: dict[str, str]) -> str:
        chosen: defaultdict[str, set[int]] = defaultdict(set)
        for rel, lines in items:
            chosen[rel].update(lines)

        parts: list[str] = []
        for rel in sorted(chosen):
            excerpt = self._excerpt(rel, files[rel], tuple(sorted(chosen[rel])))
            parts.append(f"\n{rel}:\n{excerpt}" if excerpt else f"\n{rel}\n")
        return "".join(
            f"{line[:_LINE_WIDTH]}\n" for line in "".join(parts).splitlines()
        )

    def _excerpt(self, rel: str, fname: str, lines: tuple[int, ...]) -> str:
        """The given lines of a file with the headers of the blocks around them."""
        if not lines:
            return ""
        if (rel, lines) not in self._drawn:
            code = self.io.read_text(fname)
            if not code:
                return ""
            if not code.endswith("\n"):
                code += "\n"
            context = TreeContext(
                rel,
                code,
                color=False,
                line_number=False,
                child_context=False,
                last_line=False,
                margin=0,
                mark_lois=False,
                loi_pad=0,
                show_top_of_file_parent_scope=False,
            )
            context.add_lines_of_interest(lines)
            context.add_context()
            self._drawn[rel, lines] = context.format()
        return self._drawn[rel, lines]
