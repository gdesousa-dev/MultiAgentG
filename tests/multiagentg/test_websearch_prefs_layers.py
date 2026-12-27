"""Where the web search knobs live: the section's two files, read per key (B-41).

The four knobs of `domain.websearch.WebsearchPolicy` are the product's own
configuration, so they are read from where the product declares them: the
`websearch` section of `prefs.toml`, the state folder's first and a project's
`.mag/prefs.toml` over it (P-120), which only tightens it. Those are the
same two reads, with the same precedence, that `[presupuesto]` (B-34) is read
with, through `presupuesto.section_in_force`: one reader for both sections, no
second configuration store.

What is deliberately NOT here: `mag_api.leer_prefs` is not the reader, and that
is the point. That function projects only the sections `PREFS_DEFECTO`
announces, and `websearch` is not one of them, so nothing the user writes by
hand in the file the product points him at would ever come back from it.
`PREFS_DEFECTO` is a compared contract (P-118), so the section is read from its
two files instead of being announced in it. The first test keeps the
measurement of that cause next to the behaviour it fixes.

A preference nobody declared does not exist: each test seeds a state folder
through `MULTIAGENTG_HOME` and nothing else, and the defaults are the ones the
search route already applied. The provider seeded is the one the product
actually has (`tavily`): a name the registry does not have is another test's
subject, in `test_web_search.py`.
"""

import logging
from pathlib import Path

from multiagentg.domain.websearch import WebsearchPolicy
from multiagentg.infrastructure.agent_server import presupuesto, websearch_route
from multiagentg.infrastructure.agent_server.mag_api import CARPETA_MAG

#: What a fully seeded section says: every knob of the four, written by hand in
#: the state folder's `prefs.toml`.
SEMBRADA = (
    "[websearch]\n"
    "enabled = false\n"
    'provider = "tavily"\n'
    "max_per_minute = 3\n"
    "cost_per_query = 0.004\n"
)

_REGISTRO = "multiagentg.agent_server"


def _sembrar(carpeta: Path, texto: str) -> None:
    """A `prefs.toml` written by hand in `carpeta`, exactly as a user would."""
    (carpeta / "prefs.toml").write_text(texto, encoding="utf-8")


def _capa(proyecto: Path, texto: str) -> Path:
    """The project's own layer, `.mag/prefs.toml` next to its working tree."""
    carpeta = proyecto / CARPETA_MAG
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "prefs.toml").write_text(texto, encoding="utf-8")
    return proyecto


def _avisos(caplog) -> list[str]:
    return [registro.getMessage() for registro in caplog.records]


# --- The defect: the section the product's own reader does not project --------


def test_what_the_prefs_reader_does_not_project_the_route_reads(
    tmp_path, monkeypatch
) -> None:
    """The measured cause, kept beside the behaviour it explains.

    `leer_prefs` projects only the sections `PREFS_DEFECTO` announces, so
    `websearch` is not among the ones it comes back with —and the route reads
    the section from its file all the same.
    """
    from multiagentg.infrastructure.agent_server import mag_api

    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(tmp_path, SEMBRADA)
    assert "websearch" not in mag_api.leer_prefs()
    assert websearch_route.politica_de_busqueda() == WebsearchPolicy(
        enabled=False, provider="tavily", max_per_minute=3, cost_per_query=0.004
    )


def test_the_state_section_seeds_every_knob(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(tmp_path, SEMBRADA)
    politica = websearch_route.politica_de_busqueda()
    assert politica.enabled is False
    assert politica.provider == "tavily"
    assert politica.max_per_minute == 3
    assert politica.cost_per_query == 0.004


def test_the_project_layer_tightens_key_by_key(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(tmp_path, SEMBRADA)
    proyecto = _capa(
        tmp_path / "proyecto", "[websearch]\nenabled = true\ncost_per_query = 0.01\n"
    )
    politica = websearch_route.politica_de_busqueda(str(proyecto))
    # The user switched it off, so it stays off; a higher price counts more...
    assert politica.enabled is False
    assert politica.cost_per_query == 0.01
    # ...and everything it does not name keeps the value of the state folder.
    assert politica.provider == "tavily"
    assert politica.max_per_minute == 3


def test_an_absent_price_stays_absent(tmp_path, monkeypatch) -> None:
    """Absent means absent: a price nobody wrote is not a price of zero."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(tmp_path, '[websearch]\nprovider = "tavily"\n')
    politica = websearch_route.politica_de_busqueda()
    assert politica.cost_per_query is None
    assert politica.payload()["cost_per_query"] is None


def test_without_a_section_the_defaults_are_in_force(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(tmp_path, '[agent]\nmode = "build"\npermission = "preguntar"\n')
    assert websearch_route.politica_de_busqueda() == WebsearchPolicy()


# --- What cannot be read leaves the defaults, and says so ---------------------


def test_a_corrupt_file_leaves_the_defaults_in_force(
    tmp_path, monkeypatch, caplog
) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(tmp_path, "[websearch\nenabled = false\n")
    with caplog.at_level(logging.WARNING, logger=_REGISTRO):
        assert websearch_route.politica_de_busqueda() == WebsearchPolicy()
    # The log names the file that gave up its keys: a policy that cannot be read
    # is not a reason to stop searching, but it is said.
    assert any("corrupt" in aviso for aviso in _avisos(caplog))


def test_a_key_that_is_not_a_knob_leaves_the_defaults(
    tmp_path, monkeypatch, caplog
) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(tmp_path, '[websearch]\nenabled = "off"\n')
    with caplog.at_level(logging.WARNING, logger=_REGISTRO):
        assert websearch_route.politica_de_busqueda() == WebsearchPolicy()
    avisos = _avisos(caplog)
    assert any("websearch invalid" in aviso for aviso in avisos)
    # The reason names the key, so a hand-edited file says which line is wrong.
    assert any("websearch.enabled" in aviso for aviso in avisos)


def test_a_section_that_is_not_a_table_leaves_the_defaults(
    tmp_path, monkeypatch, caplog
) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(tmp_path, 'websearch = "off"\n')
    with caplog.at_level(logging.WARNING, logger=_REGISTRO):
        assert websearch_route.politica_de_busqueda() == WebsearchPolicy()
    assert any("is not a table" in aviso for aviso in _avisos(caplog))


# --- One reader for both sections, and no third copy --------------------------


def test_one_reader_serves_the_two_sections_of_the_same_file(
    tmp_path, monkeypatch
) -> None:
    """`[websearch]` and `[presupuesto]` are read by the same two reads.

    The budget's reader is the precedent this one follows; a section nobody
    reads through it would be a second place where the precedence is decided.
    """
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    _sembrar(
        tmp_path,
        SEMBRADA + "\n[presupuesto]\nmonthly_workspace = 25.0\n",
    )
    proyecto = _capa(tmp_path / "proyecto", '[websearch]\nprovider = "tavily"\n')
    assert presupuesto.section_in_force("websearch", str(proyecto)) == {
        "enabled": False,
        "provider": "tavily",
        "max_per_minute": 3,
        "cost_per_query": 0.004,
    }
    assert presupuesto.section_in_force("presupuesto", str(proyecto)) == {
        "monthly_workspace": 25.0
    }
    # And a section that is not declared in either file is not invented.
    assert presupuesto.section_in_force("imagegen", str(proyecto)) == {}
