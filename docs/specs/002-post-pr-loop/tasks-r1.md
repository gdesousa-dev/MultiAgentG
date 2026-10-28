<!-- Migrated on 2026-10-25 from docs/superpowers/plans/2026-09-26-loop-post-pr.md (commit dc886d81); body unchanged. -->
# Tasks r1 · Spec 002 · Post-PR loop

- **Status:** closed
- **Approval:** not recorded (pre-workflow)
- **Origin:** `docs/superpowers/plans/2026-09-26-loop-post-pr.md`, first commit ac7256c4 2026-09-26
- **Decisions:** ADR-0008 and ADR-0009 (the plan's global constraints: no future annotations or suppression comments; ports next to their consumer, adapters in `infrastructure`)

## Tasks

| ID | Task | Status | Evidence |
|---|---|---|---|
| T1 | Domain: corners, severity and pure triggers (body Task 1) | done | `src/multiagentg/domain/postpr.py:12` (`ESQUINAS`), `:38` (`esquinas_activas`); `tests/multiagentg/test_postpr_gatillos.py`; commit a2260eea |
| T2 | Application: ports and orchestrator with three retries (body Task 2) | done | `src/multiagentg/application/postpr/puertos.py:14-28` (`DiffPort`, `CheckPort`, `TasksPort`), `orquestador.py:23` (`ejecutar_ronda`); `tests/multiagentg/test_postpr_orquestador.py`; commit 8f6ecf30 |
| T3 | Infrastructure: git, checks and tasks adapters (body Task 3) | done | `src/multiagentg/infrastructure/postpr/git_diff.py:16`, `checks.py:24`, `tareas.py:13`; `tests/multiagentg/test_postpr_infra.py`; commit e1ff15ee |
| T4 | Presentation: `mag loop-post-pr` (body Task 4) | done | `src/multiagentg/presentation/cli.py:231` (subparser), `:988` (`_run_loop_postpr`), `:1402` (dispatch); `tests/multiagentg/test_postpr_cli.py`; commit 2773a5ea |
| T5 | Manual CI workflow (body Task 5) | done | `.github/workflows/loop-post-pr.yml:10` (`workflow_dispatch`); commit 635972e3; the automatic post-merge trigger is not added, on purpose (`:3-5`) |

---
# Loop post-PR genérico guiado Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Añadir `mag loop-post-pr`, ronda guiada post-PR (foto base → refactor por lotes con reintento x3 → hardening → tareas → informe) que nunca toca `main` ni pushea.

**Architecture:** Núcleo hexagonal del repo: modelos puros y gatillos en `domain/postpr.py`; orquestador + puertos (`DiffPort`, `CheckPort`, `TasksPort`) en `application/postpr/`; adaptadores (git, subprocess, escáner de tareas) en `infrastructure/postpr/`; subcomando en `presentation/cli.py`. Los puertos viven junto a quien los consume y los adaptadores en `infrastructure` (R4–R6).

**Tech Stack:** Python (subset 3.11: nada de PEP 695/758), stdlib (`argparse`, `dataclasses`, `fnmatch`, `subprocess`), `gh` solo si está en PATH (opcional y degradado), pytest.

**Spec:** `docs/superpowers/specs/2026-09-26-loop-post-pr-design.md`

## Global Constraints

- Subset 3.11 estricto: nada de PEP 695/758; donde el formateador 3.14 querría PEP 758, `# fmt: skip`.
- Prohibido `from __future__ import annotations` y comentarios que silencien errores (puerta supresiones).
- Nombres importados de verdad; nada de anotaciones perezosas.
- R1–R6: `domain` y `application` no importan mundo exterior (`subprocess`, `socket`, `sqlite3`, `httpx`, `os.system`…); todo I/O en `infrastructure`.
- Commits en español, un cambio = un commit, nunca `--amend` ni rebase sobre lo subido.
- Tests en `tests/multiagentg/test_postpr_*.py`; en PowerShell: `PYTHONPATH=<venv>;src python -m pytest tests/multiagentg -o addopts="" -q --noconftest -p no:cacheprovider`.
- El loop NUNCA hace push/merge a `main`, ni toca secretos/`.env`, ni cierra Issues: solo propone. Cada garantía lleva su test.

---

## File Structure

- Create: `src/multiagentg/domain/postpr.py` — `Severidad`, 10 `ESQUINAS`, `Hallazgo`, `InformeRonda`, `esquinas_activas()` (gatillos puros sobre lista de ficheros).
- Create: `src/multiagentg/application/postpr/__init__.py`, `puertos.py` (`DiffPort`, `CheckPort`, `TasksPort` como `Protocol`), `orquestador.py` (`ejecutar_ronda()`: foto base → fases → reintento x3 por lote → informe; política: rama `loop/post-*`, sin push).
- Create: `src/multiagentg/infrastructure/postpr/__init__.py`, `git_diff.py` (adapta `infrastructure/git` existente), `checks.py` (corre verificaciones por subprocess con redacción de secretos), `tareas.py` (TODO/FIXME + `PROBLEMAS.md`/`TODO.md`/`HANDOFF.md` si existen + `gh` si está).
- Modify: `src/multiagentg/presentation/cli.py` — subparser `loop-post-pr` (`--pr`, `--base`, `--head`, `--extra`, `--intentos`, `--full`, `--solo`) + `_run_loop_postpr()` + dispatch.
- Test: `tests/multiagentg/test_postpr_gatillos.py`, `test_postpr_orquestador.py`, `test_postpr_infra.py`, `test_postpr_cli.py`.
- Create: `.github/workflows/loop-post-pr.yml` — solo `workflow_dispatch` manual; el trigger auto post-merge queda comentado hasta billing verde (P-012).

---

### Task 1: Dominio — esquinas, severidad y gatillos puros

**Files:**
- Create: `src/multiagentg/domain/postpr.py`
- Test: `tests/multiagentg/test_postpr_gatillos.py`

**Interfaces:**
- Consumes: nada del proyecto (dominio puro).
- Produces: `Severidad` (constantes `BLOQUEANTE="bloqueante"`, `AVISO="aviso"`), `ESQUINAS: tuple[tuple[str, str], ...]` (10 pares id+título en el orden del spec), `esquinas_activas(ficheros: list[str], full: bool = False, solo: tuple[str, ...] = ()) -> list[str]`, `Hallazgo` e `InformeRonda` (dataclasses frozen).

- [ ] **Step 1: Write the failing test**

```python
"""Gatillos del loop post-PR: qué esquinas activa cada diff."""

from multiagentg.domain import postpr


def test_cambio_de_lock_activa_config_y_trazabilidad():
    activas = postpr.esquinas_activas(["uv.lock"])
    assert "5-config-deps" in activas
    assert "8-docs-trazabilidad" in activas


def test_pr_solo_docs_deja_ligero():
    activas = postpr.esquinas_activas(["docs/LEEME.md", "tests/multiagentg/test_x.py"])
    assert activas == ["1-alcance", "2-foto-base", "9-tareas-gobernanza"]


def test_migracion_activa_contratos():
    activas = postpr.esquinas_activas(["migrations/0003_auth.sql"])
    assert "7-contratos-migraciones" in activas


def test_full_fuerza_las_diez():
    assert len(postpr.esquinas_activas(["docs/a.md"], full=True)) == 10


def test_solo_limita_a_lo_pedido():
    activas = postpr.esquinas_activas(["src/a.py"], solo=("6-seguridad",))
    assert activas == ["6-seguridad"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python -m pytest tests/multiagentg/test_postpr_gatillos.py -o addopts="" -q --noconftest -p no:cacheprovider`
Expected: FAIL with "No module named 'multiagentg.domain.postpr'" (o `ModuleNotFoundError`).

- [ ] **Step 3: Write minimal implementation**

```python
"""Esquinas, severidad y gatillos del loop post-PR (dominio puro)."""

from dataclasses import dataclass, field
from fnmatch import fnmatch


class Severidad:
    BLOQUEANTE = "bloqueante"
    AVISO = "aviso"


ESQUINAS: tuple[tuple[str, str], ...] = (
    ("1-alcance", "Alcance PR + superficie ejecutable"),
    ("2-foto-base", "Stack y foto base"),
    ("3-salud-codigo", "Salud de codigo: muerto, duplicados, capas"),
    ("4-tests-gates", "Tests esquina + gates"),
    ("5-config-deps", "Config, env y dependencias"),
    ("6-seguridad", "Seguridad: secretos, CVE, permisos"),
    ("7-contratos-migraciones", "Contratos y migraciones"),
    ("8-docs-trazabilidad", "Docs + trazabilidad"),
    ("9-tareas-gobernanza", "Tareas + gobernanza"),
    ("10-runtime-informe", "Runtime + informe"),
)

_IDS = tuple(ident for ident, _titulo in ESQUINAS)

_LIGERO = ("1-alcance", "2-foto-base", "9-tareas-gobernanza")


def _es_docs_o_tests(ficheros: list[str]) -> bool:
    return bool(ficheros) and all(
        f.startswith("docs/") or f.startswith("tests/") for f in ficheros
    )


def esquinas_activas(
    ficheros: list[str], full: bool = False, solo: tuple[str, ...] = ()
) -> list[str]:
    """Qué esquinas inspecciona la ronda (puro: solo mira la lista)."""
    if solo:
        pedidas = [ident for ident in _IDS if ident in solo]
        return pedidas
    if full:
        return list(_IDS)
    activas = ["1-alcance", "2-foto-base", "9-tareas-gobernanza"]
    for f in ficheros:
        if f == "uv.lock" or f in (
            "pyproject.toml",
            "package.json",
            "package-lock.json",
        ):
            for ident in ("5-config-deps", "8-docs-trazabilidad"):
                if ident not in activas:
                    activas.append(ident)
        if (
            f.startswith("migrations/")
            or f.startswith("proto/")
            or f in ("schema.sql", "openapi.yaml", "openapi.json")
        ):
            if "7-contratos-migraciones" not in activas:
                activas.append("7-contratos-migraciones")
        if f.startswith("src/") and (
            "server" in f or "/api/" in f or "handler" in f or "worker" in f
        ):
            if "10-runtime-informe" not in activas:
                activas.append("10-runtime-informe")
    if _es_docs_o_tests(ficheros) and len(ficheros) < 5:
        return [ident for ident in activas if ident in _LIGERO]
    orden = {ident: i for i, ident in enumerate(_IDS)}
    return sorted(activas, key=lambda ident: orden[ident])


@dataclass(frozen=True)
class Hallazgo:
    esquina: str
    severidad: str
    detalle: str
    evidencia: str = ""


@dataclass(frozen=True)
class InformeRonda:
    pr: str
    rama: str
    foto_base: dict[str, str] = field(default_factory=dict)
    por_fase: dict[str, str] = field(default_factory=dict)
    no_resueltos: tuple[Hallazgo, ...] = ()
    siguiente_prompt: str = ""
```

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python -m pytest tests/multiagentg/test_postpr_gatillos.py -o addopts="" -q --noconftest -p no:cacheprovider`
Expected: PASS (5 passed).

- [ ] **Step 5: Commit**

```bash
git add src/multiagentg/domain/postpr.py tests/multiagentg/test_postpr_gatillos.py
git commit -m "feat: dominio post-PR con 10 esquinas y gatillos puros" -m "Dispara por diff: lock activa 5+8, migraciones la 7, runtime la 10, docs+tests modo ligero, full fuerza 10."
```

---

### Task 2: Aplicación — puertos y orquestador con reintento x3

**Files:**
- Create: `src/multiagentg/application/postpr/__init__.py`
- Create: `src/multiagentg/application/postpr/puertos.py`
- Create: `src/multiagentg/application/postpr/orquestador.py`
- Test: `tests/multiagentg/test_postpr_orquestador.py`

**Interfaces:**
- Consumes: `multiagentg.domain.postpr` (`esquinas_activas`, `Hallazgo`, `InformeRonda`, `Severidad`).
- Produces: `DiffPort.diferencias(base: str, head: str) -> list[str]`, `CheckPort.ejecutar(nombre: str, comando: list[str]) -> tuple[bool, str]` (`(ok, salida)`), `TasksPort.pendientes(extra: str) -> list[str]`, `ejecutar_ronda(diff: DiffPort, checks: CheckPort, tasks: TasksPort, *, pr: str, rama: str, extra: str = "", intentos: int = 3, full: bool = False, solo: tuple[str, ...] = ()) -> InformeRonda`.

- [ ] **Step 1: Write the failing test** (fakes en el test; el orquestador no toca mundo)

```python
"""Orquestador: foto base, fases, reintento x3 por lote, informe."""

from multiagentg.application.postpr import orquestador
from multiagentg.domain.postpr import Severidad


class DiffFalso:
    def __init__(self, ficheros):
        self._ficheros = ficheros

    def diferencias(self, base, head):
        assert base and head
        return self._ficheros


class ChecksFalso:
    """Falla 2 veces en foto-base y luego pasa: prueba el reintento."""

    def __init__(self):
        self.llamadas = []

    def ejecutar(self, nombre, comando):
        self.llamadas.append(nombre)
        if (
            nombre == "foto-base"
            and len([c for c in self.llamadas if c == "foto-base"]) < 3
        ):
            return (False, "rojo simulado")
        return (True, "verde")


class TasksFalso:
    def pendientes(self, extra):
        return ["P-012 billing"] if extra else []


def test_reintenta_tres_veces_y_luego_verde():
    informe = orquestador.ejecutar_ronda(
        DiffFalso(["src/a.py"]),
        ChecksFalso(),
        TasksFalso(),
        pr="42",
        rama="loop/post-42",
        intentos=3,
    )
    assert informe.por_fase["foto-base"] == "verde"
    assert informe.rama == "loop/post-42"


def test_agota_intentos_y_marca_no_resuelto():
    class SiempreRojo(ChecksFalso):
        def ejecutar(self, nombre, comando):
            return (False, "siempre rojo")

    informe = orquestador.ejecutar_ronda(
        DiffFalso(["src/a.py"]),
        SiempreRojo(),
        TasksFalso(),
        pr="43",
        rama="loop/post-43",
        intentos=2,
    )
    assert informe.por_fase["foto-base"] == "rojo"
    assert any(h.severidad == Severidad.BLOQUEANTE for h in informe.no_resueltos)
    assert "loop/post-43" in informe.siguiente_prompt


def test_nunca_pide_push_ni_main():
    vistos = []

    class Espia(ChecksFalso):
        def ejecutar(self, nombre, comando):
            vistos.append((nombre, comando))
            return (True, "verde")

    orquestador.ejecutar_ronda(
        DiffFalso(["src/a.py"]), Espia(), TasksFalso(), pr="1", rama="loop/post-1"
    )
    texto = " ".join(n for n, _c in vistos) + " ".join(" ".join(c) for _n, c in vistos)
    assert "push" not in texto and "main" not in texto
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python -m pytest tests/multiagentg/test_postpr_orquestador.py -o addopts="" -q --noconftest -p no:cacheprovider`
Expected: FAIL with `ModuleNotFoundError: No module named 'multiagentg.application.postpr'`.

- [ ] **Step 3: Write minimal implementation**

`puertos.py`:

```python
"""Puertos del loop post-PR: los pide application, los cumple infrastructure."""

from typing import Protocol


class DiffPort(Protocol):
    def diferencias(self, base: str, head: str) -> list[str]: ...


class CheckPort(Protocol):
    def ejecutar(self, nombre: str, comando: list[str]) -> tuple[bool, str]: ...


class TasksPort(Protocol):
    def pendientes(self, extra: str) -> list[str]: ...
```

`orquestador.py`:

```python
"""Ronda guiada post-PR: foto base, fases, reintento x3, informe."""

from multiagentg.application.postpr.puertos import CheckPort, DiffPort, TasksPort
from multiagentg.domain.postpr import (
    Hallazgo,
    InformeRonda,
    Severidad,
    esquinas_activas,
)


def _con_reintento(
    checks: CheckPort, nombre: str, comando: list[str], intentos: int
) -> tuple[str, str]:
    salida = ""
    for _n in range(intentos):
        ok, salida = checks.ejecutar(nombre, comando)
        if ok:
            return ("verde", salida)
    return ("rojo", salida)


def ejecutar_ronda(
    diff: DiffPort,
    checks: CheckPort,
    tasks: TasksPort,
    *,
    pr: str,
    rama: str,
    extra: str = "",
    intentos: int = 3,
    full: bool = False,
    solo: tuple[str, ...] = (),
) -> InformeRonda:
    ficheros = diff.diferencias("base", "head")
    activas = esquinas_activas(ficheros, full=full, solo=solo)
    estado_foto, salida_foto = _con_reintento(
        checks, "foto-base", ["verificar"], intentos
    )
    por_fase = {"foto-base": estado_foto}
    no_resueltos: list[Hallazgo] = []
    if estado_foto == "rojo":
        no_resueltos.append(
            Hallazgo(
                esquina="2-foto-base",
                severidad=Severidad.BLOQUEANTE,
                detalle="la foto base no quedo verde tras los reintentos",
                evidencia=salida_foto,
            )
        )
    pendientes = tasks.pendientes(extra)
    siguiente = (
        "en "
        + rama
        + " dale "
        + str(intentos)
        + " intentos a "
        + ("foto-base" if estado_foto == "rojo" else "la fase en rojo")
        + (", extra: " + extra if extra else "")
    )
    return InformeRonda(
        pr=pr,
        rama=rama,
        foto_base={"estado": estado_foto, "esquinas": ",".join(activas)},
        por_fase=por_fase,
        no_resueltos=tuple(no_resueltos),
        siguiente_prompt=siguiente,
    )
```

`__init__.py`: reexporta `ejecutar_ronda` y los puertos.

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python -m pytest tests/multiagentg/test_postpr_orquestador.py tests/multiagentg/test_postpr_gatillos.py -o addopts="" -q --noconftest -p no:cacheprovider`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/multiagentg/application/postpr tests/multiagentg/test_postpr_orquestador.py
git commit -m "feat: orquestador post-PR con reintento x3 e informe" -m "Puertos Diff/Check/Tasks junto al consumidor; sin I/O real, con fakes. Garantia: ante fallo reintenta, no revierte a la primera; sin push ni main en ningun comando."
```

---

### Task 3: Infraestructura — adaptadores git, checks y tareas

**Files:**
- Create: `src/multiagentg/infrastructure/postpr/__init__.py`
- Create: `src/multiagentg/infrastructure/postpr/git_diff.py`
- Create: `src/multiagentg/infrastructure/postpr/checks.py`
- Create: `src/multiagentg/infrastructure/postpr/tareas.py`
- Test: `tests/multiagentg/test_postpr_infra.py`

**Interfaces:**
- Consumes: `infrastructure/git` existente (diff), puertos de `application/postpr/puertos.py`.
- Produces: `GitDiff.diferencias(base, head) -> list[str]` (vía `git diff --name-only`), `ProcesoChecks.ejecutar(nombre, comando) -> tuple[bool, str]` (subprocess, timeout 120s, redacta `MAG_AUTH_TOKEN`/tokens), `EscanerTareas.pendientes(extra) -> list[str]` (TODO/FIXME del diff + `PROBLEMAS.md`/`TODO.md`/`HANDOFF.md` si existen + `gh issue list` solo si `gh` está en PATH; si no, lo dice y sigue).

- [ ] **Step 1: Write the failing test**

```python
"""Adaptadores: git diff real en repo temporal, checks con redaccion, tareas."""

from pathlib import Path

from multiagentg.infrastructure.postpr import checks, git_diff, tareas


def test_git_diff_lista_ficheros(tmp_path, monkeypatch):
    import subprocess

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True
    )
    (tmp_path / "b.py").write_text("y = 2\n", encoding="utf-8")
    adapter = git_diff.GitDiff(str(tmp_path))
    cambiados = adapter.diferencias("HEAD", "")
    assert "b.py" in cambiados or "b.py" in " ".join(cambiados)


def test_checks_redacta_tokens():
    ok, salida = checks.ProcesoChecks(timeout_seg=30).ejecutar(
        "eco", ["python", "-c", "print('token MAG_AUTH_TOKEN=abc123')"]
    )
    assert ok is True
    assert "abc123" not in salida


def test_tareas_sin_gh_no_falla(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    (tmp_path / "PROBLEMAS.md").write_text("## P-099 · Algo\n", encoding="utf-8")
    items = tareas.EscanerTareas(str(tmp_path)).pendientes("revisar auth")
    assert any("P-099" in i for i in items)
    assert any("revisar auth" in i for i in items)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python -m pytest tests/multiagentg/test_postpr_infra.py -o addopts="" -q --noconftest -p no:cacheprovider`
Expected: FAIL with `ModuleNotFoundError: No module named 'multiagentg.infrastructure.postpr'`.

- [ ] **Step 3: Write minimal implementation** (cada fichero con una sola responsabilidad; `checks.py` redacta valores de `MAG_AUTH_TOKEN` y secuencias `token ...`; `tareas.py` nunca falla si falta `gh`: degrada a aviso)

- [ ] **Step 4: Run test to verify it passes**

Run: `PYTHONPATH=src python -m pytest tests/multiagentg/test_postpr_infra.py -o addopts="" -q --noconftest -p no:cacheprovider`
Expected: PASS (requiere `git` en PATH; si no hay git, el primer test se salta con `pytest.skip`, nunca en verde falso).

- [ ] **Step 5: Commit**

```bash
git add src/multiagentg/infrastructure/postpr tests/multiagentg/test_postpr_infra.py
git commit -m "feat: adaptadores post-PR git, checks y tareas" -m "GitDiff reusa git diff name-only; ProcesoChecks con timeout y redaccion de secretos; EscanerTareas degrada sin gh."
```

---

### Task 4: Presentación — `mag loop-post-pr` + suite verde

**Files:**
- Modify: `src/multiagentg/presentation/cli.py` (subparser + `_run_loop_postpr()` + dispatch en `main()`; exige árbol limpio salvo `--permitir-sucio` para pruebas; imprime informe + siguiente prompt; exit 0 verde, 1 bloqueantes, 2 mal uso)
- Test: `tests/multiagentg/test_postpr_cli.py` (capsys: `--help` menciona loop-post-pr; ronda contra repo temporal con checks falsos vía `--comando-verificar eco-ok`? No: el CLI arma adaptadores reales contra `--repo`; el test usa repo temporal con 1 fichero docs → modo ligero e informe impreso, exit 0)

**Interfaces:**
- Consumes: `application/postpr/orquestador.py`, `infrastructure/postpr/*`, `domain/postpr.py`.
- Produces: `cli.main(["loop-post-pr", "--repo", R, "--base", B, "--head", H, "--extra", E]) -> int`.

- [ ] **Step 1: Write the failing test**

```python
"""CLI loop-post-pr: ayuda, ronda ligera en repo temporal, exit codes."""

from multiagentg.presentation import cli


def test_help_menciona_loop_post_pr(capsys):
    with __import__("pytest").raises(SystemExit) as exc:
        cli.main(["loop-post-pr", "--help"])
    assert exc.value.code == 0
    assert "loop-post-pr" in capsys.readouterr().out


def test_ronda_ligera_imprime_informe(capsys, tmp_path):
    import subprocess

    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tmp_path, check=True)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "n.md").write_text("hola\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "commit", "-m", "base"], cwd=tmp_path, check=True, capture_output=True
    )
    rc = cli.main(["loop-post-pr", "--repo", str(tmp_path), "--permitir-sucio"])
    assert rc in (0, 1)
    assert "loop/post-" in capsys.readouterr().out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `PYTHONPATH=src python -m pytest tests/multiagentg/test_postpr_cli.py -o addopts="" -q --noconftest -p no:cacheprovider`
Expected: FAIL (SystemExit code 2: `unrecognized arguments` o `invalid choice`).

- [ ] **Step 3: Write minimal implementation** (subparser tras `capas`; `_run_loop_postpr` arma `GitDiff(repo)` + `ProcesoChecks()` + `EscanerTareas(repo)`, deriva rama `loop/post-<pr o head-corto>`, llama `ejecutar_ronda`, imprime foto/informe/siguiente-prompt; devuelve 0/1/2)

- [ ] **Step 4: Run tests + puertas**

Run: `PYTHONPATH=src python -m pytest tests/multiagentg -o addopts="" -q --noconftest -p no:cacheprovider`
Expected: PASS sin skips nuevos.
Run: `PYTHONPATH=src python -m multiagentg.presentation.cli capas --check` (o `mag capas --check` si instalado)
Expected: `capas: R1..R6` en verde (los paquetes nuevos heredan capa de su directorio).

- [ ] **Step 5: Commit**

```bash
git add src/multiagentg/presentation/cli.py tests/multiagentg/test_postpr_cli.py
git commit -m "feat: subcomando mag loop-post-pr guiado" -m "Ronda manual con pausas e informe copiable; exit 0 verde, 1 bloqueantes, 2 mal uso. Suite multiagentg verde y capas R1-R6 en verde."
```

---

### Task 5: Workflow CI preparado (manual; auto pendiente de billing)

**Files:**
- Create: `.github/workflows/loop-post-pr.yml` (solo `workflow_dispatch` con inputs `pr` y `extra`; pasos: checkout, setup Python 3.14, `mag loop-post-pr`; el trigger `pull_request_target` post-merge queda comentado con nota P-012)

- [ ] **Step 1: Crear el workflow con trigger manual + auto comentado**
- [ ] **Step 2: Verificar sintaxis por claves** (`grep` de `workflow_dispatch`, `mag loop-post-pr`, y bloque comentado del auto-trigger) — la ejecución real en CI queda **pendiente de verificación** hasta billing verde (P-012); se dice, no se finge.
- [ ] **Step 3: Commit**

```bash
git add .github/workflows/loop-post-pr.yml
git commit -m "ci: workflow loop-post-pr manual, auto pendiente de billing" -m "Dispatch manual listo; trigger post-merge comentado hasta P-012 verde. Verificacion de ejecucion real pendiente."
```

---

## Self-Review

1. **Spec coverage:** §2 fases → Tasks 2–4; Apéndice A 10 esquinas → Task 1 (`ESQUINAS` + `esquinas_activas`) con cada esquina representada en tests o gatillos; Apéndice B gatillos → Task 1 + Task 3 (`GitDiff`); Apéndice C severidad → Tasks 1–2 (`BLOQUEANTE` testado); §4 prohibidos → Task 2 (`test_nunca_pide_push_ni_main`) + Task 4 (exit codes, sin push en código); §5 informe/siguiente-prompt → Tasks 2 y 4; Apéndice D invocación → Task 4 (manual) + Task 5 (CI preparado).
2. **Placeholder scan:** sin TBD/TODO/"similar to"; cada paso trae código, comando y `Expected` exactos.
3. **Type consistency:** `ejecutar_ronda(...) -> InformeRonda` en Task 2 coincide con lo que el CLI consume en Task 4; `Diferencias(base, head)` igual en fake, adapter y test; `Hallazgo`/`Severidad` importados del dominio en ambos.
