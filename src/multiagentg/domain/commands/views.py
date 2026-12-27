"""The commands and pipelines of a parsed command line, as plain records.

The execution gate decides from these records, so anything whose value is not
written out literally is marked opaque and anything the grammar stumbled on is
marked as damaged.

One thing is read differently from the tree: the grammar files the words that
follow a redirection under the redirection (`rm x >log -rf`), while the shell
passes them to the command. They are counted here as words of the command, and
the number that belongs to a redirection (`0<file rm x`) is not one of them.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import pairwise

from tree_sitter import Node

from multiagentg.domain.commands.shell import ParseResult, parse


@dataclass(frozen=True)
class ShellProgram:
    """A command line together with its bytes and its tree."""

    source: str
    source_bytes: bytes
    parse_result: ParseResult = field(compare=False, repr=False)


@dataclass(frozen=True)
class ShellWord:
    """One word as written. `opaque` means the text may not be the value."""

    text: str
    node_type: str
    opaque: bool
    node: Node = field(compare=False, repr=False)


@dataclass(frozen=True)
class ShellCommand:
    """A simple command: its assignments, its name and the words after the name."""

    name: ShellWord | None
    words: tuple[ShellWord, ...]
    assignments: tuple[ShellWord, ...]
    node: Node = field(compare=False, repr=False)
    has_error: bool = False


@dataclass(frozen=True)
class ShellPipeline:
    """A pipeline; `complete` when every one of its stages is a simple command."""

    commands: tuple[ShellCommand, ...]
    complete: bool
    node: Node = field(compare=False, repr=False)
    has_error: bool = False


_REDIRECTIONS = frozenset({"file_redirect", "heredoc_redirect", "herestring_redirect"})
_PIPE_OPERATORS = frozenset({"|", "|&"})
#: Constructs where a redirection written at the end belongs to the last member.
_ENDS_IN_A_COMMAND = frozenset({"pipeline", "list", "negated_command"})
#: A character that makes the shell read a word as something else than its text.
_SHELL_SPECIAL = frozenset("\"'\\`$*?[]{}()<>|&;!~")
#: The grammar may leave the first brace of `{name}` outside.
_DESCRIPTOR = re.compile(r"[0-9]+|\{?[A-Za-z_][A-Za-z0-9_]*\}")
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\[[^]]*\])?\+?=")


def view_shell_program(source: str, parse_result: ParseResult) -> ShellProgram:
    """Pair `source` with its tree, refusing a tree that was not parsed from it."""
    encoded = source.encode("utf-8")
    # Only the end is compared: the root starts after any leading blank space.
    end = parse_result.tree.root_node.end_byte
    if end != len(encoded):
        raise ValueError(
            f"the tree ends at byte {end} and the byte length of the source "
            f"is {len(encoded)}"
        )
    return ShellProgram(source, encoded, parse_result)


def parse_shell_program(source: str) -> ShellProgram:
    """Parse `source` and return its view."""
    return view_shell_program(source, parse(source))


def node_text(program: ShellProgram, node: Node) -> str:
    """The piece of the source that `node` covers."""
    return program.source_bytes[node.start_byte : node.end_byte].decode("utf-8")


def iter_commands(program: ShellProgram) -> Iterator[ShellCommand]:
    """Every simple command, however deeply nested, in the order written."""
    for node, tail in _walk(program):
        if node.type == "command" and (command := _command(program, node, tail)):
            yield command


def iter_pipelines(program: ShellProgram) -> Iterator[ShellPipeline]:
    """Every pipeline, however deeply nested, in the order written."""
    for node, tail in _walk(program):
        if node.type == "pipeline":
            yield _pipeline(program, node, tail)


def command_basename(command: ShellCommand) -> str | None:
    """The last path component of the command's name, if the name can be read."""
    if command.name is None or command.name.opaque:
        return None
    return command.name.text.rsplit("/", 1)[-1]


def split_short_flags(text: str) -> frozenset[str]:
    """The letters of a bundle of short options; empty for anything else."""
    if not text.startswith("-") or text.startswith("--"):
        return frozenset()
    return frozenset(text[1:])


def is_long_flag(text: str, name: str) -> bool:
    """Whether `text` is exactly the long option `--name`."""
    return text == f"--{name}"


def split_key_value_word(word: ShellWord) -> tuple[str, str] | None:
    """Split a literal `key=value` word at its first equals sign."""
    if word.opaque:
        return None
    key, sign, value = word.text.partition("=")
    return (key, value) if key and sign else None


@dataclass(frozen=True)
class _Tail:
    """What the redirections after a command took from it."""

    words: tuple[Node, ...] = ()
    #: The source has text there that the grammar left out of the tree.
    lossy: bool = False


_NO_TAIL = _Tail()


def _walk(program: ShellProgram) -> Iterator[tuple[Node, _Tail]]:
    """Each node in source order, with what later redirections took from it.

    An explicit stack, so that a deeply nested line cannot exhaust recursion.
    """
    pending = [(program.parse_result.tree.root_node, _NO_TAIL)]
    while pending:
        node, tail = pending.pop()
        yield node, tail
        heir = None
        if node.type == "redirected_statement":
            heir = node.child_by_field_name("body")
            tail = _tail_of(program, node, tail)
        elif node.type in _ENDS_IN_A_COMMAND:
            heir = _last_member(node)
        pending.extend(
            (child, tail if child == heir else _NO_TAIL)
            for child in reversed(node.children)
        )


def _last_member(node: Node) -> Node | None:
    members = [child for child in node.named_children if child.type != "comment"]
    return members[-1] if members else None


def _tail_of(program: ShellProgram, statement: Node, after: _Tail) -> _Tail:
    """The command words inside the redirections of `statement`, before `after`."""
    redirections = [
        child for child in statement.children if child.type in _REDIRECTIONS
    ]
    words = [word for child in redirections for word in _arguments_within(child)]
    lossy = after.lossy or any(
        _loses_text(program, node) for node in (statement, *redirections)
    )
    return _Tail((*words, *after.words), lossy)


def _loses_text(program: ShellProgram, node: Node) -> bool:
    """Whether something is written between the children of `node`, in no one of them.

    The grammar drops a lone `-` before a redirection without calling it an error.
    """
    return any(
        program.source_bytes[one.end_byte : other.start_byte]
        .replace(b"\\\n", b"")
        .replace(b"\\\r\n", b"")
        .strip()
        for one, other in pairwise(node.children)
    )


def _arguments_within(redirect: Node) -> Iterator[Node]:
    """What a redirection node holds beyond its own target."""
    if redirect.type == "file_redirect":
        targets = redirect.children_by_field_name("destination")
        # Closing a descriptor takes no target, so every word is an argument.
        closes = any(child.type in ("<&-", ">&-") for child in redirect.children)
        yield from targets if closes else targets[1:]
    elif redirect.type == "heredoc_redirect":
        yield from redirect.children_by_field_name("argument")
        for child in redirect.children:
            yield from _arguments_within(child)


def _word(program: ShellProgram, node: Node) -> ShellWord:
    text = node_text(program, node)
    return ShellWord(text, node.type, _is_opaque(node, text), node)


def _name(program: ShellProgram, node: Node) -> ShellWord:
    """The command name, judged by the single thing it is written as."""
    text = node_text(program, node)
    parts = node.children
    opaque = len(parts) != 1 or _is_opaque(parts[0], text)
    return ShellWord(text, node.type, opaque, node)


def _is_opaque(node: Node, text: str) -> bool:
    if node.type == "variable_assignment":
        value = node.child_by_field_name("value")
        if value is not None and value.type != "word":
            return True
    elif node.type != "word":
        return True
    return not text or any(
        character.isspace() or character in _SHELL_SPECIAL for character in text
    )


def _is_descriptor(program: ShellProgram, node: Node) -> bool:
    """Whether the shell reads `node` as the descriptor of the redirection it touches.

    In `0<file rm x` the grammar takes the `0` for the name of the command, and in
    `rm x 0<file` for a word. `{name}<file` asks the shell to choose the number.
    """
    follows = program.source_bytes[node.end_byte : node.end_byte + 1]
    return follows in (b"<", b">") and bool(
        _DESCRIPTOR.fullmatch(node_text(program, node))
    )


def _command(program: ShellProgram, node: Node, tail: _Tail) -> ShellCommand | None:
    """The record of a command node, or None if it only holds redirections."""
    parts: list[Node] = []
    for child in node.children:
        if child.type in _REDIRECTIONS:
            parts.extend(_arguments_within(child))
        elif child.type != "comment":
            parts.append(child)
    parts += tail.words
    written = [part for part in parts if not _is_descriptor(program, part)]
    if not written:
        return None
    # Other shells read `{name}` as a word: who judges must know that it is there.
    named = any(
        node_text(program, part).endswith("}") for part in parts if part not in written
    )

    name: ShellWord | None = None
    assignments: list[ShellWord] = []
    words: list[ShellWord] = []
    for part in written:
        if name is not None:
            words.append(_word(program, part))
        elif part.type == "command_name":
            name = _name(program, part)
        elif part.type == "variable_assignment" or (
            _ASSIGNMENT.match(node_text(program, part))
        ):
            assignments.append(_word(program, part))
        else:
            # Behind a redirection the name is a word like others, without the
            # `command_name` node around it: `name.node` is then the word itself.
            word = _word(program, part)
            name = ShellWord(word.text, "command_name", word.opaque, part)
    damaged = (
        tail.lossy
        or named
        or _loses_text(program, node)
        or any(part.has_error for part in (node, *tail.words))
    )
    return ShellCommand(name, tuple(words), tuple(assignments), node, damaged)


def _pipeline(program: ShellProgram, node: Node, tail: _Tail) -> ShellPipeline:
    stages = [child for child in node.named_children if child.type != "comment"]
    commands: list[ShellCommand] = []
    for index, stage in enumerate(stages):
        carried = tail if index == len(stages) - 1 else _NO_TAIL
        inner: Node | None = stage
        while inner is not None and inner.type == "redirected_statement":
            carried = _tail_of(program, inner, carried)
            inner = inner.child_by_field_name("body")
        if inner is not None and inner.type == "command":
            command = _command(program, inner, carried)
            commands += [command] if command else []
    # A node that opens with the operator (`cat <<EOF | sh`) does not hold its
    # first stage, so it cannot be vouched for as a whole.
    headless = node.children[0].type in _PIPE_OPERATORS
    complete = bool(commands) and len(commands) == len(stages) and not headless
    return ShellPipeline(tuple(commands), complete, node, node.has_error)
