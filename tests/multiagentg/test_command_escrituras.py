"""Qué ficheros escribe un comando (`domain.commands.escrituras`, P-078).

La puerta de ejecución aplica las reglas `edit` a estas rutas: aquí se fija qué
devuelve cada forma de escribir, crear, mover o borrar sin redirigir nada, y qué
NO devuelve (lo que solo se lee).
"""

import pytest

from multiagentg.domain.commands.analisis import Palabra, analizar_guion
from multiagentg.domain.commands.escrituras import destinos_de_escritura


def _destinos(guion: str) -> list[str]:
    [invocacion] = analizar_guion(guion).invocaciones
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
