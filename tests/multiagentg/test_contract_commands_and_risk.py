"""What the shell view and the risk scale promise beyond their `test_safety_*` files."""

import pytest
from pydantic import ValidationError

from multiagentg.domain.commands import (
    ShellCommand,
    ShellWord,
    command_basename,
    iter_commands,
    iter_pipelines,
    parse_shell_program,
    split_key_value_word,
)
from multiagentg.domain.risk import (
    AlwaysConfirm,
    ConfirmationPolicyBase,
    ConfirmRisky,
    NeverConfirm,
    SecurityRisk,
)


def _commands(source: str) -> list[ShellCommand]:
    return list(iter_commands(parse_shell_program(source)))


def _names(source: str) -> list[str | None]:
    return [command_basename(command) for command in _commands(source)]


# ----------------------------------------------------------------------- words
@pytest.mark.parametrize(
    ("word", "node_type", "opaque"),
    [
        ("plain", "word", False),
        ("-rf", "word", False),
        ("/tmp/a.txt", "word", False),
        ("if=/dev/zero", "word", False),
        ("5", "number", True),
        ("'a b'", "raw_string", True),
        ('"c"', "string", True),
        ("''", "raw_string", True),
        ("*.py", "word", True),
        ("~/x", "word", True),
        ("b!", "word", True),
        ("$HOME", "simple_expansion", True),
        ("${HOME}", "expansion", True),
        ("$(id)", "command_substitution", True),
        ("$((1+2))", "arithmetic_expansion", True),
        ("a{1,2}", "concatenation", True),
        ('-r"f"', "concatenation", True),
        ("a\\ b", "word", True),
    ],
)
def test_a_word_is_opaque_unless_its_text_is_its_value(
    word: str, node_type: str, opaque: bool
):
    command = _commands(f"run {word} last")[0]
    first = command.words[0]
    assert (first.text, first.node_type, first.opaque) == (word, node_type, opaque)
    assert command.words[-1].text == "last"


@pytest.mark.parametrize("name", ['"ls"', 'l"s"', "$CMD", "l\\s", "$(echo ls)"])
def test_a_name_that_is_not_literal_is_opaque(name: str):
    command = _commands(f"{name} -l")[0]
    assert command.name is not None
    assert (command.name.text, command.name.node_type) == (name, "command_name")
    assert command.name.opaque is True
    assert command_basename(command) is None


@pytest.mark.parametrize(
    ("source", "assignments", "words"),
    [
        ("A=x cmd B=y", [("A=x", False)], [("B=y", False)]),
        ("A=1 cmd", [("A=1", True)], []),
        ("A='q' cmd", [("A='q'", True)], []),
        ("A=$X cmd", [("A=$X", True)], []),
        ("A+=1 cmd", [("A+=1", True)], []),
        ("A= cmd", [("A=", False)], []),
    ],
)
def test_only_what_precedes_the_name_is_an_assignment(source, assignments, words):
    (command,) = _commands(source)
    assert [(w.text, w.opaque) for w in command.assignments] == assignments
    assert [(w.text, w.opaque) for w in command.words] == words


def test_redirections_and_comments_are_not_words():
    (command,) = _commands("echo hi >&2 2>/dev/null <<< word # note")
    assert [word.text for word in command.words] == ["hi"]


@pytest.mark.parametrize("source", ["A=1 B=2", "> file", "[ a ]", "", "# note"])
def test_what_runs_no_command_has_none(source: str):
    assert _commands(source) == []


# -------------------------------------------------------------------- commands
@pytest.mark.parametrize(
    ("source", "names"),
    [
        ("a && (b; c | d) || e", ["a", "b", "c", "d", "e"]),
        ("if x; then y; fi", ["x", "y"]),
        ("for i in 1; do z; done", ["z"]),
        ("a $(b `c`)", ["a", "b", "c"]),
        ("./cat x; /usr/bin/env y", ["cat", "env"]),
        ("f() { g; }", ["g"]),
    ],
)
def test_every_nested_command_is_seen_in_source_order(source, names):
    assert _names(source) == names


def test_a_damaged_command_says_so():
    commands = _commands("a |")
    assert commands[0].has_error is False
    assert commands[-1].has_error is True


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("a | b |& c", [(True, ["a", "b", "c"])]),
        ("a | { b; }", [(False, ["a"])]),
        ("x | A=1", [(False, ["x"])]),
        ("a; b", []),
        ("a $(b | c)", [(True, ["b", "c"])]),
    ],
)
def test_a_pipeline_is_complete_when_every_stage_is_a_command(source, expected):
    pipelines = list(iter_pipelines(parse_shell_program(source)))
    seen = [(p.complete, [command_basename(c) for c in p.commands]) for p in pipelines]
    assert seen == expected


def test_a_damaged_pipeline_says_so():
    (pipeline,) = iter_pipelines(parse_shell_program("a |"))
    assert pipeline.has_error is True


def test_the_views_compare_by_text_and_not_by_node():
    assert _commands("rm -f x") == _commands("rm -f x")
    assert _commands("rm -f x") != _commands("rm -f y")
    word: ShellWord = _commands("rm x")[0].words[0]
    assert "node=" not in repr(word)


def test_the_program_keeps_text_bytes_and_parse_result():
    program = parse_shell_program("echo ñ")
    assert program.source == "echo ñ"
    assert program.source_bytes == "echo ñ".encode()
    assert program.parse_result.has_error is False


@pytest.mark.parametrize(
    ("word", "expected"),
    [("a=b=c", ("a", "b=c")), ("=b", None), ("a=*", None), ("a", None)],
)
def test_a_key_value_word_splits_at_its_first_sign(word, expected):
    assert split_key_value_word(_commands(f"run {word}")[0].words[0]) == expected


# ------------------------------------------------------------------------ risk
def test_the_levels_and_their_text():
    assert [(r.name, r.value, str(r), f"{r}") for r in SecurityRisk] == [
        (n, n, n, n) for n in ("UNKNOWN", "LOW", "MEDIUM", "HIGH")
    ]
    texts = [risk.description for risk in SecurityRisk]
    assert all(texts) and len(set(texts)) == 4


def test_max_min_and_sorted_follow_the_scale():
    low, medium, high = SecurityRisk.LOW, SecurityRisk.MEDIUM, SecurityRisk.HIGH
    assert max([low, high, medium]) is high
    assert min([high, low, medium]) is low
    assert sorted([high, low, medium]) == [low, medium, high]
    assert low <= low and low >= low and not low < low and not low > low


def test_unknown_equals_itself_and_hashes_like_its_text():
    assert SecurityRisk.UNKNOWN == SecurityRisk.UNKNOWN
    assert hash(SecurityRisk.HIGH) == hash("HIGH") and SecurityRisk.HIGH == "HIGH"


def test_the_policies_are_plain_models():
    assert ConfirmRisky().model_dump() == {
        "threshold": SecurityRisk.HIGH,
        "confirm_unknown": True,
    }
    assert AlwaysConfirm().model_dump() == NeverConfirm().model_dump() == {}
    assert ConfirmRisky.model_validate({"threshold": "LOW"}).threshold == "LOW"
    for policy in (AlwaysConfirm, NeverConfirm, ConfirmRisky):
        assert issubclass(policy, ConfirmationPolicyBase)
        assert policy().should_confirm() is (policy is not NeverConfirm)


def test_an_unknown_threshold_is_refused_with_its_reason():
    with pytest.raises(ValidationError, match="UNKNOWN"):
        ConfirmRisky(threshold=SecurityRisk.UNKNOWN)


# ---------------------------------------------- words written after redirections
@pytest.mark.parametrize(
    ("source", "words"),
    [
        ("rm x >log -rf", ["x", "-rf"]),
        ("rm 2>&1 -rf /", ["-rf", "/"]),
        ("rm >a -r >b -f /", ["-r", "-f", "/"]),
        ("rm >&- -rf", ["-rf"]),
        ("rm <<EOF -rf /\nbody\nEOF", ["-rf", "/"]),
        ("rm <<EOF >log -rf\nbody\nEOF", ["-rf"]),
        ("a && rm >log -rf", ["-rf"]),
        ("a | rm >log -rf", ["-rf"]),
        ("! rm >log -rf", ["-rf"]),
        ("echo $(rm >log -rf)", ["-rf"]),
        ("rm > -rf", []),
    ],
)
def test_a_redirection_takes_one_word_and_the_rest_stay_with_the_command(
    source: str, words: list[str]
):
    (command,) = [c for c in _commands(source) if command_basename(c) == "rm"]
    assert [word.text for word in command.words] == words


def test_a_stage_keeps_the_words_behind_its_redirection():
    (pipeline,) = iter_pipelines(parse_shell_program("a >f b | c >g d"))
    assert pipeline.complete is True
    assert [[w.text for w in c.words] for c in pipeline.commands] == [["b"], ["d"]]


def test_a_pipeline_hanging_from_a_heredoc_is_not_whole():
    (pipeline,) = iter_pipelines(parse_shell_program("cat <<EOF | sh\nx\nEOF"))
    assert [command_basename(c) for c in pipeline.commands] == ["sh"]
    assert pipeline.complete is False
