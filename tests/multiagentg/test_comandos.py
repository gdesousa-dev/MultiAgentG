"""Motor de plantillas puro: args, shell, @ficheros y frontmatter."""

from multiagentg.application import comandos


def test_sustituir_args():
    assert (
        comandos.sustituir("hola $1 y $2 ($ARGUMENTS)", ["a", "b"])
        == "hola a y b (a b)"
    )


def test_bloques_shell_y_referencias():
    p = "log:!`git log --oneline -3` mira @src/a.py y @docs/x.md fin"
    assert comandos.bloques_shell(p) == ["git log --oneline -3"]
    assert comandos.referencias_fichero(p) == ["src/a.py", "docs/x.md"]


def test_parsear_frontal():
    texto = "---\ndescription: Hace X\nagent: build\n---\nCuerpo $1"
    desc, agente, modelo, cuerpo = comandos.parsear_frontal(texto)
    assert (desc, agente, modelo, cuerpo) == ("Hace X", "build", "", "Cuerpo $1")


def test_sin_frontal_pasa_limpio():
    assert comandos.parsear_frontal("plano") == ("", "", "", "plano")
