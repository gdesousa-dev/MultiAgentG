"""La CI audita las dependencias y no hay robot que mande correos.

Decisión del dueño (2026-10-01): sin Dependabot; un job `dependencias` de la CI
pasa `pip-audit` y `npm audit` y falla si queda un aviso sin aceptar con motivo.
Es la séptima puerta. Aquí se prueba el script sin red (con informes de la
forma real de cada herramienta) y el workflow.
"""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "auditar_dependencias.py"
WORKFLOW = RAIZ / ".github" / "workflows" / "tests.yml"


def _modulo():
    spec = importlib.util.spec_from_file_location("auditar_bajo_prueba", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["auditar_bajo_prueba"] = modulo
    spec.loader.exec_module(modulo)
    return modulo


PIP_AUDIT = {
    "dependencies": [
        {"name": "anyio", "version": "4.0.0", "vulns": []},
        {
            "name": "click",
            "version": "8.3.1",
            "vulns": [
                {
                    "id": "PYSEC-2026-2132",
                    "fix_versions": ["8.3.3"],
                    "aliases": ["GHSA-47fr-3ffg-hgmw", "CVE-2026-7246"],
                    "description": "command injection in click.edit()",
                },
                # pip-audit repite a veces el mismo id: cuenta una vez.
                {"id": "PYSEC-2026-2132", "aliases": [], "description": "x"},
            ],
        },
    ],
    "fixes": [],
}

NPM_AUDIT = {
    "auditReportVersion": 2,
    "vulnerabilities": {
        "axios": {
            "name": "axios",
            "severity": "high",
            "via": [
                {
                    "source": 1,
                    "name": "axios",
                    "title": "Prototype pollution",
                    "url": "https://github.com/advisories/GHSA-vh66-26gq-q6x8",
                    "severity": "moderate",
                    "range": ">=1.7.0 <1.20.0",
                }
            ],
        },
        # Vulnerable solo por depender de qs: el aviso es el de qs.
        "express": {"name": "express", "severity": "moderate", "via": ["qs"]},
        "qs": {
            "name": "qs",
            "severity": "moderate",
            "via": [
                {
                    "name": "qs",
                    "title": "qs prototype pollution",
                    "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc",
                    "severity": "moderate",
                    "range": "<6.15.4",
                }
            ],
        },
    },
    "metadata": {},
}


def test_lee_los_avisos_de_pip_audit_sin_repetir_ids():
    avisos = _modulo().avisos_python(PIP_AUDIT)
    assert [(a.paquete, a.ids[0]) for a in avisos] == [("click", "PYSEC-2026-2132")]
    assert "GHSA-47fr-3ffg-hgmw" in avisos[0].ids


def test_lee_los_avisos_de_npm_audit_uno_por_advisory_de_origen():
    avisos = _modulo().avisos_npm(NPM_AUDIT)
    assert sorted((a.paquete, a.ids[0]) for a in avisos) == [
        ("axios", "GHSA-vh66-26gq-q6x8"),
        ("qs", "GHSA-aaaa-bbbb-cccc"),
    ]


def test_el_aviso_de_npm_etiqueta_el_rango_en_lugar_de_darlo_por_version():
    avisos = {aviso.paquete: aviso for aviso in _modulo().avisos_npm(NPM_AUDIT)}

    axios = avisos["axios"].texto()
    assert axios == (
        "npm axios rango vulnerable >=1.7.0 <1.20.0: "
        "GHSA-vh66-26gq-q6x8 [moderate] Prototype pollution"
    )
    assert not axios.startswith("npm axios >=1.7.0 <1.20.0:")
    assert "rango vulnerable <6.15.4" in avisos["qs"].texto()


def test_el_aviso_de_npm_sin_rango_no_inventa_una_version():
    informe = {
        "vulnerabilities": {
            "axios": {
                "via": [
                    {
                        "name": "axios",
                        "title": "Prototype pollution",
                        "url": "https://github.com/advisories/GHSA-vh66-26gq-q6x8",
                        "severity": "moderate",
                    }
                ]
            }
        }
    }

    [aviso] = _modulo().avisos_npm(informe)
    assert aviso.texto() == (
        "npm axios: GHSA-vh66-26gq-q6x8 [moderate] Prototype pollution"
    )


def test_el_aviso_de_python_conserva_su_version_instalada():
    [aviso] = _modulo().avisos_python(PIP_AUDIT)
    assert aviso.texto() == (
        "python click 8.3.1: PYSEC-2026-2132, GHSA-47fr-3ffg-hgmw, "
        "CVE-2026-7246 command injection in click.edit()"
    )


def test_una_excepcion_cubre_el_aviso_por_su_id_o_por_un_alias(tmp_path):
    modulo = _modulo()
    excepciones = tmp_path / "excepciones.toml"
    excepciones.write_text(
        '[[excepcion]]\nid = "CVE-2026-7246"\npaquete = "click"\n'
        'motivo = "mag no usa click.edit()"\n',
        encoding="utf-8",
    )
    aceptados = modulo.cargar_excepciones(excepciones)
    avisos = modulo.avisos_python(PIP_AUDIT) + modulo.avisos_npm(NPM_AUDIT)
    assert sorted(a.paquete for a in modulo.pendientes(avisos, aceptados)) == [
        "axios",
        "qs",
    ]


def test_una_excepcion_sin_motivo_no_vale(tmp_path):
    excepciones = tmp_path / "excepciones.toml"
    excepciones.write_text(
        '[[excepcion]]\nid = "CVE-2026-7246"\nmotivo = " "\n', encoding="utf-8"
    )
    with pytest.raises(ValueError, match="sin motivo"):
        _modulo().cargar_excepciones(excepciones)


def test_las_excepciones_del_repo_llevan_todas_motivo():
    _modulo().cargar_excepciones()


def test_no_hay_dependabot_que_mande_correos():
    """Decisión del dueño: avisa la CI, no un robot de PR y correos."""
    assert not (RAIZ / ".github" / "dependabot.yml").exists()
    assert not (RAIZ / ".github" / "dependabot.yaml").exists()


def _job():
    flujo = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return flujo["jobs"]["dependencias"]


def test_la_ci_tiene_el_job_de_auditoria():
    job = _job()
    assert job["runs-on"] == "windows-latest"
    assert "head.repo.full_name == github.repository" in job["if"]
    assert job["permissions"] == {"contents": "read"}
    pasos = job["steps"]
    checkout = next(
        p for p in pasos if p.get("uses", "").startswith("actions/checkout@")
    )
    assert checkout["with"]["persist-credentials"] is False
    nodo = next(p for p in pasos if p.get("uses", "").startswith("actions/setup-node@"))
    assert nodo["with"]["node-version"] == "24.14.1"
    ordenes = " ".join(str(p.get("run", "")) for p in pasos)
    assert "scripts/auditar_dependencias.py" in ordenes


def test_la_cabecera_del_workflow_cuenta_siete_puertas():
    cabecera = WORKFLOW.read_text(encoding="utf-8").split("\nname:", 1)[0]
    assert "Seven gates" in cabecera
    assert "dependencias" in cabecera


def test_the_rust_lock_gives_its_registry_crates(tmp_path):
    lock = tmp_path / "Cargo.lock"
    lock.write_text(
        'version = 4\n[[package]]\nname = "app"\nversion = "1.0.0"\n'
        '[[package]]\nname = "glib"\nversion = "0.18.5"\n'
        'source = "registry+https://github.com/rust-lang/crates.io-index"\n',
        encoding="utf-8",
    )

    assert _modulo().cargo_packages(lock) == [("glib", "0.18.5")]


def test_a_rust_lock_without_a_registry_crate_is_not_audited(tmp_path):
    lock = tmp_path / "Cargo.lock"
    lock.write_text("version = 4\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match=r"Cargo\.lock"):
        _modulo().cargo_packages(lock)


def test_rust_advisories_follow_pages_carry_aliases_and_skip_withdrawn():
    asked = []

    def ask(path, body=None):
        asked.append(path)
        if path == "querybatch":
            assert body is not None
            answers = []
            for query in body["queries"]:
                if query["package"] != {"name": "glib", "ecosystem": "crates.io"}:
                    answers.append({})
                elif "page_token" not in query:
                    answers.append(
                        {"vulns": [{"id": "RUSTSEC-1"}], "next_page_token": "more"}
                    )
                else:
                    answers.append({"vulns": [{"id": "RUSTSEC-2"}]})
            return {"results": answers}
        if path == "vulns/RUSTSEC-1":
            return {"id": "RUSTSEC-1", "aliases": ["GHSA-x"], "summary": "unsound"}
        return {"id": "RUSTSEC-2", "withdrawn": "2026-01-01T00:00:00Z"}

    found = _modulo().cargo_advisories([("glib", "0.18.5"), ("serde", "1.0.0")], ask)

    assert [(a.ecosistema, a.paquete, a.version, a.ids) for a in found] == [
        ("rust", "glib", "0.18.5", ("RUSTSEC-1", "GHSA-x"))
    ]
    assert asked.count("querybatch") == 2


@pytest.mark.parametrize(("accepted", "code"), [(set(), 1), ({"GHSA-x"}, 0)])
def test_a_vulnerable_crate_fails_the_audit(monkeypatch, capsys, accepted, code):
    modulo = _modulo()

    def ask(path, body=None):
        if path != "querybatch":
            return {"id": "RUSTSEC-1", "aliases": ["GHSA-x"], "summary": "unsound"}
        assert body is not None
        others = [{} for _ in body["queries"][1:]]
        return {"results": [{"vulns": [{"id": "RUSTSEC-1"}]}, *others]}

    monkeypatch.setattr(modulo, "auditar_python", lambda carpeta: [])
    monkeypatch.setattr(modulo, "auditar_npm", lambda: [])
    monkeypatch.setattr(modulo, "osv", ask)
    monkeypatch.setattr(modulo, "cargar_excepciones", lambda: accepted)

    assert modulo.main() == code
    assert ("::error::rust " in capsys.readouterr().out) is (code == 1)


def test_both_npm_locks_are_audited(monkeypatch):
    modulo = _modulo()
    audited = []

    def run(command, *, cwd, **options):
        audited.append(cwd.name)
        return SimpleNamespace(stdout='{"vulnerabilities": {}}', stderr="")

    monkeypatch.setattr(modulo.subprocess, "run", run)

    assert modulo.auditar_npm() == []
    assert audited == ["agent-canvas", "desktop-tauri"]
    assert (modulo.DESKTOP / "package-lock.json").is_file()
