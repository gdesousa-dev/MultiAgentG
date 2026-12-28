"""`mag run --tools` and `mag tui --tools` only narrow the default set."""

import io

import pytest

from multiagentg.domain import tool_set
from multiagentg.infrastructure.agent_server import headless, tool_set_mount
from multiagentg.infrastructure.agent_server.tui_client import ClienteTui
from multiagentg.presentation import cli


def test_a_run_keeps_what_the_flag_names() -> None:
    chosen = headless._chosen_tools("grep, terminal")

    kept = headless._narrowed(tool_set.DEFAULT, chosen)

    assert kept == ("terminal", "grep")


@pytest.mark.parametrize("text", ["apply_patch", "terminal,nope", ","])
def test_an_unknown_name_is_refused(text: str) -> None:
    with pytest.raises(headless.HeadlessNotReady, match="unknown tool"):
        headless._chosen_tools(text)


def test_a_flag_outside_the_declared_tools_is_refused() -> None:
    with pytest.raises(headless.HeadlessNotReady, match="no tool"):
        headless._narrowed(("terminal",), ("grep",))


def test_the_terminal_interface_sends_its_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[dict] = []
    client = ClienteTui("http://127.0.0.1:8765", "token")
    client.tools = ("terminal", "grep")
    monkeypatch.setattr(client, "_get", lambda path: {"active_agent_profile_id": "p"})
    monkeypatch.setattr(
        client, "_arrancar", lambda path, body: sent.append(body) or {"id": "c"}
    )

    client.crear(".")

    assert sent[0]["tags"] == {tool_set_mount.TAG: "terminal,grep"}


def test_mag_tui_refuses_an_unknown_tool_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MAG_AUTH_TOKEN", "token")
    out = io.StringIO()
    args = cli.build_parser().parse_args(["tui", "--tools", "nope"])

    assert cli._run_tui(args, out) == 1
    assert "unknown tool" in out.getvalue()


def test_an_agent_left_with_other_tools_is_not_refused(tmp_path) -> None:
    built = tool_set_mount.tools_for_conversation(
        ["subagent", "file_editor"], str(tmp_path), None, ("terminal", "subagent")
    )

    assert built == ["subagent"]


def test_a_flag_that_leaves_only_other_tools_is_refused(tmp_path) -> None:
    with pytest.raises(tool_set_mount.NoToolLeft):
        tool_set_mount.tools_for_conversation(
            ["subagent", "file_editor"],
            str(tmp_path),
            {tool_set_mount.TAG: "grep"},
            (),
        )
