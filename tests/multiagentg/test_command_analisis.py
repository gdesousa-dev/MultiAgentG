"""Qué lanza un guion de shell, leído sin ejecutarlo (`domain.commands.analisis`).

Es lo que la puerta de ejecución necesita para que una regla léxica (`rm *`) no
se salte con cambiar la forma del mismo comando: comillas, guiones anidados y
envoltorios se resuelven; lo que solo se sabe ejecutando se marca dinámico.
"""

import base64

import pytest

from multiagentg.domain.commands.analisis import Palabra, analizar_guion


def _programas(guion):
    return [i.programa for i in analizar_guion(guion).invocaciones]


def _canonicos(guion):
    return [i.canonico for i in analizar_guion(guion).invocaciones]


@pytest.mark.parametrize(
    ("guion", "esperado"),
    [
        ("rm x", "rm x"),
        ('"rm" x', "rm x"),
        ("'rm' x", "rm x"),
        ("r''m x", "rm x"),
        ('r""m x', "rm x"),
        ("\\rm x", "rm x"),
        ("$'rm' x", "rm x"),
        ("$'\\x72m' x", "rm x"),
        ("$'\\162m' x", "rm x"),
        ("$'\\u0072m' x", "rm x"),
        ("/bin/rm x", "rm x"),
        ('"/usr/bin/rm" x', "rm x"),
        ("rm.exe x", "rm x"),
        ("C:/tools/RM.EXE x", "RM x"),
        ("rm \"a b\" 'c d' e\\ f", "rm a b c d e f"),
    ],
)
def test_el_programa_y_las_palabras_se_leen_sin_comillas(guion, esperado):
    assert _canonicos(guion) == [esperado]


@pytest.mark.parametrize(
    "guion",
    [
        "$c x",
        '"$c" x',
        "${programa} x",
        "$(cual rm) x",
        "`cual rm` x",
        "/bin/r? x",
        "/bin/r* x",
    ],
)
def test_un_programa_que_solo_se_sabe_al_ejecutar_es_dinamico(guion):
    analisis = analizar_guion(guion)
    assert analisis.dinamico is True
    assert analisis.invocaciones[0].programa is None
    assert analisis.invocaciones[0].canonico is None


@pytest.mark.parametrize("guion", ["{rm,ls} x", "rm x; (", "sh -c 'rm x; ('"])
def test_lo_que_no_parsea_limpio_no_se_da_por_visto(guion):
    assert analizar_guion(guion).dinamico is True


def test_un_programa_que_se_ve_no_es_dinamico_aunque_sus_argumentos_no():
    analisis = analizar_guion('git log "$rama" *.py')
    assert analisis.dinamico is False
    assert [p.literal for p in analisis.invocaciones[0].palabras] == [
        True,
        False,
        False,
    ]


def test_las_palabras_dicen_si_son_literales():
    [invocacion] = analizar_guion("cat fijo 'fijo' \"fijo\" $var *.py").invocaciones
    assert invocacion.palabras == (
        Palabra("fijo", True),
        Palabra("fijo", True),
        Palabra("fijo", True),
        Palabra("$var", False),
        Palabra("*.py", False),
    )


@pytest.mark.parametrize(
    ("guion", "interior"),
    [
        ("sh -c 'rm x'", "rm x"),
        ('sh -c "rm x"', "rm x"),
        ("bash -lc 'rm x'", "rm x"),
        ("bash -xec 'rm x'", "rm x"),
        ("zsh -c 'rm x'", "rm x"),
        ("FOO=1 sh -c 'rm x'", "rm x"),
        ("eval 'rm x'", "rm x"),
        ("eval rm x", "rm x"),
        ("pwsh -Command 'rm x'", "rm x"),
        ("pwsh -NoProfile -c 'rm x'", "rm x"),
        ("powershell -command rm x", "rm x"),
        ("PWSH -COMMAND 'rm x'", "rm x"),
        ('cmd /c "rm x"', "rm x"),
        ("cmd /C rm x", "rm x"),
        ("cmd /k rm x", "rm x"),
    ],
)
def test_se_baja_al_guion_anidado(guion, interior):
    assert interior in _canonicos(guion)


def test_se_baja_al_guion_codificado_de_powershell():
    codificado = base64.b64encode("Remove-Item x".encode("utf-16-le")).decode()
    assert "Remove-Item x" in _canonicos(f"pwsh -EncodedCommand {codificado}")
    assert "Remove-Item x" in _canonicos(f"pwsh -enc {codificado}")
    assert "Remove-Item x" in _canonicos(f"powershell -e {codificado}")


def test_un_guion_codificado_que_no_se_decodifica_es_dinamico():
    assert analizar_guion("pwsh -EncodedCommand !!!").dinamico is True


def test_se_baja_a_varios_niveles():
    assert "rm x" in _canonicos("sh -c \"sudo bash -c 'rm x'\"")


def test_un_guion_sin_menos_c_no_baja_a_nada():
    analisis = analizar_guion("sh script.sh")
    assert [i.programa for i in analisis.invocaciones] == ["sh"]
    assert analisis.dinamico is False


def test_el_guion_de_un_menos_c_dinamico_es_dinamico():
    assert analizar_guion('sh -c "$guion"').dinamico is True
    assert analizar_guion('sh -c "rm $x"').dinamico is False
    assert "rm $x" in _canonicos('sh -c "rm $x"')


@pytest.mark.parametrize(
    ("guion", "interior"),
    [
        ("sudo rm x", "rm x"),
        ("sudo -u root -g wheel rm x", "rm x"),
        ("sudo -E FOO=1 rm x", "rm x"),
        ("doas rm x", "rm x"),
        ("env rm x", "rm x"),
        ("env -i FOO=1 BAR=2 rm x", "rm x"),
        ("env -u HOME rm x", "rm x"),
        ("env -S 'rm x'", "rm x"),
        ("nohup rm x", "rm x"),
        ("exec rm x", "rm x"),
        ("command rm x", "rm x"),
        ("time -p rm x", "rm x"),
        ("nice -n 5 rm x", "rm x"),
        ("nice -5 rm x", "rm x"),
        ("timeout 10 rm x", "rm x"),
        ("timeout -s KILL 10 rm x", "rm x"),
        ("xargs rm", "rm {}"),
        ("xargs -n 1 -I {} rm {}", "rm {} {}"),
        ("find . -exec rm {} \\;", "rm {}"),
        ("find . -execdir rm -f {} +", "rm -f {}"),
        ("find . -name a -ok rm {} \\;", "rm {}"),
    ],
)
def test_se_ve_el_comando_que_envuelve_otro(guion, interior):
    assert interior in _canonicos(guion)


def test_un_envoltorio_sin_comando_no_inventa_nada():
    for guion in ("sudo", "env", "env FOO=1", "timeout 5", "nice -n 5"):
        assert _programas(guion) == [guion.split()[0]]


def test_el_programa_dinamico_dentro_de_un_envoltorio_es_dinamico():
    assert analizar_guion("sudo $c x").dinamico is True
    assert analizar_guion('find . -exec "$c" {} \\;').dinamico is True


def test_se_ven_los_comandos_de_las_sustituciones_y_las_tuberias():
    assert _programas("echo $(rm x) | cat; ls") == ["echo", "rm", "cat", "ls"]


def test_las_redirecciones_de_entrada_y_salida_se_recogen_en_cualquier_comando():
    analisis = analizar_guion("python < .env > salida.txt 2>> errores.txt &> todo")
    assert analisis.lecturas == (Palabra(".env", True),)
    assert analisis.escrituras == (
        Palabra("salida.txt", True),
        Palabra("errores.txt", True),
        Palabra("todo", True),
    )


def test_redirigir_a_un_fichero_con_ampersand_escribe_el_fichero():
    # `>& fichero` manda salida y errores al fichero; `2>&1` solo copia un
    # descriptor y `>&-` cierra uno: no escriben nada.
    analisis = analizar_guion("ls >& todo.txt; ls 2>&1; ls >&2; ls 2>&-; ls >&-")
    assert analisis.escrituras == (Palabra("todo.txt", True),)


def test_las_redirecciones_de_un_guion_anidado_tambien_cuentan():
    analisis = analizar_guion("sh -c 'cat < .env'")
    assert analisis.lecturas == (Palabra(".env", True),)


def test_una_redireccion_con_expansion_no_es_literal():
    [lectura] = analizar_guion('cat < "$FICHERO"').lecturas
    assert lectura.literal is False


def test_la_entrada_que_no_codifica_no_rompe_y_es_dinamica():
    analisis = analizar_guion("echo \ud800")
    assert analisis.dinamico is True
    assert analisis.invocaciones == ()


def test_la_palabra_conserva_como_se_escribio_para_las_rutas_de_windows():
    # Bash lee las barras invertidas como escapes y las quita; el terminal de
    # Windows las usa como separador de ruta.
    [invocacion] = analizar_guion("type C:\\Users\\yo\\.env").invocaciones
    [ruta] = invocacion.palabras
    assert ruta.texto == "C:Usersyo.env"
    assert ruta.crudo == "C:\\Users\\yo\\.env"
    assert ruta.formas == (ruta.texto, ruta.crudo)


def test_las_formas_no_se_repiten_y_entre_comillas_dobles_las_barras_se_quedan():
    [invocacion] = analizar_guion('type "C:\\Users\\yo\\.env" plano').invocaciones
    ruta, plano = invocacion.palabras
    assert ruta.formas == ("C:\\Users\\yo\\.env",)
    assert plano.formas == ("plano",)


def test_lo_que_la_gramatica_parte_pegado_es_una_sola_palabra():
    [invocacion] = analizar_guion("gc $HOME\\.config\\.env").invocaciones
    [ruta] = invocacion.palabras
    assert ruta.crudo == "$HOME\\.config\\.env"
    assert ruta.literal is False
    [invocacion] = analizar_guion("echo a b").invocaciones
    assert [p.texto for p in invocacion.palabras] == ["a", "b"]
