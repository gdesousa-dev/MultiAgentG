"""The default profile stores live where `OH_PERSISTENCE_DIR` says when they are
built, not where it said when their module was imported: `mag server` sets it to
its state folder, and `mag uninstall --purge` removes only that folder."""

import importlib


def test_default_stores_follow_the_state_folder_set_after_import(tmp_path, monkeypatch):
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / "home"))
    # `openhands.sdk.agent` first: the stores cannot open the import chain.
    importlib.import_module("openhands.sdk.agent")
    llm = importlib.import_module("openhands.sdk.llm.llm_profile_store")
    links = importlib.import_module("openhands.sdk.llm.provider_connection_store")
    agents = importlib.import_module("openhands.sdk.profiles.agent_profile_store")
    state = tmp_path / "state"
    monkeypatch.setenv("OH_PERSISTENCE_DIR", str(state))

    folders = [
        llm.LLMProfileStore().base_dir,
        links.ProviderConnectionStore().base_dir,
        agents.AgentProfileStore().base_dir,
    ]

    assert folders == [
        state / "profiles",
        state / "provider-connections",
        state / "agent-profiles",
    ]
    assert not (tmp_path / "home" / ".openhands").exists()
