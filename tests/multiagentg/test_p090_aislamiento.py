import os
import subprocess

from multiagentg.infrastructure import git_seguro


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    env = dict(os.environ)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    return repo


def test_los_ayudantes_de_transporte_no_corren(tmp_path):
    """Un ayudante colocado en la config del repo y en la global no se ejecuta."""
    repo = _repo(tmp_path)
    marca = tmp_path / "marca-ayudante.txt"
    # La config del repo: lo que el agente puede escribir.
    subprocess.run(
        ["git", "-C", str(repo), "config", "core.sshCommand", f"echo x > {marca}"],
        check=True,
    )
    # La config global del usuario: la que mide P-090.
    global_cfg = tmp_path / "gitconfig"
    global_cfg.write_text(
        "[core]\n\taskCommand = no-existe\n"
        f"[credential]\n\thelper = !echo helper > {marca}\n",
        encoding="utf-8",
    )
    argv = ["git", "-C", str(repo), "status", "--porcelain"]
    entorno = dict(os.environ)
    entorno["GIT_CONFIG_GLOBAL"] = str(global_cfg)
    entorno.pop("GIT_CONFIG_NOSYSTEM", None)

    lista = git_seguro.endurecer(argv, cwd=str(repo), env=entorno)

    assert not marca.exists(), "un ayudante de la config corrio"
    texto = " ".join(lista)
    assert "credential.helper=" in texto
    assert "core.sshCommand=" in texto


def test_el_lanzamiento_del_vendor_no_ve_la_config_global(tmp_path):
    """El envoltorio del vendor quita del entorno la config global y de sistema."""
    import types

    llamadas = []

    class Falso:
        def run(self, args, *a, **kw):
            llamadas.append((list(args), dict(kw.get("env") or {})))
            return types.SimpleNamespace(returncode=0)

    falso = Falso()

    class ModuloConRun(types.ModuleType):
        """Un módulo real que declara `run`: el tipo del puerto es `ModuleType`.

        `ty` no resuelve un atributo que el tipo no declara, y es justo lo que
        esta prueba quiere que se siga comprobando: que el envoltorio recibe un
        módulo de verdad y no un `SimpleNamespace` con lo que le hace falta.
        """

        run: object

    # El tipo del puerto es un módulo: `ty` lo comprueba, así que la prueba
    # usa uno de verdad en vez de un `SimpleNamespace`.
    modulo_real = ModuloConRun("subprocess_falso")
    modulo_real.run = falso.run
    modulo = git_seguro._SubprocessSeguro(modulo_real)
    entorno = {"PATH": os.environ.get("PATH", ""), "GIT_CONFIG_GLOBAL": "/tmp/usuario"}
    modulo.run(["git", "status"], env=entorno)

    _, entorno_usado = llamadas[0]
    assert entorno_usado["GIT_CONFIG_NOSYSTEM"] == "1"
    assert entorno_usado["GIT_CONFIG_GLOBAL"] != "/tmp/usuario"
    assert entorno_usado["GIT_CONFIG_GLOBAL"] == git_seguro._config_global_vacia()
    assert "GIT_CONFIG_PARAMETERS" not in entorno_usado
    # El resto del entorno se conserva.
    assert entorno_usado["PATH"] == os.environ.get("PATH", "")


def test_la_config_global_vacia_existe_y_esta_vacia(tmp_path):
    ruta = git_seguro._config_global_vacia()
    assert os.path.exists(ruta)
    with open(ruta, encoding="utf-8") as f:
        assert f.read().strip() == ""


def test_la_rama_por_defecto_se_lee_solo_de_las_referencias_locales(tmp_path):
    """Sin `origin/HEAD`, la rama por defecto sale de `refs/remotes/origin/*`."""
    repo = _repo(tmp_path)
    (repo / "uno.txt").write_text("hola\n", encoding="utf-8")
    env = dict(os.environ)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_AUTHOR_NAME"] = env["GIT_COMMITTER_NAME"] = "prueba"
    env["GIT_AUTHOR_EMAIL"] = env["GIT_COMMITTER_EMAIL"] = "prueba@local"
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "-m", "uno"], check=True, env=env
    )
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"],
        check=True,
        env=env,
    )
    from multiagentg.infrastructure.git import utils

    assert utils._get_remote_default_branch(str(repo)) == "main"
