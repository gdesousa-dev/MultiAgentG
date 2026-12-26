"""The commands and pipelines of a parsed command line, as plain records.

The execution gate decides from these records, so anything whose value is not
written out literally is marked opaque and anything the grammar stumbled on is
marked as damaged.

One thing is read differently from the tree: the grammar files the words that
follow a redirection under the redirection (`rm x >log -rf`), while the shell
passes them to the command. They are counted here as words of the command.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field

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
    for node, trailing in _walk(program.parse_result.tree.root_node):
        if node.type == "command":
            yield _command(program, node, trailing)


def iter_pipelines(program: ShellProgram) -> Iterator[ShellPipeline]:
    """Every pipeline, however deeply nested, in the order written."""
    for node, trailing in _walk(program.parse_result.tree.root_node):
        if node.type == "pipeline":
            yield _pipeline(program, node, trailing)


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


def _walk(root: Node) -> Iterator[tuple[Node, tuple[Node, ...]]]:
    """Each node in source order, with the words later redirections took from it.

    An explicit stack, so that a deeply nested line cannot exhaust recursion.
    """
    pending: list[tuple[Node, tuple[Node, ...]]] = [(root, ())]
    while pending:
        node, trailing = pending.pop()
        yield node, trailing
        heir = None
        if node.type == "redirected_statement":
            heir = node.child_by_field_name("body")
            trailing = _swallowed(node) + trailing
        elif node.type in _ENDS_IN_A_COMMAND:
            heir = _last_member(node)
        pending.extend(
            (child, trailing if child == heir else ())
            for child in reversed(node.children)
        )


def _last_member(node: Node) -> Node | None:
    members = [child for child in node.named_children if child.type != "comment"]
    return members[-1] if members else None


def _swallowed(statement: Node) -> tuple[Node, ...]:
    """The command words that sit inside the redirections of `statement`."""
    return tuple(
        word
        for child in statement.children
        if child.type in _REDIRECTIONS
        for word in _arguments_within(child)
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


def _command(
    program: ShellProgram, node: Node, trailing: tuple[Node, ...]
) -> ShellCommand:
    name: ShellWord | None = None
    assignments: list[ShellWord] = []
    words: list[ShellWord] = []
    for child in node.children:
        if child.type == "comment":
            continue
        if child.type in _REDIRECTIONS:
            words.extend(_word(program, extra) for extra in _arguments_within(child))
        elif name is None and child.type == "command_name":
            name = _name(program, child)
        elif name is None and child.type == "variable_assignment":
            assignments.append(_word(program, child))
        else:
            words.append(_word(program, child))
    words.extend(_word(program, extra) for extra in trailing)
    damaged = node.has_error or any(extra.has_error for extra in trailing)
    return ShellCommand(name, tuple(words), tuple(assignments), node, damaged)


def _pipeline(
    program: ShellProgram, node: Node, trailing: tuple[Node, ...]
) -> ShellPipeline:
    stages = [child for child in node.named_children if child.type != "comment"]
    commands: list[ShellCommand] = []
    for index, stage in enumerate(stages):
        carried = trailing if index == len(stages) - 1 else ()
        inner: Node | None = stage
        while inner is not None and inner.type == "redirected_statement":
            carried = _swallowed(inner) + carried
            inner = inner.child_by_field_name("body")
        if inner is not None and inner.type == "command":
            commands.append(_command(program, inner, carried))
    # A node that opens with the operator (`cat <<EOF | sh`) does not hold its
    # first stage, so it cannot be vouched for as a whole.
    headless = node.children[0].type in _PIPE_OPERATORS
    complete = bool(commands) and len(commands) == len(stages) and not headless
    return ShellPipeline(tuple(commands), complete, node, node.has_error)
