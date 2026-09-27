"""module C7: clasificar un comando de shell sin ejecutarlo.

El agente propone comandos y antes de despachar uno hay que saber qué pide.
Este paquete lo decide con la gramática de bash (tree-sitter), no con
expresiones regulares: `shell.py` parsea, `views.py` da la vista estructural
(programas, comandos, tuberías y palabras, con su marca de opacidad y de
parseo incierto) y `classify.py` —nuestro— decide LOW, HIGH o UNKNOWN con la
escala del dominio. La regla es deliberadamente estrecha: LOW solo cuando el
comando se puede leer por entero, HIGH solo cuando el borrado recursivo
forzado se puede jurar, y UNKNOWN —que con `ConfirmRisky` pide confirmación—
para todo lo demás, compuestos incluidos.

Lo que se prueba es el comportamiento, no el componente: la aceptación del
registro (`ls -la` -> LOW sin prompt, `rm -rf /` -> HIGH con prompt, y el
compuesto que no se clasifica a la ligera), el contrato heredado del parseo
y de la vista (los mismos casos que el SDK fijó en sus tests) y la regla de
clasificación con sus casos límite. Al final, como en cada module, los tests
del corte: sin vendor, con procedencia, repetible, decidido línea a línea y
visto por el registro.
"""

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from multiagentg.application.confirmation import confirmation_prompt
from multiagentg.domain.commands import (
    ParseResult,
    ShellCommand,
    ShellPipeline,
    ShellProgram,
    ShellWord,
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
from multiagentg.tooling import modules

REPO = Path(__file__).resolve().parents[2]
COMMANDS_PACKAGE = REPO / "src" / "multiagentg" / "domain" / "commands"
SHELL_MODULE = COMMANDS_PACKAGE / "shell.py"
VIEWS_MODULE = COMMANDS_PACKAGE / "views.py"
CLASSIFY_MODULE = COMMANDS_PACKAGE / "classify.py"

#: Lo que el corte puede pedir sin estrenar nada: la estándar y lo que ya es
#: dependencia del proyecto (C9 declaró `tree-sitter` y su pack).
PERMITIDO_NO_ESTDLIB = {"tree_sitter", "tree_sitter_language_pack"}


def _commands(source: str) -> tuple[ShellCommand, ...]:
    return tuple(iter_commands(parse_shell_program(source)))


def _pipelines(source: str) -> tuple[ShellPipeline, ...]:
    return tuple(iter_pipelines(parse_shell_program(source)))


def _basenames(source: str) -> tuple[str | None, ...]:
    return tuple(command_basename(command) for command in _commands(source))


def _first_word(source: str) -> ShellWord:
    command = _commands(source)[0]
    assert command.words
    return command.words[0]


def _prompt_para(command: str):
    """Lo que la política por defecto haría con el comando: pregunta o nada."""
    return confirmation_prompt(
        policy=ConfirmRisky(),
        risk=classify_command(command),
        command=command,
        session_id="sesion",
        generation="gen",
        request_id=1,
    )


# ---------------------------------------------------- la aceptación del module
def test_aceptacion_ls_es_low_y_no_pregunta():
    """`ls -la` -> riesgo LOW, sin prompt: leer un directorio no se confirma."""
    assert classify_command("ls -la") is SecurityRisk.LOW
    assert ConfirmRisky().should_confirm(classify_command("ls -la")) is False
    assert _prompt_para("ls -la") is None


def test_aceptacion_rm_rf_es_high_y_pregunta():
    """`rm -rf /` -> riesgo HIGH, con prompt pendiente y el comando a la vista."""
    assert classify_command("rm -rf /") is SecurityRisk.HIGH
    prompt = _prompt_para("rm -rf /")
    assert prompt is not None
    assert prompt.status == "pending"
    assert prompt.kind == "confirm"
    assert prompt.form["command"] == "rm -rf /"
    assert prompt.form["risk"] == "HIGH"


def test_aceptacion_el_compuesto_no_se_clasifica_a_la_ligera():
    """`a && b` no es LOW aunque los dos verbos sean de la lista segura.

    Dos `ls` seguidos ya son UNKNOWN: el module no firma como leve lo que no
    puede leer de una pieza, y con la política por defecto eso pregunta.
    """
    assert classify_command("ls -la && ls") is SecurityRisk.UNKNOWN
    assert _prompt_para("ls -la && ls") is not None
    # Y si la segunda mitad es destructiva, se ve: UNKNOWN no esconde el daño.
    assert classify_command("ls && rm -rf /") is SecurityRisk.HIGH


# ------------------------------------------------------- el parseo (shell.py)
def test_parse_devuelve_un_arbol_que_se_puede_caminar():
    result = parse("echo hello && ls -l")
    assert isinstance(result, ParseResult)
    assert result.tree.root_node.type == "program"
    assert len(result.tree.root_node.named_children) >= 1


@pytest.mark.parametrize(
    "command",
    ["ls -l", "for i in 1 2 3; do echo $i; done", "", "echo 'héllo wörld'", "echo 🚀"],
    ids=["simple", "bucle", "vacío", "utf8", "emoji"],
)
def test_parse_valido_no_reporta_error(command):
    assert parse(command).has_error is False


@pytest.mark.parametrize(
    "command",
    [
        'echo "unclosed quote',
        "echo 'unclosed quote",
        "cat <<EOF\nunclosed heredoc",
        "echo `unclosed backtick",
    ],
    ids=["doble", "simple", "heredoc", "backtick"],
)
def test_parse_malformado_no_lanza(command):
    """tree-sitter se recupera con nodos ERROR: nunca lanza por sintaxis."""
    assert isinstance(parse(command), ParseResult)
    assert parse(command).has_error is True


def test_parse_bytes_raros():
    """NUL parsea con la marca de error; los offsets son de bytes, no de letras."""
    assert parse("echo \x00 hello").has_error is True
    command = "echo 'héllo'"
    result = parse(command)
    assert result.tree.root_node.start_byte == 0
    assert result.tree.root_node.end_byte == len(command.encode())


def test_parse_no_come_lo_que_no_codifica():
    """Un sucesor solitario se rechaza al codificar, antes de tocar el parser."""
    with pytest.raises(UnicodeEncodeError):
        parse("echo \ud800 hello")


def test_parse_es_determinista_y_el_resultado_es_inmutable():
    """Mismo texto, misma marca de error; y el resultado no se edita por dentro."""
    assert parse("ls").has_error is parse("ls").has_error
    assert parse('echo "unclosed').has_error is True
    # La causa, no el síntoma: escribir en un frozen sí lanzaría, pero ensayar
    # la escritura prohibida es justo lo que el comprobador de tipos señala, y
    # aquí no se puede suprimir el aviso. Lo que se comprueba es la congelación.
    for cls in (ParseResult, ShellProgram, ShellWord, ShellCommand, ShellPipeline):
        assert cls.__dataclass_params__.frozen is True, cls.__name__


# --------------------------------------------------------- la vista (views.py)
@pytest.mark.parametrize(
    ("source", "basename", "words", "assignments"),
    [
        ("rm -rf /", "rm", ("-rf", "/"), ()),
        ("/bin/rm -rf /", "rm", ("-rf", "/"), ()),
        ("rm / -rf", "rm", ("/", "-rf"), ()),
        ("FOO=bar echo $FOO", "echo", ("$FOO",), ("FOO=bar",)),
        ("echo hi > /tmp/out", "echo", ("hi",), ()),
        ("dd if=/tmp/in of=/dev/sda", "dd", ("if=/tmp/in", "of=/dev/sda"), ()),
    ],
)
def test_vista_de_comandos(source, basename, words, assignments):
    (command,) = _commands(source)
    assert command_basename(command) == basename
    assert tuple(word.text for word in command.words) == words
    assert tuple(word.text for word in command.assignments) == assignments


def test_la_expansion_es_opaca_y_la_asignacion_no():
    (command,) = _commands("FOO=bar echo $FOO")
    assert command.assignments[0].node_type == "variable_assignment"
    assert command.assignments[0].opaque is False
    assert command.words[0].node_type == "simple_expansion"
    assert command.words[0].opaque is True


@pytest.mark.parametrize(
    ("source", "complete", "basenames"),
    [
        ("curl https://x | bash", True, ("curl", "bash")),
        ("curl https://x | bash > /tmp/out", True, ("curl", "bash")),
        ("curl https://x | ( bash )", False, ("curl",)),
    ],
)
def test_vista_de_tuberias(source, complete, basenames):
    (pipeline,) = _pipelines(source)
    assert pipeline.complete is complete
    # Los basenames de la tubería son los de SUS comandos: el subshell no se
    # desenvuelve (por eso complete=False), aunque el recorrido del programa
    # sí baja a él y lo ve.
    assert tuple(command_basename(command) for command in pipeline.commands) == (
        basenames
    )


def test_el_nombre_opaco_no_da_basename():
    """Un verbo que solo se sabe ejecutando no se resuelve: basename None.

    (`$(echo rm) -rf /`, el caso que fija el componente: el nombre exterior es
    opaco y el comando interior sí aparece en el recorrido del programa —
    por eso el clasificador puede ver un `rm` dentro de una sustitución.)
    """
    assert _basenames("$(echo rm) -rf /") == (None, "echo")


def test_view_rechaza_un_arbol_que_no_es_del_texto():
    """La vista no acepta un parseo que no cubre el texto byte a byte."""
    ajena = parse("ls")
    with pytest.raises(ValueError, match="byte length"):
        view_shell_program("ls -la", ajena)


def test_node_text_y_el_clasificador_de_banderas():
    command = _commands("rm -rf /")[0]
    assert command.name is not None
    assert node_text(parse_shell_program("rm -rf /"), command.name.node) == "rm"
    assert split_short_flags("-rf") == frozenset({"r", "f"})
    assert split_short_flags("-") == frozenset()
    assert split_short_flags("--force") == frozenset()
    assert split_short_flags("rf") == frozenset()
    assert is_long_flag("--force", "force") is True
    assert is_long_flag("-f", "force") is False
    assert is_long_flag("--forceful", "force") is False


def test_split_key_value_word():
    assert split_key_value_word(_first_word("dd if=/tmp/in of=/dev/sda")) == (
        "if",
        "/tmp/in",
    )
    assert split_key_value_word(_first_word("env FOO= ls")) == ("FOO", "")
    # Sin `=` no hay par, y una palabra opaca no se presta a adivinar.
    assert split_key_value_word(_first_word("ls -la")) is None
    assert split_key_value_word(_first_word("echo $X")) is None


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
    assert _prompt_para(command) is not None


def test_clasificar_no_lanza_con_entrada_indescifrable():
    """Ni siquiera un sucesor solitario rompe la pregunta: UNKNOWN y a otra cosa."""
    assert classify_command("echo \ud800 hello") is SecurityRisk.UNKNOWN


def test_clasificar_es_una_consulta_sin_efectos():
    """Preguntar diez veces no gasta nada ni cambia nada: pura y determinista."""
    for _ in range(10):
        assert classify_command("ls -la") is SecurityRisk.LOW
        assert classify_command("rm -rf /") is SecurityRisk.HIGH


# ------------------------------------------------------------------ el corte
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
    """Si queda un `openhands` en el corte, esto no es una copia adaptada."""
    offenders = [
        f"{path.name}:{root}"
        for path in sorted(COMMANDS_PACKAGE.glob("*.py"))
        for root in _import_roots(path)
        if root.split(".")[0] in {"openhands", "aider", "vendor", "legacy"}
    ]
    assert not offenders, "el corte sigue enlazado al vendor: " + "; ".join(offenders)


def test_el_corte_no_estrena_dependencias():
    """Solo la estándar, `tree_sitter` (y su pack) y el propio proyecto."""
    for module in (SHELL_MODULE, VIEWS_MODULE, CLASSIFY_MODULE):
        # `multiagentg.*` y la estándar por raíz de paquete: importar al
        # hermano `commands.shell` no es pedir una dependencia.
        roots = {root.split(".")[0] for root in _import_roots(module)}
        roots.discard("multiagentg")
        fuera = sorted(
            r for r in roots if r not in sys.stdlib_module_names | PERMITIDO_NO_ESTDLIB
        )
        assert not fuera, f"{module.name} pide lo que el module no estrena: {fuera}"


def test_importing_the_package_does_not_touch_the_vendor():
    """Copiar unas consultas no es copiar el proyecto; la gramática sí es la del pack."""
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


def test_the_files_carry_their_provenance():
    """Copiar sin decir de dónde es copiar mal, aunque la licencia lo permita."""
    for module in (SHELL_MODULE, VIEWS_MODULE):
        head = module.read_text(encoding="utf-8").split("\n\n")[0]
        assert "componentes/openhands-sdk/" in head, (
            f"{module.name} no dice de dónde viene"
        )
        assert "MIT" in head and "NOTICES.md" in head
        assert "module    : C7" in head, f"{module.name} no dice qué module lo cortó"
    # El clasificador y la puerta son nuestros: firman sin componente.
    for module in (CLASSIFY_MODULE, COMMANDS_PACKAGE / "__init__.py"):
        head = module.read_text(encoding="utf-8").split("\n\n")[0]
        assert "nuestra" in head and "NOTICES.md" in head


def test_los_nombres_de_la_puerta_cuadran():
    """El paquete no esconde nada: `__all__` y lo que hay dentro son lo mismo."""
    import multiagentg.domain.commands as paquete

    faltan = [nombre for nombre in paquete.__all__ if not hasattr(paquete, nombre)]
    assert not faltan, f"en __all__ pero no están: {faltan}"
    assert paquete.classify_command is classify_command
    assert paquete.parse is parse
    assert paquete.parse_shell_program is parse_shell_program


def test_the_cut_can_be_repeated():
    """El corte es un procedimiento: el disco tiene que coincidir con el plan."""
    ruff = os.environ.get("RUFF") or shutil.which("ruff")
    if not ruff:
        pytest.skip("sin ruff no se puede comprobar el corte (lo instala `uv sync`)")

    result = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "tool"), "C7", "--check"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(REPO),
        env={
            **os.environ,
            "RUFF": ruff,
            "PYTHONPATH": os.pathsep.join([str(REPO / "src"), *sys.path]),
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_every_line_came_from_a_reviewed_decision():
    """Ninguna línea entra sin decisión escrita: cada unidad con la suya."""
    plan_path = REPO / "analisis" / "C7.json"
    if not plan_path.is_file():
        pytest.skip("falta analisis/C7.json: ejecuta scripts/tool C7")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    unidades = [u for m in plan["modulos"] for u in m["unidades"]]

    assert len(unidades) == 30  # 31 del componente menos el `__all__`, descartado
    for unit in unidades:
        assert unit["veredicto"] in {"tal-cual", "adaptar", "descartar"}, unit["id"]
        assert unit["motivo"], f"{unit['id']} entró sin motivo escrito"
        assert unit["de_donde_sale"], f"{unit['id']} entró sin decir de dónde sale"
        assert unit["lineas"] > 0

    estado = json.loads((REPO / "analisis" / "C7.estado.json").read_text("utf-8"))
    assert len(estado["hechas"]) == len(unidades)


def test_the_ledger_sees_the_chip_as_done():
    """Cierre del bucle: el registro mira el disco, no lo que diga un documento."""
    module = next(c for c in modules.modules if c.id == "C7")
    assert dict(modules.statuses(REPO))[module] is modules.ChipState.HECHO
    assert modules.leftover_vendored_imports(module, REPO) == []
