"""Qué ficheros escribe un comando (`domain.commands.escrituras`, P-078).

La puerta de ejecución aplica las reglas `edit` a estas rutas: aquí se fija qué
devuelve cada forma de escribir, crear, mover o borrar sin redirigir nada, y qué
NO devuelve (lo que solo se lee).
"""

import pytest

from multiagentg.domain.commands.analisis import Palabra, analizar_guion
from multiagentg.domain.commands.escrituras import (
    destinos_de_escritura,
    escribe_sin_destino,
)


def _destinos(guion: str) -> list[str]:
    [invocacion] = analizar_guion(guion).invocaciones
    return [palabra.texto for palabra in destinos_de_escritura(invocacion)]


def _de(programa: str, guion: str) -> list[str]:
    """Los destinos del primer comando `programa` del guion (puede haber más por dentro)."""
    invocacion = next(
        i for i in analizar_guion(guion).invocaciones if i.programa == programa
    )
    return [palabra.texto for palabra in destinos_de_escritura(invocacion)]


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("tee a b", ["a", "b"]),
        ("tee -a a", ["a"]),
        ("touch -d 2020-01-01 a", ["a"]),
        ("touch -r ref a", ["a"]),
        ("truncate -s 0 a", ["a"]),
        ("truncate -s0 a", ["a"]),
        ("truncate -r ref a", ["a"]),
        ("mkdir -p -m 755 a", ["a"]),
        ("shred -n 3 a", ["a"]),
        ("rm -rf a b", ["a", "b"]),
        ("rm -- -raro", ["-raro"]),
        ("dd if=x of=a bs=1k", ["a"]),
        ("dd of=a", ["a"]),
        ("curl -o a http://x", ["a"]),
        ("curl -sSo a http://x", ["a"]),
        ("curl -oa http://x", ["a"]),
        ("curl --output=a http://x", ["a"]),
        ("curl -o a -o b http://x", ["a", "b"]),
        ("wget -O a http://x", ["a"]),
        ("wget --output-document a http://x", ["a"]),
        ("curl http://x", []),
        ("cat a", []),
        ("ls a", []),
    ],
)
def test_los_operandos_que_se_escriben(guion, esperado):
    assert _destinos(guion) == esperado


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        # El destino y el fichero que cae dentro si es un directorio
        ("cp x y", ["y", "y/x"]),
        ("cp a b dir/", ["dir/", "dir/a", "dir/b"]),
        ("cp -r d/ dir", ["dir", "dir/d"]),
        ("cp -t dir a b", ["dir", "dir/a", "dir/b"]),
        ("cp --target-directory=dir a", ["dir", "dir/a"]),
        ("cp --target-directory dir a", ["dir", "dir/a"]),
        ("cp -rt dir a", ["dir", "dir/a"]),
        ("cp x", []),
        ("ln -s x enlace", ["enlace", "enlace/x"]),
        ("install -m 644 x y", ["y", "y/x"]),
        ("install -Dm644 x y", ["y", "y/x"]),
        ("install -d a b", ["a", "b"]),
        ("rsync -a x/ dir/", ["dir/", "dir/x"]),
        ("rsync -a x servidor:/ruta", []),
        ("rsync -a x usuario@servidor:ruta", []),
        # `mv` además borra el origen
        ("mv x y", ["y", "y/x", "x"]),
        ("mv -t dir a b", ["dir", "dir/a", "dir/b", "a", "b"]),
        # PowerShell
        ("Copy-Item x -Destination y", ["y", "y/x"]),
        ("Copy-Item -Path x -Destination y", ["y", "y/x"]),
        ("copy-item x -dest y", ["y", "y/x"]),
        ("Copy-Item x y", ["y", "y/x"]),
        ("Move-Item x y", ["y", "y/x", "x"]),
        ("cp x -Destination y", ["y", "y/x"]),
    ],
)
def test_destino_y_lo_que_cae_dentro(guion, esperado):
    assert _destinos(guion) == esperado


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("sed -i s/a/b/ f", ["f"]),
        ("sed -i.bak s/a/b/ f", ["f"]),
        ("sed -i.old s/a/b/ f", ["f"]),
        ("sed -ni s/a/b/p f g", ["f", "g"]),
        ("sed -Ei -e s/a/b/ f", ["f"]),
        ("sed -i -f guion.sed f", ["f"]),
        ("sed -i --expression=s/a/b/ f", ["f"]),
        ("sed --in-place s/a/b/ f", ["f"]),
        ("sed --in-place=.bak s/a/b/ f", ["f"]),
        ("sed s/a/b/ f", []),
        ("sed -n -e s/i/o/p f", []),
        ("sed -n p f", []),
    ],
)
def test_sed_solo_escribe_con_dash_i_y_el_guion_no_es_un_fichero(guion, esperado):
    assert _destinos(guion) == esperado


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("Set-Content a x", ["a", "x"]),
        ("Set-Content -Path a -Value x", ["a"]),
        ("Set-Content -value x -literalpath a", ["a"]),
        ("Add-Content a x", ["a", "x"]),
        ("Out-File -FilePath a", ["a"]),
        ("Out-File -Encoding utf8 a", ["a"]),
        ("New-Item -ItemType File -Path a", ["a"]),
        ("New-Item -ItemType:File a", ["a"]),
        ("Set-Content -Path:a -Value:x", ["a"]),
        ("Out-File -FilePath:C:\\datos\\a.txt", ["C:datosa.txt"]),
        ("Remove-Item -Recurse -Force a", ["a"]),
        ("Clear-Content a", ["a"]),
        ("Tee-Object -FilePath a", ["a"]),
        ("Get-Content a", []),
    ],
)
def test_los_parametros_de_powershell_con_valor_no_son_ficheros(guion, esperado):
    assert _destinos(guion) == esperado


def test_un_destino_armado_al_ejecutar_no_es_literal():
    [invocacion] = analizar_guion('cp x "$DIR/y"').invocaciones
    destino, hijo = destinos_de_escritura(invocacion)
    assert destino.literal is False
    assert hijo.literal is False
    [invocacion] = analizar_guion("dd of=$F").invocaciones
    assert destinos_de_escritura(invocacion) == (Palabra("$F", False),)


def test_la_ruta_de_windows_conserva_como_se_escribio():
    [invocacion] = analizar_guion("Move-Item x prod\\config.toml").invocaciones
    _, hijo, _ = destinos_de_escritura(invocacion)
    assert hijo.crudo == "prod\\config.toml/x"


def test_un_comando_que_no_escribe_no_devuelve_nada():
    for guion in ("echo a b", "git status", "grep a b", "python3 x.py"):
        assert _destinos(guion) == []


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("find prod -delete", ["prod"]),
        ("find a b -name x -delete", ["a", "b"]),
        ("find -delete", ["."]),
        ("find . -delete", ["."]),
        ("find -L prod -delete", ["prod"]),
        ("find -H -D stat prod -delete", ["prod"]),
        ("find prod '(' -name a -o -name b ')' -delete", ["prod"]),
        ("find prod -name x", []),
        ("find prod -type f -exec sed -i s/a/b/ {} +", ["prod"]),
        ("find prod -execdir chmod 600 {} ;", ["prod"]),
        ("find prod -exec rm {} ;", ["prod"]),
        ("find prod -exec cat {} +", []),
        ("find prod -exec cp {} copia/ ;", []),
        ("find prod -exec mv {} copia/ ;", ["prod"]),
        ("find prod -fprint lista.txt", ["lista.txt"]),
        ("find prod -fprintf lista.txt %p", ["lista.txt"]),
        ("find prod -delete -fls lista.txt", ["prod", "lista.txt"]),
    ],
)
def test_find_devuelve_sus_raices_si_borra_o_lanza_un_comando_que_escribe(
    guion, esperado
):
    assert _de("find", guion) == esperado


def test_find_delete_es_tambien_un_rm_recursivo_de_sus_raices():
    invocaciones = analizar_guion("find prod -name x -delete").invocaciones
    assert [i.canonico for i in invocaciones] == [
        "find prod -name x -delete",
        "rm -r prod",
    ]
    assert analizar_guion("find prod -name x").invocaciones[0].programa == "find"
    assert len(analizar_guion("find prod -name x").invocaciones) == 1


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("tar xf a.tar", ["."]),
        ("tar xf a.tar -C prod", ["prod"]),
        ("tar -xf a.tar -C prod", ["prod"]),
        ("tar xzvf a.tgz -Cprod", ["prod"]),
        ("tar -xzf a.tgz --directory=prod", ["prod"]),
        ("tar --extract -f a.tar --directory prod", ["prod"]),
        ("tar --get -f a.tar", ["."]),
        ("tar -C prod -xf a.tar miembro", ["prod"]),
        ("tar xf a.tar -O", []),
        ("tar tf a.tar", []),
        ("tar -tvf a.tar -C prod", []),
        ("tar cf salida.tar prod", ["salida.tar"]),
        ("tar -czf salida.tgz -C prod .", ["salida.tgz"]),
        ("tar --create --file=salida.tar prod", ["salida.tar"]),
        ("tar rf salida.tar x", ["salida.tar"]),
        ("tar cf - prod", []),
        ("unzip a.zip", ["."]),
        ("unzip a.zip -d prod", ["prod"]),
        ("unzip -o -d prod a.zip", ["prod"]),
        ("unzip -dprod a.zip", ["prod"]),
        ("unzip -l a.zip", []),
        ("unzip -t a.zip", []),
        ("unzip -p a.zip", []),
        ("unzip -Z a.zip", []),
        ("Expand-Archive a.zip", ["."]),
        ("Expand-Archive -Path a.zip -DestinationPath prod", ["prod"]),
        ("Expand-Archive a.zip -Dest prod", ["prod"]),
        ("Compress-Archive -Path x -DestinationPath salida.zip", ["salida.zip"]),
    ],
)
def test_tar_y_unzip_devuelven_donde_extraen_o_el_archivo_que_crean(guion, esperado):
    assert _destinos(guion) == esperado


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("perl -pi -e s/a/b/ f g", ["f", "g"]),
        ("perl -i -pe s/a/b/ f", ["f"]),
        ("perl -pi.bak -e s/a/b/ f", ["f"]),
        ("perl -i.bak -p -e x f", ["f"]),
        ("perl -i guion.pl f", ["f"]),
        ("perl -pe s/a/b/ f", []),
        ("perl guion.pl f", []),
        ("awk -i inplace x f", ["f"]),
        ("gawk -i inplace x f g", ["f", "g"]),
        ("gawk -iinplace x f", ["f"]),
        ("gawk --include=inplace x f", ["f"]),
        ("gawk -i inplace -f guion.awk f", ["f"]),
        ("gawk -i inplace -v a=1 x FS=, f", ["f"]),
        ("gawk -i inplace x", []),
        ("awk x f", []),
        ("gawk -i otra.awk x f", []),
    ],
)
def test_perl_i_y_awk_inplace_devuelven_sus_ficheros(guion, esperado):
    assert _destinos(guion) == esperado


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("patch f", ["f"]),
        ("patch -p1 f", ["f"]),
        ("patch -i d.diff f", ["f"]),
        ("patch -o salida f", ["salida"]),
        ("patch -d dir -p1", ["dir"]),
        ("patch -d dir f", ["dir", "dir/f"]),
        ("patch --directory=dir -p1", ["dir"]),
        ("patch -r rechazos f", ["f", "rechazos"]),
        ("patch --dry-run f", []),
        # El límite: los ficheros están dentro del diff y no se nombran
        ("patch -p1", []),
        ("git apply cambios.diff", []),
    ],
)
def test_patch_devuelve_lo_que_nombra_y_no_adivina_lo_que_hay_en_el_diff(
    guion, esperado
):
    assert _destinos(guion) == esperado


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("chmod 777 f", ["f"]),
        ("chmod -R 755 d", ["d"]),
        ("chmod -R -f 600 a b", ["a", "b"]),
        ("chmod -x f", ["f"]),
        ("chmod -w,a+r f", ["f"]),
        ("chmod u+x f", ["f"]),
        ("chmod --reference=ref f", ["f"]),
        ("chmod --reference ref f g", ["f", "g"]),
        ("chmod 777", []),
        ("chown yo f", ["f"]),
        ("chown -R yo:grupo d", ["d"]),
        ("chown --from=a b f", ["f"]),
        ("chown --reference=ref f", ["f"]),
        ("chgrp grupo f g", ["f", "g"]),
    ],
)
def test_chmod_chown_y_chgrp_devuelven_lo_que_sigue_al_modo_o_al_dueno(guion, esperado):
    assert _destinos(guion) == esperado


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("git checkout -- f", ["f"]),
        ("git checkout HEAD -- f g", ["f", "g"]),
        ("git checkout HEAD~1 -- .", ["."]),
        ("git restore f", ["f"]),
        ("git restore -s HEAD~1 f", ["f"]),
        ("git restore --source=HEAD~1 --worktree f", ["f"]),
        ("git restore --staged --worktree f", ["f"]),
        ("git restore -SW f", ["f"]),
        ("git -C d checkout -- f", ["d/f"]),
        ("git -C d -C e restore f", ["d/e/f"]),
        ("git --work-tree=d restore f", ["f"]),
        ("git -C /abs restore /otra/f", ["/otra/f"]),
        # Lo que no nombra rutas, o solo toca el índice
        ("git checkout rama", []),
        ("git checkout -b nueva", []),
        ("git checkout f", []),
        ("git restore --staged f", []),
        ("git restore -S f", []),
        ("git status f", []),
        ("git diff -- f", []),
        # git rm: los operandos, tras opciones y tras `--`
        ("git rm f", ["f"]),
        ("git rm -r d", ["d"]),
        ("git rm -rf f g", ["f", "g"]),
        ("git rm -- f", ["f"]),
        ("git rm -f -- -raro", ["-raro"]),
        ("git -C d rm f", ["d/f"]),
        ("git -C d -C e rm -r f", ["d/e/f"]),
        ("git rm --cached f", []),
        ("git rm -r --cached d", []),
        ("git rm -n f", []),
        ("git rm --dry-run f", []),
        ("git rm", []),
        # git mv: origen, destino y lo que caerá dentro del destino
        ("git mv a b", ["b", "b/a", "a"]),
        ("git mv -f a dir/", ["dir/", "dir/a", "a"]),
        ("git mv a b c dir", ["dir", "dir/a", "dir/b", "dir/c", "a", "b", "c"]),
        ("git -C d mv a b", ["d/b", "d/b/a", "d/a"]),
        ("git mv -n a b", []),
        ("git mv a", ["a"]),
    ],
)
def test_git_checkout_y_restore_devuelven_las_rutas_que_reescriben(guion, esperado):
    assert _destinos(guion) == esperado


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("patch -p1", True),
        ("patch -i d.diff", True),
        ("patch f", False),
        ("patch -o salida", False),
        ("patch -d dir -p1", False),
        ("patch --dry-run -p1", False),
        ("git apply d.diff", True),
        ("git -C dir apply d.diff", True),
        ("git apply --apply --stat d.diff", True),
        ("git apply --check d.diff", False),
        ("git apply --numstat d.diff", False),
        ("git status", False),
        ("git", False),
        ("cp a b", False),
    ],
)
def test_escribe_sin_destino_marca_el_diff_que_no_se_lee(guion, esperado):
    [invocacion] = analizar_guion(guion).invocaciones
    assert escribe_sin_destino(invocacion) is esperado
