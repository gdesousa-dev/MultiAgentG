"""Turn a command line into a bash syntax tree, without running any of it."""

from dataclasses import dataclass

from tree_sitter import Parser, Tree
from tree_sitter_language_pack import get_language


@dataclass(frozen=True)
class ParseResult:
    """The tree of one command line and whether the grammar had trouble with it."""

    tree: Tree
    has_error: bool


def parse(command: str) -> ParseResult:
    """Parse `command` as bash.

    Bad syntax does not raise, it sets `has_error`, and so does a NUL anywhere:
    shells drop it or stop at it, so the text read is not the text run. Text that
    has no UTF-8 form (a lone surrogate) raises `UnicodeEncodeError` before
    anything is parsed.
    """
    encoded = command.encode("utf-8")
    # A parser per call: a shared one would keep state from one caller to the next.
    tree = Parser(get_language("bash")).parse(encoded)
    return ParseResult(tree=tree, has_error=tree.root_node.has_error or "\0" in command)
