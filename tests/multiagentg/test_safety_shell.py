"""Clasificar un comando de shell sin ejecutarlo.

El agente propone comandos y antes de despachar uno hay que saber qué pide.
Este paquete lo decide con la gramática de bash (tree-sitter), no con
expresiones regulares: `shell.py` parsea, `views.py` da la vista estructural
(programas, comandos, tuberías y palabras, con su marca de opacidad y de
parseo incierto) y `classify.py` decide LOW, HIGH o UNKNOWN con la
escala del dominio. La regla es deliberadamente estrecha: LOW solo cuando el
comando se puede leer por entero, HIGH solo cuando el borrado recursivo
forzado se puede jurar, y UNKNOWN —que con `ConfirmRisky` pide confirmación—
para todo lo demás, compuestos incluidos.

Lo que se prueba es el comportamiento: los casos de aceptación (`ls -la` ->
LOW sin pregunta, `rm -rf /` -> HIGH con pregunta, y el compuesto que no se
clasifica a la ligera), el contrato del parseo y de la vista, y la regla de
clasificación con sus casos límite. Al final, la estructura: sin vendor y
repetible.
"""

import ast
import dataclasses
import os
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.domain.commands import (
    ParseResult,
    ShellCommand,
    ShellPipeline,
    ShellProgram,
    classify_command,
    command_basename,
    is_long_flag,
    iter_commands,
    iter_pipelines,
    node_text,
    parse,
    parse_shell_program,
    split_key_value_word,
    split_short_flags,
    view_shell_program,
)
from multiagentg.domain.risk import ConfirmRisky, SecurityRisk

REPO = Path(__file__).resolve().parents[2]
COMMANDS_PACKAGE = REPO / "src" / "multiagentg" / "domain" / "commands"
SHELL_MODULE = COMMANDS_PACKAGE / "shell.py"
VIEWS_MODULE = COMMANDS_PACKAGE / "views.py"
CLASSIFY_MODULE = COMMANDS_PACKAGE / "classify.py"

#: Lo que el paquete puede importar sin estrenar dependencias: la estándar y lo
#: que ya es dependencia del proyecto (`tree-sitter` y su pack).
PERMITIDO_NO_ESTDLIB = {"tree_sitter", "tree_sitter_language_pack"}


def _read(source: str) -> ShellProgram:
    return parse_shell_program(source)


def _sole_command(source: str) -> ShellCommand:
    (command,) = iter_commands(_read(source))
    return command


def _sole_pipeline(source: str) -> ShellPipeline:
    (pipeline,) = iter_pipelines(_read(source))
    return pipeline


def _spelled(command: ShellCommand) -> list[str]:
    """The command as its name and words were written."""
    assert command.name is not None
    return [command.name.text, *(word.text for word in command.words)]


def _pregunta(command: str) -> bool:
    """Lo que la política por defecto haría con el comando: preguntar o nada."""
    return ConfirmRisky().should_confirm(classify_command(command))


# --------------------------------------------------------- la aceptación
def test_aceptacion_ls_es_low_y_no_pregunta():
    """`ls -la` -> riesgo LOW, sin pregunta: leer un directorio no se confirma."""
    assert classify_command("ls -la") is SecurityRisk.LOW
    assert ConfirmRisky().should_confirm(classify_command("ls -la")) is False


def test_aceptacion_rm_rf_es_high_y_pregunta():
    """`rm -rf /` -> riesgo HIGH, y la política por defecto pide confirmación."""
    assert classify_command("rm -rf /") is SecurityRisk.HIGH
    assert _pregunta("rm -rf /") is True


def test_aceptacion_el_compuesto_no_se_clasifica_a_la_ligera():
    """`a && b` no es LOW aunque los dos verbos sean de la lista segura.

    Dos `ls` seguidos ya son UNKNOWN: el clasificador no firma como leve lo que no
    puede leer de una pieza, y con la política por defecto eso pregunta.
    """
    assert classify_command("ls -la && ls") is SecurityRisk.UNKNOWN
    assert _pregunta("ls -la && ls") is True
    # Y si la segunda mitad es destructiva, se ve: UNKNOWN no esconde el daño.
    assert classify_command("ls && rm -rf /") is SecurityRisk.HIGH


# --------------------------------------------------------- reading the text
@pytest.mark.parametrize(
    "source",
    [
        "git status --short",
        'while read -r line; do printf %s "$line"; done',
        "",
        "printf 'año €'",
        "touch \U0001f4a1.md",
    ],
    ids=["plain", "loop", "empty", "non-ascii", "emoji"],
)
def test_well_formed_text_parses_as_a_bash_program_without_error(source):
    result = parse(source)
    assert isinstance(result, ParseResult)
    assert result.tree.root_node.type == "program"
    assert result.has_error is False


@pytest.mark.parametrize(
    "source",
    [
        'grep "TODO src',
        "awk '{print $1}",
        "tee notes <<STOP\nfirst line",
        "kill `pidof server",
        "head \x00 -1",
        "head\x00 -1",
    ],
    ids=[
        "double-quote",
        "single-quote",
        "here-document",
        "backtick",
        "nul",
        "nul-in-a-word",
    ],
)
def test_broken_text_is_flagged_and_never_raises(source):
    assert parse(source).has_error is True


def test_the_tree_measures_the_text_in_utf8_bytes():
    source = "du -sh ~/música/\U0001f3b5"
    assert parse(source).tree.root_node.end_byte == len(source.encode("utf-8"))


def test_a_lone_surrogate_cannot_be_encoded():
    with pytest.raises(UnicodeEncodeError):
        parse("head \udc80")


@pytest.mark.parametrize("source", ["sort -u names", "sort -u 'names"])
def test_reading_the_same_text_twice_gives_the_same_flag(source):
    first = parse(source).has_error
    parse("unrelated (")
    assert parse(source).has_error is first


def test_what_the_reading_returns_cannot_be_rewritten():
    program = _read("tail -f app.log | grep WARN")
    (pipeline,) = iter_pipelines(program)
    command = pipeline.commands[0]
    for value in (program.parse_result, program, command.words[0], command, pipeline):
        for field in dataclasses.fields(value):
            with pytest.raises(dataclasses.FrozenInstanceError):
                setattr(value, field.name, None)


# ------------------------------------------------------- the structural view
def test_words_stay_in_the_order_they_were_written():
    command = _sole_command("tar -c src -f out.tar docs --verbose")
    assert _spelled(command) == [
        "tar",
        "-c",
        "src",
        "-f",
        "out.tar",
        "docs",
        "--verbose",
    ]


def test_a_redirected_stage_leaves_the_pipeline_complete():
    pipeline = _sole_pipeline("journalctl -u web 2>errors.txt | tail -n 5 >last.txt")
    assert pipeline.complete is True
    assert [_spelled(command) for command in pipeline.commands] == [
        ["journalctl", "-u", "web"],
        ["tail", "-n", "5"],
    ]


def test_a_subshell_stage_leaves_the_pipeline_incomplete_and_unlisted():
    pipeline = _sole_pipeline("make | (tee build.log)")
    assert pipeline.complete is False
    assert [_spelled(command) for command in pipeline.commands] == [["make"]]


def test_a_substituted_name_hides_the_program_but_not_the_inner_command():
    outer, inner = iter_commands(_read("$(which python3) -V"))
    assert command_basename(outer) is None
    assert _spelled(inner) == ["which", "python3"]


def test_a_tree_of_another_text_is_refused():
    with pytest.raises(ValueError, match="byte length"):
        view_shell_program("uptime", parse("uptime --since"))


def test_node_text_reads_a_node_by_its_byte_offsets():
    program = _read("echo ñandú; wc -c")
    last = list(iter_commands(program))[-1]
    assert last.name is not None
    assert node_text(program, last.name.node) == "wc"


# ----------------------------------------------------------- reading a word
@pytest.mark.parametrize(
    ("text", "flags"),
    [("-xzv", "xzv"), ("-", ""), ("--force", ""), ("force", "")],
)
def test_only_a_cluster_gives_short_flags(text, flags):
    assert split_short_flags(text) == frozenset(flags)


@pytest.mark.parametrize(
    ("text", "matches"),
    [("--prune", True), ("-p", False), ("--prune-empty", False), ("prune", False)],
)
def test_a_long_flag_is_matched_exactly(text, matches):
    assert is_long_flag(text, "prune") is matches


def test_a_key_may_have_an_empty_value():
    command = _sole_command("env LANG=")
    assert split_key_value_word(command.words[0]) == ("LANG", "")


# ----------------------------------------------------- la regla (classify.py)
@pytest.mark.parametrize(
    "command",
    ["ls", "ls -la", "ls -la ", "cat /etc/hostname", "pwd", "echo hola", "wc -l a b"],
    ids=["solo", "banderas", "espacio-final", "cat", "pwd", "echo", "wc"],
)
def test_low_solo_en_el_caso_estrecho(command):
    assert classify_command(command) is SecurityRisk.LOW


@pytest.mark.parametrize(
    "command",
    [
        "ls; id",  # dos comandos: lista
        "ls && id",  # dos comandos: y lógico
        "ls || id",  # dos comandos: o lógico
        "ls | wc -l",  # tubería
        "(ls)",  # subshell
        "{ ls; }",  # grupo
        "ls\nls",  # dos líneas: dos comandos
        "cat a > b",  # redirección: deja de leer y pasa a escribir
        "cat <<EOF\nx\nEOF",  # heredoc: el comando ya no cuelga solo
        "ls $DIR",  # expansión
        "ls *",  # comodín
        'echo "hola mundo"',  # comillas con espacio: palabra compuesta
        "echo hola~",  # tilde: expansión de home
        "echo hola`id`",  # sustitución de comando
        "FOO=bar ls",  # asignación delante del verbo
        "FOO=bar",  # ni siquiera hay comando
        "mkdir dir",  # crea: no es de solo lectura
        "cd /tmp",  # cambia el proceso
        "sudo ls",  # el verbo real va detrás de sudo
        "rm /tmp/x",  # rm sin la forma destructiva: no se jura nada
        "rm -r /tmp/x",  # recursivo sin forzar
        "rm -f /tmp/x",  # forzado sin recursivo
        "rmdir /tmp/x",  # otro verbo que borra
        "sh -c 'rm -rf /'",  # runner anidado: no se baja al script (aún)
        'echo "rm -rf /"',  # el texto citado no es un comando
        'rm -rf "$X"',  # operando opaco: no se jura HIGH
        'rm -rf "',  # no parsea limpio
        "",  # vacío
    ],
    ids=[
        "punto-y-coma",
        "y-logico",
        "o-logico",
        "tuberia",
        "subshell",
        "grupo",
        "dos-lineas",
        "redireccion",
        "heredoc",
        "expansion",
        "comodin",
        "comillas",
        "tilde",
        "sustitucion",
        "asignacion",
        "sin-comando",
        "mkdir",
        "cd",
        "sudo",
        "rm-simple",
        "rm-recursivo",
        "rm-forzado",
        "rmdir",
        "runner-anidado",
        "texto-citado",
        "operando-opaco",
        "parseo-roto",
        "vacio",
    ],
)
def test_unknown_para_todo_lo_que_no_se_puede_jurar(command):
    """UNKNOWN es la respuesta segura: pregunta bajo la política por defecto."""
    assert classify_command(command) is SecurityRisk.UNKNOWN
    assert ConfirmRisky().should_confirm(classify_command(command)) is True


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf /",
        "/bin/rm -rf /",  # con ruta: el basename manda
        "rm -r -f /",  # banderas sueltas
        "rm -fr /tmp/x",  # orden indistinto
        "rm -Rf /",  # -R también es recursivo
        "rm --recursive --force /",  # banderas largas
        "rm -r --force /",  # mezcla corta y larga
        "rm / -rf",  # el operando antes de las banderas
        "rm -rf / > /dev/null 2>&1",  # silenciado: destructivo igual
        "rm -rf / && echo hecho",  # en compuesto: el daño se ve igual
        "echo $(rm -rf /)",  # dentro de una sustitución: destructivo igual
    ],
    ids=[
        "canonico",
        "con-ruta",
        "banderas-sueltas",
        "orden-inverso",
        "recursivo-mayuscula",
        "largas",
        "mezcla",
        "operando-primero",
        "silenciado",
        "en-compuesto",
        "en-sustitucion",
    ],
)
def test_high_solo_para_el_borrado_recursivo_forzado_legible(command):
    assert classify_command(command) is SecurityRisk.HIGH
    assert _pregunta(command) is True


def test_clasificar_no_lanza_con_entrada_indescifrable():
    """Ni siquiera un sucesor solitario rompe la pregunta: UNKNOWN y a otra cosa."""
    assert classify_command("echo \ud800 hello") is SecurityRisk.UNKNOWN


def test_clasificar_es_una_consulta_sin_efectos():
    """Preguntar diez veces no gasta nada ni cambia nada: pura y determinista."""
    for _ in range(10):
        assert classify_command("ls -la") is SecurityRisk.LOW
        assert classify_command("rm -rf /") is SecurityRisk.HIGH


# ---------------------------------------------------------------- estructura
def _import_roots(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.append(node.module)
    return found


def test_no_imports_of_the_vendored_tree_left():
    """Si queda un `openhands` importado, el paquete depende del árbol vendido."""
    offenders = [
        f"{path.name}:{root}"
        for path in sorted(COMMANDS_PACKAGE.glob("*.py"))
        for root in _import_roots(path)
        if root.split(".")[0] in {"openhands", "aider", "vendor"}
    ]
    assert not offenders, "sigue enlazado al vendor: " + "; ".join(offenders)


def test_el_paquete_no_estrena_dependencias():
    """Solo la estándar, `tree_sitter` (y su pack) y el propio proyecto."""
    for module in (SHELL_MODULE, VIEWS_MODULE, CLASSIFY_MODULE):
        # `multiagentg.*` y la estándar por raíz de paquete: importar al
        # hermano `commands.shell` no es pedir una dependencia.
        roots = {root.split(".")[0] for root in _import_roots(module)}
        roots.discard("multiagentg")
        fuera = sorted(
            r for r in roots if r not in sys.stdlib_module_names | PERMITIDO_NO_ESTDLIB
        )
        assert not fuera, f"{module.name} pide dependencias nuevas: {fuera}"


def test_importing_the_package_does_not_touch_the_vendor():
    """Importar el paquete no carga el vendor; la gramática sale del pack declarado."""
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, multiagentg.domain.commands as c; "
            "mods = {m.split('.')[0] for m in sys.modules}; "
            "print(sorted(mods & {'openhands', 'rich', 'aider', 'tree_sitter_bash'}), "
            "len(c.__all__), 'tree_sitter_language_pack' in mods, sep='|')",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
        cwd=str(REPO),
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
    )
    arrastra, _, resto = probe.stdout.strip().partition("|")
    reexporta, _, pack = resto.partition("|")
    assert arrastra == "[]", f"el paquete arrastra: {probe.stdout.strip()}"
    assert reexporta == "16", f"la puerta reexporta {reexporta}, no 16"
    assert pack == "True", "la gramática no sale del pack declarado"


def test_los_nombres_de_la_puerta_cuadran():
    """El paquete no esconde nada: `__all__` y lo que hay dentro son lo mismo."""
    import multiagentg.domain.commands as paquete

    faltan = [nombre for nombre in paquete.__all__ if not hasattr(paquete, nombre)]
    assert not faltan, f"en __all__ pero no están: {faltan}"
    assert paquete.classify_command is classify_command
    assert paquete.parse is parse
    assert paquete.parse_shell_program is parse_shell_program
