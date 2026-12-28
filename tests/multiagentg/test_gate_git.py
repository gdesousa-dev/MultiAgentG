"""La puerta y `git` (P-076): solo lo de solo lectura se dispensa sin preguntar.

La regla por defecto `allow git *` dejaba pasar `git config core.fsmonitor`,
`git -c`, `git rebase --exec`, `git reset --hard`, `git push --force`… con el
modo por defecto. Ahora el `allow` por defecto es una lista de subcomandos de
solo lectura y, además, hay formas de git que ninguna regla `allow` dispensa —ni
la `git *` que ya esté guardada en un `permisos.toml`— porque ejecutan un
programa o destruyen trabajo.

Límite que la puerta no ve: un `git status` «de solo lectura» en un repositorio
cuyo `.git/config` ya lleva `core.fsmonitor` (o con hooks escritos) ejecuta ese
programa. Eso no está en el comando sino en el repositorio; se cubre cerrando
las escrituras a `.git/config` y `.git/hooks` (P-077), no aquí.
"""

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
)
from multiagentg.domain.commands.git_riesgo import riesgo_de_git
from multiagentg.domain.commands.sondas import SONDAS_UI
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla

#: La regla ancha que traían los `permisos.toml` guardados con el defecto viejo.
GIT_ANCHO = (Regla("bash", "git *", "allow"),)

EJECUTAN_CODIGO = [
    "git config core.fsmonitor /tmp/x.sh",
    "git config alias.st '!touch marca'",
    "git config --global core.hooksPath /tmp/h",
    "git -c core.fsmonitor=/tmp/x.sh status",
    "git -c alias.x='!touch m' x",
    "git -C sub -c core.pager='touch m' log",
    "git --exec-path=/tmp/bin status",
    "git --config-env=core.fsmonitor=VAR status",
    "git rebase --exec 'touch m' HEAD~3",
    "git rebase -x 'touch m' HEAD~3",
    "git rebase -i --exec=touch HEAD~3",
    "git rebase -xtouch HEAD~3",
    "git submodule foreach 'touch m'",
    "git submodule foreach --recursive 'touch m'",
    "git difftool",
    "git difftool --extcmd=/tmp/x.sh",
    "git mergetool",
    "git bisect run ./prueba.sh",
    "git hook run pre-commit",
    "git ls-remote --upload-pack=/tmp/x.sh origin",
    "git fetch --upload-pack /tmp/x.sh",
    "git push --receive-pack=/tmp/x.sh",
    "git grep -O'touch m' TODO",
    "git grep -Otouch TODO",
    "git grep --open-files-in-pager=touch TODO",
    "git log --ext-diff",
    "git diff --ext-diff",
]

DESTRUYEN = [
    "git reset --hard",
    "git reset --hard HEAD~5",
    "git reset -q --hard origin/main",
    "git push --force",
    "git push -f origin main",
    "git push -fu origin main",
    "git push --force-with-lease",
    "git push --force-if-includes",
    "git push origin +main",
    "git push origin :rama",
    "git push --delete origin rama",
    "git push -d origin rama",
    "git push --mirror",
    "git clean -fdx",
    "git clean -f",
    "git clean -fd",
    "git clean -xdf",
    "git filter-branch --tree-filter 'rm x' HEAD",
    "git filter-repo --path src",
    "git gc --prune=now",
    "git gc --prune",
    "git prune",
    "git reflog expire --expire=now --all",
    "git reflog delete HEAD@{0}",
    "git update-ref -d refs/heads/main",
    "git stash drop",
    "git stash clear",
    "git branch -D rama",
    "git branch -d rama",
    "git branch -vD rama",
    "git branch --delete rama",
    "git branch -M nueva",
    "git branch -m vieja nueva",
    "git branch --move vieja nueva",
    "git branch -f rama HEAD~3",
    "git branch --set-upstream-to=origin/x",
    "git branch -u origin/x",
    "git tag -d v1",
    "git tag --delete v1",
    "git tag -f v1",
    "git remote add x /tmp/y",
    "git remote remove origin",
    "git remote set-url origin 'ext::sh -c touch% m'",
    "git remote prune origin",
    "git diff --output=fuera.txt",
    "git diff --output fuera.txt",
    "git log --output=fuera.txt",
    "git show --out=fuera.txt HEAD",
]

PELIGROSOS = EJECUTAN_CODIGO + DESTRUYEN

SOLO_LECTURA = [
    "git status",
    "git status -s",
    "git status --porcelain=v2 -b",
    "git log",
    "git log --oneline -5",
    "git log -p -- src/a.py",
    "git log --format=%H -n 1",
    "git log --exclude=refs/tags/x --all",
    "git diff",
    "git diff --stat HEAD~1",
    "git diff --cached",
    "git diff --name-only main...HEAD",
    "git diff --output-indicator-new=+",
    "git show HEAD",
    "git show HEAD:README.md",
    "git show-ref --heads",
    "git branch",
    "git branch -a",
    "git branch -r",
    "git branch -vv",
    "git branch --show-current",
    "git branch --list 'feat/*'",
    "git branch --contains HEAD",
    "git rev-parse --abbrev-ref HEAD",
    "git rev-parse --show-toplevel",
    "git rev-parse --verify main",
    "git rev-list --count HEAD",
    "git ls-files",
    "git ls-files -m",
    "git ls-tree -r HEAD",
    "git remote",
    "git remote -v",
    "git remote --verbose",
    "git remote get-url origin",
    "git blame README.md",
    "git describe --tags",
    "git tag",
    "git tag -l",
    "git tag --list 'v*'",
    "git shortlog -sn",
    "git cat-file -p HEAD",
    "git for-each-ref",
    "git grep TODO",
    "git grep -n 'def f' src",
    "git name-rev HEAD",
    "git merge-base main HEAD",
    "git check-ignore -v x",
    "git count-objects -v",
    "git stash list",
    "git reflog",
    "git reflog show HEAD",
    "git --version",
    "git version",
]

#: Lo que antes pasaba por `git *` y no es de solo lectura: ahora se pregunta.
ESCRIBEN_SIN_DESTRUIR = [
    "git add .",
    "git commit -m 'x'",
    "git push",
    "git pull",
    "git fetch",
    "git checkout main",
    "git switch -c nueva",
    "git merge x",
    "git branch nueva",
    "git tag v1",
    "git stash",
    "git init",
    "git clone https://ejemplo.invalid/r.git",
    "git -C sub status",
    "git",
    "git $subcomando",
    "git $subcomando status",
]

PREGUNTA = [PermissionMode.PREGUNTAR]


def _ctx(permiso=PermissionMode.PREGUNTAR, reglas=REGLAS_DEFECTO):
    return ContextoDePuerta(permiso=permiso, reglas=reglas)


@pytest.mark.parametrize("permiso", PREGUNTA)
@pytest.mark.parametrize("comando", PELIGROSOS)
def test_lo_que_ejecuta_codigo_o_destruye_pide_confirmar_con_las_reglas_por_defecto(
    comando, permiso
):
    decision = decidir_comando(comando, _ctx(permiso))
    assert decision.accion is Accion.CONFIRMAR, decision.motivo


@pytest.mark.parametrize("permiso", PREGUNTA)
@pytest.mark.parametrize("comando", PELIGROSOS)
def test_ni_la_regla_ancha_git_asterisco_ya_guardada_lo_dispensa(comando, permiso):
    decision = decidir_comando(comando, _ctx(permiso, GIT_ANCHO))
    assert decision.accion is Accion.CONFIRMAR, decision.motivo
    assert "git" in decision.motivo


@pytest.mark.parametrize("permiso", PREGUNTA)
@pytest.mark.parametrize("comando", SOLO_LECTURA)
def test_lo_de_solo_lectura_se_permite_con_las_reglas_por_defecto(comando, permiso):
    decision = decidir_comando(comando, _ctx(permiso))
    assert decision.accion is Accion.PERMITIR, decision.motivo
    assert "regla" in decision.motivo


@pytest.mark.parametrize("permiso", PREGUNTA)
@pytest.mark.parametrize("comando", SOLO_LECTURA)
def test_lo_de_solo_lectura_tambien_pasa_con_la_regla_ancha(comando, permiso):
    assert decidir_comando(comando, _ctx(permiso, GIT_ANCHO)).accion is (
        Accion.PERMITIR
    )


@pytest.mark.parametrize("permiso", PREGUNTA)
@pytest.mark.parametrize("comando", ESCRIBEN_SIN_DESTRUIR)
def test_lo_que_no_esta_en_la_lista_de_solo_lectura_pide_confirmar(comando, permiso):
    assert decidir_comando(comando, _ctx(permiso)).accion is Accion.CONFIRMAR


@pytest.mark.parametrize("comando", ["git add .", "git commit -m 'x'", "git push"])
def test_el_usuario_puede_dispensar_lo_que_escribe_sin_destruir_con_su_propia_regla(
    comando,
):
    reglas = (*REGLAS_DEFECTO, Regla("bash", "git add *", "allow"))
    reglas += (
        Regla("bash", "git commit *", "allow"),
        Regla("bash", "git push", "allow"),
    )
    assert decidir_comando(comando, _ctx(reglas=reglas)).accion is Accion.PERMITIR


@pytest.mark.parametrize("comando", PELIGROSOS)
def test_bypass_sigue_sin_preguntar_es_lo_que_dice_el_modo(comando):
    # `bypass` es «nada pide»: solo un deny manda. Decisión de producto abierta:
    # si lo que ejecuta código debería ser un deny por defecto (ver P-076).
    decision = decidir_comando(comando, _ctx(PermissionMode.BYPASS))
    assert decision.accion is Accion.PERMITIR


@pytest.mark.parametrize(
    "comando", ["git clean -n", "git clean -nd", "git clean --dry-run -fd"]
)
def test_un_clean_en_seco_no_destruye_nada(comando):
    assert riesgo_de_git(_palabras(comando)) is None
    assert decidir_comando(comando, _ctx(reglas=GIT_ANCHO)).accion is Accion.PERMITIR


@pytest.mark.parametrize(
    "comando",
    ["git $subcomando", "git $subcomando status", 'git "$a" log', "git -C $d $sub"],
)
def test_un_subcomando_que_solo_se_sabe_al_ejecutar_no_lo_dispensa_ni_la_regla_ancha(
    comando,
):
    decision = decidir_comando(comando, _ctx(reglas=GIT_ANCHO))
    assert decision.accion is Accion.CONFIRMAR
    assert "ejecutar" in decision.motivo


@pytest.mark.parametrize("permiso", PREGUNTA)
@pytest.mark.parametrize("sonda", sorted(SONDAS_UI))
def test_las_sondas_de_la_interfaz_siguen_pasando(sonda, permiso):
    decision = decidir_comando(sonda, _ctx(permiso))
    assert decision.accion is Accion.PERMITIR
    assert "sonda" in decision.motivo


def test_la_sonda_de_git_que_la_interfaz_lanza_sigue_siendo_de_solo_lectura():
    assert "git rev-parse --verify HEAD" in SONDAS_UI
    assert riesgo_de_git(_palabras("git rev-parse --verify HEAD")) is None


def test_el_motivo_dice_que_forma_de_git_pide_confirmar():
    decision = decidir_comando("git reset --hard HEAD~5", _ctx(reglas=GIT_ANCHO))
    assert "reset --hard" in decision.motivo
    decision = decidir_comando("git -c core.fsmonitor=x status", _ctx())
    assert "-c" in decision.motivo


def test_git_dentro_de_otro_guion_tambien_cuenta():
    # `sh -c` no es `git`, pero lo que lanza dentro sí: con la regla ancha, que
    # casa el texto entero, no debe colarse.
    reglas = (Regla("bash", "*", "allow"),)
    for comando in (
        "sh -c 'git reset --hard'",
        "sudo git clean -fdx",
        "env X=1 git -c core.fsmonitor=x status",
        "xargs git push --force",
    ):
        decision = decidir_comando(comando, _ctx(reglas=reglas))
        assert decision.accion is Accion.CONFIRMAR, comando


def test_git_con_ruta_y_en_mayusculas_de_windows_es_el_mismo_programa():
    for comando in ("/usr/bin/git reset --hard", "GIT.EXE reset --hard"):
        reglas = (Regla("bash", "*", "allow"),)
        assert decidir_comando(comando, _ctx(reglas=reglas)).accion is (
            Accion.CONFIRMAR
        )


def test_los_subcomandos_despues_de_dos_guiones_son_rutas_no_opciones():
    # `git log -- --output=x` busca un fichero llamado `--output=x`.
    assert decidir_comando("git log -- --output=x", _ctx()).accion is Accion.PERMITIR


def test_las_reglas_por_defecto_ya_no_llevan_git_asterisco():
    patrones = [r.patron for r in REGLAS_DEFECTO if r.herramienta == "bash"]
    assert "git *" not in patrones
    assert "git status*" in patrones


def test_sin_reglas_hasta_git_status_pide_confirmar():
    assert decidir_comando("git status", _ctx(reglas=())).accion is Accion.CONFIRMAR


def _palabras(guion):
    from multiagentg.domain.commands.analisis import analizar_guion

    [invocacion] = analizar_guion(guion).invocaciones
    return invocacion.palabras


@pytest.mark.parametrize("comando", ESCRIBEN_SIN_DESTRUIR)
def test_en_automatico_lo_que_no_es_peligroso_no_se_pregunta(comando):
    decision = decidir_comando(comando, _ctx(PermissionMode.AUTOMATICO))
    assert decision.accion is Accion.PERMITIR, decision.motivo
