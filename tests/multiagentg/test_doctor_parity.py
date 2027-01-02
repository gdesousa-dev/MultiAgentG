"""`mag doctor` also checks brains, prefs, hooks, MCP servers and skills.

Parity row 101: the self-check looked only at the environment and never at
the configuration the product actually runs with, nor proposed anything to
fix. Each new check reports names and counts, never a secret value, and a
missing optional configuration is a warning or a skip, never a failure: a
fresh install must still pass `mag doctor`.
"""

from pathlib import Path

from multiagentg.infrastructure import doctor

BRAINS_OK = (
    'default_profile = "local"\n'
    "[[profiles]]\n"
    'name = "local"\n'
    'kind = "local"\n'
    'base_url = "http://127.0.0.1:11434/v1"\n'
    'model = "modelo"\n'
    'band = "A"\n'
    'api_key_env = ""\n'
)


def test_brains_missing_warns_and_does_not_fail(tmp_path: Path) -> None:
    result = doctor.check_brains(tmp_path)
    assert result.status is doctor.Status.WARN
    assert result.hint


def test_brains_valid_reports_profiles_without_secrets(tmp_path: Path) -> None:
    (tmp_path / "brains.toml").write_text(BRAINS_OK, encoding="utf-8")
    result = doctor.check_brains(tmp_path)
    assert result.status is doctor.Status.OK
    assert "local" in result.detail


def test_brains_invalid_fails_with_a_hint(tmp_path: Path) -> None:
    (tmp_path / "brains.toml").write_text(
        'default_profile = "nope"\n[[profiles]]\nname = "a"\n', encoding="utf-8"
    )
    result = doctor.check_brains(tmp_path)
    assert result.status is doctor.Status.FAIL
    assert "brains.toml" in result.hint


def test_prefs_absent_skips_and_valid_passes(tmp_path: Path) -> None:
    assert doctor.check_prefs(tmp_path).status is doctor.Status.SKIP
    (tmp_path / "prefs.toml").write_text(
        '[agent]\nmode = "build"\npermission = "automatico"\n', encoding="utf-8"
    )
    assert doctor.check_prefs(tmp_path).status is doctor.Status.OK


def test_prefs_outside_the_schema_fails(tmp_path: Path) -> None:
    (tmp_path / "prefs.toml").write_text('[agent]\nmode = "bogus"\n', encoding="utf-8")
    result = doctor.check_prefs(tmp_path)
    assert result.status is doctor.Status.FAIL
    assert "prefs.toml" in result.hint


def test_hooks_modes_are_checked(tmp_path: Path) -> None:
    assert doctor.check_hooks(tmp_path).status is doctor.Status.SKIP
    (tmp_path / "hooks.toml").write_text('pre_tool = "ask"\n', encoding="utf-8")
    ok = doctor.check_hooks(tmp_path)
    assert ok.status is doctor.Status.OK
    assert "pre_tool" in ok.detail
    (tmp_path / "hooks.toml").write_text('pre_tool = "bogus"\n', encoding="utf-8")
    assert doctor.check_hooks(tmp_path).status is doctor.Status.FAIL
    (tmp_path / "hooks.toml").write_text('bogus = "allow"\n', encoding="utf-8")
    assert doctor.check_hooks(tmp_path).status is doctor.Status.FAIL


def test_mcp_names_the_servers_without_their_secrets(tmp_path: Path) -> None:
    assert doctor.check_mcp(tmp_path).status is doctor.Status.SKIP
    agente = tmp_path / "agente"
    agente.mkdir()
    (agente / "settings.json").write_text(
        '{"agent_settings": {"mcp_config": {"srv": {"token": "SENTINEL-SECRET"}}}}',
        encoding="utf-8",
    )
    result = doctor.check_mcp(tmp_path)
    assert result.status is doctor.Status.OK
    assert "srv" in result.detail
    assert "SENTINEL-SECRET" not in result.detail + result.hint


def test_skills_counts_user_and_project_skills(tmp_path: Path) -> None:
    home = tmp_path / "home"
    project = tmp_path / "project"
    user_skill = home / ".agents" / "skills" / "uno"
    project_skill = project / ".agents" / "skills" / "dos"
    for skill in (user_skill, project_skill):
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("# una skill\n", encoding="utf-8")
    result = doctor.check_skills(project, home)
    assert result.status is doctor.Status.OK
    assert "2" in result.detail
    assert doctor.check_skills(tmp_path / "otro", tmp_path / "nadie").status is (
        doctor.Status.SKIP
    )
