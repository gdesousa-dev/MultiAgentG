"""Which variables the user started `mag` with, told from the ones `mag` added."""

import pytest

from multiagentg.infrastructure.launch_environment import (
    ADDED,
    given_by_the_user,
    recording,
)


def test_what_a_block_adds_or_fills_is_not_the_users():
    environ = {"MINE": "1", "EMPTY": ""}
    with recording(environ):
        environ["LOADED"] = "secret-value"
        environ["EMPTY"] = "filled"
        environ["MINE"] = "1"
    assert given_by_the_user("MINE", environ)
    assert not given_by_the_user("LOADED", environ)
    assert not given_by_the_user("EMPTY", environ)
    assert not given_by_the_user("ABSENT", environ)
    assert environ[ADDED] == "EMPTY,LOADED"


def test_a_process_that_inherits_the_variables_inherits_the_difference():
    """The replacement server finds the keys already there and changes nothing."""
    environ = {"MINE": "1"}
    with recording(environ):
        environ["LOADED"] = "x"
    child = dict(environ)
    with recording(child):
        child["LATER"] = "y"
    assert given_by_the_user("MINE", child)
    assert not given_by_the_user("LOADED", child)
    assert not given_by_the_user("LATER", child)


def test_a_block_that_adds_nothing_leaves_nothing():
    environ = {"MINE": "1"}
    with recording(environ):
        pass
    assert environ == {"MINE": "1"}


def test_a_block_that_fails_still_notes_what_it_added():
    environ: dict[str, str] = {}
    with pytest.raises(RuntimeError), recording(environ):
        environ["LOADED"] = "x"
        raise RuntimeError
    assert not given_by_the_user("LOADED", environ)
