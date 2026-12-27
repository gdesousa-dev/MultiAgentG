"""Ordered plugin selection (spec 033): one grammar, one matcher, layered controls."""

import dataclasses

import pytest

from multiagentg.domain.plugin_selection import (
    Control,
    SelectionDecision,
    is_plugin_id,
    matches,
    parse_control,
    select,
)


def _controls(*texts: str) -> list[Control]:
    return [parse_control(text, origin="state") for text in texts]


@pytest.mark.parametrize(
    "text", ["a", "0", "team.estado", "a..b", "a.", "a_b-c", "a" * 64]
)
def test_an_id_is_accepted(text):
    assert is_plugin_id(text)


@pytest.mark.parametrize(
    "text", ["", "a" * 65, ".a", "_a", "-a", "A", "ñ", "a b", "a\n", "a/b", "a*", "*"]
)
def test_what_is_not_an_id(text):
    assert not is_plugin_id(text)


@pytest.mark.parametrize(
    "text",
    ["a", "*", "team.*", "-a", "-*", "-team.*", "a..b", "a.", "a" * 63 + ".*"],
)
def test_a_control_keeps_its_text_pattern_and_sign(text):
    control = parse_control(text, origin="project")
    assert control.text == text and control.origin == "project"
    assert control.disabled == text.startswith("-")
    assert control.pattern == text.removeprefix("-")


@pytest.mark.parametrize(
    "text",
    [
        *["", " ", "-", "--a", "- a", " a", "a ", "a\t", "A", "ñ", "a/b", "{a}"],
        *["a b", "**", "*.", "*.*", ".*", "a*", "a.*b", "a" * 65, "a" * 64 + ".*"],
        *[1, None, ["a"]],
    ],
)
def test_a_malformed_control_is_refused_without_repeating_it(text):
    with pytest.raises(ValueError) as refusal:
        parse_control(text, origin="state")
    if isinstance(text, str) and len(text) > 3:
        assert text not in str(refusal.value)


@pytest.mark.parametrize(
    ("pattern", "names"),
    [
        ("team", {"team"}),
        ("team.*", {"team.x", "team."}),
        ("*", {"team", "team.x", "team.", "teamwork"}),
    ],
)
def test_matching_is_exact_prefix_or_all(pattern, names):
    every = ("team", "team.x", "team.", "teamwork")
    assert {name for name in every if matches(pattern, name)} == names


def test_the_last_matching_control_decides_and_the_default_stays_without_one():
    controls = _controls("-*", "team.x")
    assert select("team.x", controls, default_enabled=True).deciding is controls[1]
    assert select("other", controls, default_enabled=True) == SelectionDecision(
        False, controls[0]
    )
    for default in (True, False):
        assert select("a", _controls("-b"), default_enabled=default) == (
            SelectionDecision(default, None)
        )


def test_repeated_entries_and_a_generator_consumed_per_call():
    controls = _controls("a", "-a", "-a", "a", "-b")
    assert select("a", iter(controls), default_enabled=False).enabled
    assert not select("b", iter(controls), default_enabled=True).enabled
    assert controls == _controls("a", "-a", "-a", "a", "-b")


def test_control_and_decision_are_frozen_and_slotted():
    for kind, fields in (
        (Control, ["text", "pattern", "disabled", "origin"]),
        (SelectionDecision, ["enabled", "deciding"]),
    ):
        assert [f.name for f in dataclasses.fields(kind)] == fields
        assert "__slots__" in vars(kind)
    with pytest.raises(dataclasses.FrozenInstanceError):
        _controls("a")[0].__setattr__("origin", "system")
