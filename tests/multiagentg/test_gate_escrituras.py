"""Las reglas `edit` gobiernan también lo que el terminal escribe (P-078).

Con `edit prod/* deny` y `bypass`, la puerta daba «permitir» para
`echo x > prod/config.toml`, `tee prod/config.toml`, `cp x prod/config.toml` y
`sed -i s/a/b/ prod/config.toml`: las reglas `edit` solo gobernaban al editor de
ficheros. Ahora valen para los destinos de una redirección y para los operandos
de escritura de los comandos que crean, cambian, mueven o borran ficheros, igual
que las `read` valen para los que abren. Y las rutas protegidas (el `.env` del
estado, que lleva el token) no las escribe nada, tampoco por terminal.

Un `deny` vale en todos los modos, `bypass` incluido.
"""

import pytest

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
)
from multiagentg.domain.commands.sondas import SONDAS_UI
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla

MODOS = list(PermissionMode)
PROD = (Regla("edit", "*", "ask"), Regla("edit", "prod/*", "deny"))

HOGAR = "/home/yo"
ESTADO = f"{HOGAR}/.multiagentg"
TOKEN = f"{ESTADO}/.env"
VARIABLES = (("HOME", HOGAR), ("USERPROFILE", HOGAR), ("MULTIAGENTG_HOME", ESTADO))

#: Cada forma de escribir, crear, mover o borrar algo bajo `prod/`.
ESCRITURAS_A_PROD = [
    # Redirecciones
    "echo x > prod/config.toml",
    "echo x >> prod/config.toml",
    "echo x >prod/config.toml",
    "echo x 2> prod/config.toml",
    "echo x 1> prod/config.toml",
    "echo x &> prod/config.toml",
    "echo x &>> prod/config.toml",
    "echo x >| prod/config.toml",
    "echo x >& prod/config.toml",
    "cat a b > ./prod/config.toml",
    'echo x > "prod/config.toml"',
    "echo x > prod//config.toml",
    "echo x > ./prod/./config.toml",
    "echo x > prod/sub/../config.toml",
    "FOO=1 echo x > prod/config.toml",
    # tee
    "tee prod/config.toml",
    "tee -a prod/config.toml",
    "echo x | tee prod/config.toml",
    "echo x | tee otro.txt prod/config.toml",
    # cp, install, ln, rsync: el destino, y lo que cae dentro de un directorio
    "cp x prod/config.toml",
    "cp -f x prod/config.toml",
    "cp -r x prod/",
    "cp x prod",
    "cp a b prod/",
    "cp -t prod x",
    "cp --target-directory=prod x",
    "cp --target-directory prod x",
    "install -m 644 x prod/config.toml",
    "install -d prod/sub",
    "ln -s x prod/enlace",
    "ln -sf x prod/enlace",
    "rsync -a x/ prod/",
    # mv: el destino y también el origen, que desaparece
    "mv x prod/config.toml",
    "mv x prod/",
    "mv -t prod x",
    "mv prod/config.toml x",
    "mv prod x",
    # sed -i y las demás formas de cambiar un fichero en su sitio
    "sed -i s/a/b/ prod/config.toml",
    "sed -i.bak s/a/b/ prod/config.toml",
    "sed -ni 's/a/b/p' prod/config.toml",
    "sed -Ei s/a/b/ prod/config.toml",
    "sed --in-place s/a/b/ prod/config.toml",
    "sed --in-place=.bak s/a/b/ prod/config.toml",
    "sed -i -e s/a/b/ prod/config.toml",
    "sed -i -f guion.sed prod/config.toml",
    "dd if=x of=prod/config.toml",
    "dd of=prod/config.toml if=x bs=1k",
    "truncate -s 0 prod/config.toml",
    "truncate --size=0 prod/config.toml",
    "touch prod/config.toml",
    "touch -d '2020-01-01' prod/config.toml",
    "mkdir prod/sub",
    "mkdir -p prod/a/b",
    "shred -n 1 prod/config.toml",
    # Borrar
    "rm prod/config.toml",
    "rm -r prod",
    "rm -f prod/a prod/b",
    "rmdir prod/sub",
    "unlink prod/config.toml",
    "del prod\\config.toml",
    "Remove-Item prod/config.toml",
    "Remove-Item -Recurse prod",
    # PowerShell
    "Set-Content prod/config.toml x",
    "Set-Content -Path prod/config.toml -Value x",
    "Set-Content -Value x -LiteralPath prod/config.toml",
    "Add-Content prod/config.toml x",
    "Out-File -FilePath prod/config.toml",
    "echo x | Out-File prod/config.toml",
    "Clear-Content prod/config.toml",
    "New-Item prod/config.toml",
    "New-Item -ItemType File -Path prod/config.toml",
    "Copy-Item x -Destination prod/config.toml",
    "Copy-Item x -Dest prod/config.toml",
    "Copy-Item x prod/config.toml",
    "Move-Item x prod\\config.toml",
    "Tee-Object -FilePath prod/config.toml",
    # Descargar a un fichero
    "curl -o prod/config.toml http://ejemplo.invalid/x",
    "curl -sSo prod/config.toml http://ejemplo.invalid/x",
    "curl --output prod/config.toml http://ejemplo.invalid/x",
    "curl --output=prod/config.toml http://ejemplo.invalid/x",
    "wget -O prod/config.toml http://ejemplo.invalid/x",
    "wget --output-document=prod/config.toml http://ejemplo.invalid/x",
    # find: borrar y lanzar un comando que escribe (P-091)
    "find prod -delete",
    "find prod -name '*.tmp' -delete",
    "find . prod -delete",
    "find -L prod -type f -delete",
    "find prod -type f -exec sed -i s/a/b/ {} +",
    "find prod -name '*.toml' -exec sed -i s/a/b/ {} +",
    "find prod -exec chmod 600 {} \\;",
    "find prod -execdir rm {} \\;",
    "find prod -exec tee {} ;",
    "find prod -fprint prod/lista.txt",
    "find otro -fprint prod/lista.txt",
    # tar y unzip extraen, y tar crea su archivo
    "tar xf a.tar -C prod",
    "tar -xf a.tar -C prod",
    "tar xzvf a.tgz -C prod",
    "tar xzvf a.tgz -Cprod",
    "tar -xzf a.tar.gz --directory=prod",
    "tar --extract --file a.tar --directory prod",
    "tar --get -f a.tar -C prod",
    "tar -C prod -xf a.tar",
    "tar cf prod/salida.tar otro",
    "tar -czf prod/salida.tgz otro",
    "unzip a.zip -d prod",
    "unzip -o a.zip -d prod",
    "unzip -d prod a.zip",
    "unzip -dprod a.zip",
    "Expand-Archive -Path a.zip -DestinationPath prod",
    "Expand-Archive a.zip -Dest prod\\sub",
    "Compress-Archive -Path x -DestinationPath prod\\salida.zip",
    # perl y awk cambian ficheros en su sitio
    "perl -pi -e s/a/b/ prod/config.toml",
    "perl -i -pe s/a/b/ prod/config.toml",
    "perl -pi.bak -e s/a/b/ prod/config.toml",
    "perl -i.bak -p -e 's/a/b/' prod/config.toml",
    "perl -0777 -pi -e s/a/b/ prod/config.toml",
    "awk -i inplace '{print}' prod/config.toml",
    "gawk -i inplace '{print}' prod/config.toml",
    "gawk -iinplace '{print}' prod/config.toml",
    "gawk -i inplace -f guion.awk prod/config.toml",
    "gawk -i inplace -v a=1 '{print a}' FS=, prod/config.toml",
    "gawk --include=inplace '{print}' prod/config.toml",
    # patch, chmod, chown, chgrp
    "patch prod/config.toml < cambios.diff",
    "patch -p1 prod/config.toml < cambios.diff",
    "patch -i cambios.diff prod/config.toml",
    "patch -o prod/nuevo.toml original.toml < cambios.diff",
    "patch -d prod -p1 < cambios.diff",
    "patch --directory=prod -p1 < cambios.diff",
    "chmod 777 prod/config.toml",
    "chmod -R 755 prod",
    "chmod -R -f 600 prod",
    "chmod -x prod/config.toml",
    "chmod u+x,g-w prod/config.toml",
    "chmod --reference=ref prod/config.toml",
    "chown yo prod/config.toml",
    "chown -R yo:grupo prod",
    "chgrp grupo prod/config.toml",
    # git que reescribe rutas del árbol
    "git checkout -- prod/config.toml",
    "git checkout HEAD -- prod/config.toml",
    "git checkout HEAD~1 -- prod",
    "git restore prod/config.toml",
    "git restore --source=HEAD~1 prod/config.toml",
    "git restore -s HEAD~1 prod/config.toml",
    "git restore --worktree --staged prod/config.toml",
    "git -C prod checkout -- config.toml",
    "git -C prod restore config.toml",
    # git rm y git mv borran, y git mv además crea
    "git rm prod/config.toml",
    "git rm -rf prod",
    "git rm -- prod/config.toml",
    "git -C prod rm config.toml",
    "git mv prod/config.toml otro.toml",
    "git mv otro.toml prod/config.toml",
    "git mv otro.toml prod/",
    "git -C prod mv config.toml viejo.toml",
    # Dentro de otra forma de lanzarlo
    "sh -c 'echo x > prod/config.toml'",
    'bash -c "cp x prod/config.toml"',
    "sudo tee prod/config.toml",
    "env X=1 tee prod/config.toml",
    "echo x | sudo tee prod/config.toml",
    'pwsh -Command "Set-Content prod/config.toml x"',
    "ls && echo x > prod/config.toml",
    "echo $(echo x > prod/config.toml)",
]

#: Formas que no escriben bajo `prod/`: leerlo, nombrarlo o escribir al lado.
NO_ESCRIBEN_EN_PROD = [
    "cat prod/config.toml",
    "cat prod/config.toml > copia.toml",
    "cp prod/config.toml copia.toml",
    "cp -r prod copia",
    "cp -t copia prod/config.toml",
    "rsync -a prod/ copia/",
    "install prod/config.toml copia.toml",
    "sed -n p prod/config.toml",
    "sed s/a/b/ prod/config.toml",
    "sed -n -e 's/i/o/p' prod/config.toml",
    "grep -i a prod/config.toml",
    "dd if=prod/config.toml of=copia.toml",
    "touch -r prod/config.toml copia.toml",
    "truncate -r prod/config.toml copia.toml",
    "ln -s prod/config.toml enlace",
    "Copy-Item prod/config.toml copia.toml",
    "Copy-Item prod/config.toml -Destination copia.toml",
    "Get-Content prod/config.toml",
    "Set-Content copia.toml x",
    "curl -o copia.toml http://ejemplo.invalid/prod/x",
    "curl http://ejemplo.invalid/x -H 'X: prod/config.toml'",
    "tee copia.toml",
    "touch otro/x",
    "mkdir otro/sub",
    "echo prod/config.toml > salida.txt",
    "echo x > produccion.txt",
    "echo x > otro/prod/config.toml",
    "echo x > /dev/null",
    "ls prod",
    "ls prod 2>/dev/null",
    "mv copia.toml otra.toml",
    "rm copia.toml",
    # find que solo busca o escribe fuera
    "find prod -name x",
    "find prod -type f -print",
    "find prod -name x -exec cat {} +",
    "find prod -exec grep a {} +",
    "find prod -exec cp {} copia/ \\;",
    "find otro -delete",
    "find otro -type f -exec sed -i s/a/b/ {} +",
    "find . -name x",
    # tar y unzip que listan, leen de prod o extraen fuera
    "tar tf a.tar",
    "tar -tzf prod/a.tgz",
    "tar xf prod/a.tar -C copia",
    "tar xf a.tar -C otro",
    "tar xf a.tar -O",
    "tar cf salida.tar prod",
    "tar czf salida.tgz -C prod .",
    "unzip -l prod/a.zip",
    "unzip -t a.zip",
    "unzip -p prod/a.zip",
    "unzip prod/a.zip -d copia",
    "unzip a.zip -d otro",
    "Expand-Archive prod\\a.zip -DestinationPath copia",
    "Compress-Archive -Path prod -DestinationPath salida.zip",
    # perl y awk sin cambiar en su sitio, o cambiando otro fichero
    "perl -pe s/a/b/ prod/config.toml",
    "perl -ne print prod/config.toml",
    "perl prod/guion.pl otro",
    "awk '{print}' prod/config.toml",
    "awk -f prod/guion.awk otro",
    "gawk -i inplace '{print}' otro/config.toml",
    # patch, chmod, chown y git que tocan otra cosa, o solo el índice
    "patch otro/x < prod/cambios.diff",
    "patch --dry-run prod/config.toml < cambios.diff",
    "chmod 777 otro/x",
    "chmod 777 produccion/x",
    "chmod --reference=prod/ref otro/x",
    "chown yo otro/x",
    "chgrp grupo otro/x",
    "git checkout otra",
    "git checkout -b nueva",
    "git checkout prod",
    "git checkout -- otro/config.toml",
    "git restore otro/config.toml",
    "git restore --staged prod/config.toml",
    "git rm --cached prod/config.toml",
    "git rm -r --cached prod",
    "git rm -n prod/config.toml",
    "git rm otro/config.toml",
    "git mv a b",
    "git mv otro/a otro/b",
    "git -C otro rm config.toml",
    "git -C otro checkout -- config.toml",
    "git status prod",
    "git diff prod/config.toml",
]

CONTEXTOS_DE_CWD = [None, "/trabajo"]


def _ctx(permiso=PermissionMode.BYPASS, reglas=PROD, protegidas=(), variables=()):
    return ContextoDePuerta(
        permiso=permiso,
        reglas=reglas,
        rutas_protegidas=tuple(protegidas),
        variables=variables,
    )


@pytest.mark.parametrize("cwd", CONTEXTOS_DE_CWD)
@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", ESCRITURAS_A_PROD)
def test_una_regla_edit_deny_niega_lo_que_el_terminal_escribe_en_todos_los_modos(
    comando, permiso, cwd
):
    decision = decidir_comando(comando, _ctx(permiso), cwd)
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "edit prod/*" in decision.motivo


@pytest.mark.parametrize("cwd", CONTEXTOS_DE_CWD)
@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", NO_ESCRIBEN_EN_PROD)
def test_leer_o_escribir_al_lado_no_lo_niega_una_regla_edit(comando, permiso, cwd):
    decision = decidir_comando(comando, _ctx(permiso), cwd)
    assert decision.accion is not Accion.DENEGAR, decision.motivo


@pytest.mark.parametrize("comando", ESCRITURAS_A_PROD)
def test_sin_la_regla_deny_se_escribe_como_antes(comando):
    reglas = (Regla("edit", "*", "ask"),)
    decision = decidir_comando(comando, _ctx(reglas=reglas))
    assert decision.accion is Accion.PERMITIR


def test_la_regla_por_defecto_de_edit_no_cambia_nada():
    # `edit * ask` es lo que el modo decida: no es un deny.
    decision = decidir_comando("echo x > prod/config.toml", _ctx(reglas=REGLAS_DEFECTO))
    assert decision.accion is Accion.PERMITIR


def test_gana_la_ultima_regla_edit_que_coincide_como_con_el_editor():
    reglas = (*PROD, Regla("edit", "prod/ok.txt", "allow"))
    assert decidir_comando("echo x > prod/ok.txt", _ctx(reglas=reglas)).accion is (
        Accion.PERMITIR
    )
    assert decidir_comando("echo x > prod/otro.txt", _ctx(reglas=reglas)).accion is (
        Accion.DENEGAR
    )


def test_una_regla_edit_con_ruta_absoluta_vale_con_el_cwd_y_sin_el_no():
    reglas = (Regla("edit", "*", "ask"), Regla("edit", "/trabajo/prod/*", "deny"))
    contexto = _ctx(reglas=reglas)
    assert decidir_comando("echo x > prod/a", contexto, "/trabajo").accion is (
        Accion.DENEGAR
    )
    assert decidir_comando("echo x > ../trabajo/prod/a", contexto, "/otro").accion is (
        Accion.DENEGAR
    )
    assert decidir_comando("echo x > /trabajo/prod/a", contexto).accion is (
        Accion.DENEGAR
    )
    assert decidir_comando("echo x > prod/a", contexto, "/otro").accion is (
        Accion.PERMITIR
    )
    assert decidir_comando("echo x > prod/a", contexto).accion is Accion.PERMITIR


def test_una_regla_edit_relativa_tambien_vale_cuando_se_sabe_el_cwd():
    # `prod/*` se escribe como se ve en el proyecto; con cwd la ruta se vuelve
    # absoluta y la regla debe seguir casando con la parte relativa.
    decision = decidir_comando("echo x > /trabajo/prod/a", _ctx(), "/trabajo")
    assert decision.accion is Accion.DENEGAR


def test_las_reglas_read_tambien_valen_con_una_ruta_relativa_y_el_cwd():
    reglas = (Regla("read", "*", "allow"), Regla("read", "privado/*", "deny"))
    contexto = _ctx(reglas=reglas)
    assert decidir_comando("cat privado/datos", contexto, "/trabajo").accion is (
        Accion.DENEGAR
    )
    assert decidir_comando("cat otro/datos", contexto, "/trabajo").accion is (
        Accion.PERMITIR
    )


def test_una_regla_edit_de_todo_no_rompe_las_salidas_a_dispositivos():
    reglas = (Regla("edit", "*", "deny"),)
    for comando in (
        "ls 2>/dev/null",
        "echo x > /dev/null",
        "echo x >/dev/stderr",
        "ls > /dev/stdout",
        "ls > NUL",
        "ls > $null",
    ):
        assert decidir_comando(comando, _ctx(reglas=reglas)).accion is Accion.PERMITIR
    assert decidir_comando("echo x > salida.txt", _ctx(reglas=reglas)).accion is (
        Accion.DENEGAR
    )


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("sonda", sorted(SONDAS_UI))
def test_las_sondas_de_la_interfaz_pasan_aunque_edit_lo_niegue_todo(sonda, permiso):
    reglas = (*REGLAS_DEFECTO, Regla("edit", "*", "deny"))
    assert decidir_comando(sonda, _ctx(permiso, reglas)).accion is Accion.PERMITIR


# Lo que solo se sabe al expandir no lo dispensa una regla allow


@pytest.mark.parametrize(
    "comando",
    [
        "cp x $DESTINO",
        'cp x "$DIR/$F"',
        "cp x destino*",
        "mv x $DESTINO",
        "tee $FICHERO",
        "touch *.log",
        "sed -i s/a/b/ $FICHERO",
        "dd if=x of=$FICHERO",
        "Set-Content $f x",
    ],
)
def test_un_destino_que_solo_se_sabe_al_expandir_no_lo_dispensa_un_allow(comando):
    reglas = (Regla("bash", "*", "allow"),)
    contexto = _ctx(PermissionMode.PREGUNTAR, reglas)
    assert decidir_comando(comando, contexto).accion is Accion.CONFIRMAR


@pytest.mark.parametrize(
    "comando",
    ["cp x destino.txt", "mv x otro.txt", "tee salida.txt", "touch a.log", "mkdir d"],
)
def test_un_destino_que_se_ve_si_lo_dispensa_un_allow(comando):
    reglas = (Regla("bash", "*", "allow"),)
    contexto = _ctx(PermissionMode.PREGUNTAR, reglas)
    assert decidir_comando(comando, contexto).accion is Accion.PERMITIR


# Las rutas protegidas: el `.env` del estado no lo escribe ningún comando

ESCRITURAS_AL_TOKEN = [
    f"echo x > {TOKEN}",
    f"echo x >> {TOKEN}",
    f"echo x 2> {TOKEN}",
    f"echo x &> {TOKEN}",
    f"echo x >& {TOKEN}",
    "echo x > ~/.multiagentg/.env",
    'echo x > "$HOME/.multiagentg/.env"',
    "echo x > $MULTIAGENTG_HOME/.env",
    f"tee {TOKEN}",
    f"echo x | tee -a {TOKEN}",
    f"cp x {TOKEN}",
    f"cp -t {ESTADO} x .env",
    f"install -m 600 x {TOKEN}",
    f"ln -sf x {TOKEN}",
    f"mv x {TOKEN}",
    f"mv {TOKEN} x",
    f"sed -i s/a/b/ {TOKEN}",
    f"sed --in-place s/a/b/ {TOKEN}",
    f"dd if=x of={TOKEN}",
    f"truncate -s 0 {TOKEN}",
    f"touch {TOKEN}",
    f"rm {TOKEN}",
    f"shred {TOKEN}",
    f"Set-Content {TOKEN} x",
    f"Set-Content -Path {TOKEN} -Value x",
    f"Out-File -FilePath {TOKEN}",
    f"Add-Content {TOKEN} x",
    f"Copy-Item x -Destination {TOKEN}",
    f"curl -o {TOKEN} http://ejemplo.invalid/x",
    f"wget -O {TOKEN} http://ejemplo.invalid/x",
    f"sh -c 'echo x > {TOKEN}'",
    f"sudo tee {TOKEN}",
]


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", ESCRITURAS_AL_TOKEN)
def test_el_env_del_estado_no_lo_escribe_ningun_comando_en_ningun_modo(
    comando, permiso
):
    contexto = _ctx(permiso, reglas=(), protegidas=[TOKEN], variables=VARIABLES)
    decision = decidir_comando(comando, contexto)
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "protegida" in decision.motivo


@pytest.mark.parametrize(
    "comando",
    [
        f"echo x > {ESTADO}/workspace/notas.txt",
        f"tee {ESTADO}/prefs.toml",
        f"cp x {ESTADO}/.envrc",
        f"touch {ESTADO}/.env.bak",
        f"sed -i s/a/b/ {ESTADO}/workspace/a.py",
    ],
)
def test_lo_que_se_parece_al_env_del_estado_se_puede_escribir(comando):
    contexto = _ctx(reglas=(), protegidas=[TOKEN], variables=VARIABLES)
    assert decidir_comando(comando, contexto).accion is Accion.PERMITIR


# Un `cd` antes del comando: las rutas relativas se leen desde donde se ha ido


@pytest.mark.parametrize("cwd", CONTEXTOS_DE_CWD)
@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize(
    "comando",
    [
        "cd prod && echo x > config.toml",
        "cd prod; tee config.toml",
        "cd prod && cp x config.toml",
        "cd prod && sed -i s/a/b/ config.toml",
        "cd prod && rm config.toml",
        "cd prod && tar xf ../a.tar",
        "cd prod && unzip ../a.zip",
        "cd prod && find . -delete",
        "cd prod && chmod 600 config.toml",
        "cd prod && git checkout -- config.toml",
        "cd prod && perl -pi -e s/a/b/ config.toml",
        "(cd prod && touch config.toml)",
        "pushd prod >/dev/null; echo x > config.toml",
        "sh -c 'cd prod && echo x > config.toml'",
    ],
)
def test_un_cd_previo_no_saca_la_escritura_de_las_reglas_edit(comando, permiso, cwd):
    decision = decidir_comando(comando, _ctx(permiso), cwd)
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "edit prod/*" in decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
def test_un_cd_a_una_ruta_absoluta_de_prod_tambien_con_el_cwd(permiso):
    for comando in (
        "cd /trabajo/prod && echo x > config.toml",
        "cd /trabajo && cd prod && echo x > config.toml",
    ):
        decision = decidir_comando(comando, _ctx(permiso), "/trabajo")
        assert decision.accion is Accion.DENEGAR, comando


def test_un_cd_que_no_entra_en_prod_no_hace_que_se_niegue_otra_cosa():
    # Dentro del proyecto la regla `edit` no saca la escritura de su sitio.
    assert (
        decidir_comando("cd otro && echo x > config.toml", _ctx(), "/trabajo").accion
        is Accion.PERMITIR
    )


@pytest.mark.parametrize(
    "comando",
    [
        "cd /tmp && echo x > prod.txt",
        "cd .. && echo x > fuera.txt",
    ],
)
def test_escribir_fuera_del_proyecto_pregunta_aunque_no_lo_niegue_una_regla(comando):
    """Fuera del proyecto ya no se escribe sin más (B-12, frontera externa).

    Estos destinos no los niega ninguna regla `edit`, y aun así caen fuera del
    proyecto: la familia `external_directory` los pregunta, que es su defecto.
    """
    decision = decidir_comando(comando, _ctx(), "/trabajo")
    assert decision.accion is Accion.CONFIRMAR, decision.motivo
    assert "fuera del proyecto" in decision.motivo


def test_un_cd_previo_tampoco_saca_la_lectura_de_las_reglas_read():
    reglas = (Regla("read", "*", "allow"), Regla("read", "privado/*", "deny"))
    contexto = _ctx(reglas=reglas)
    assert decidir_comando("cd privado && cat datos", contexto, "/trabajo").accion is (
        Accion.DENEGAR
    )
    assert decidir_comando("cd otro && cat datos", contexto, "/trabajo").accion is (
        Accion.PERMITIR
    )


# `find -delete` borra como `rm -r`: lo niega la regla por defecto `rm *` deny


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize(
    "comando",
    [
        "find . -name '*.tmp' -delete",
        "find prod -delete",
        "find -delete",
        "find / -xdev -delete",
        "sh -c 'find prod -delete'",
        "sudo find prod -delete",
        "ls && find prod -type f -delete",
    ],
)
def test_find_delete_cae_bajo_la_regla_rm_deny_por_defecto(comando, permiso):
    contexto = ContextoDePuerta(permiso=permiso, reglas=REGLAS_DEFECTO)
    decision = decidir_comando(comando, contexto)
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "rm *" in decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize(
    "comando",
    [
        "find . -name '*.tmp'",
        "find prod -type f -print",
        "find . -name x -exec cat {} +",
    ],
)
def test_find_sin_delete_no_cae_bajo_la_regla_rm_deny(comando, permiso):
    contexto = ContextoDePuerta(permiso=permiso, reglas=REGLAS_DEFECTO)
    assert decidir_comando(comando, contexto).accion is not Accion.DENEGAR


# Lo que `find` borra o escribe y solo se sabe al expandir no lo dispensa un allow


@pytest.mark.parametrize(
    "comando",
    [
        "find $DIR -delete",
        "find prod -exec sed -i s/a/b/ {} + -fprint $LISTA",
        "tar xf a.tar -C $DESTINO",
        "unzip a.zip -d $DESTINO",
        "chmod 600 $FICHERO",
        "perl -pi -e s/a/b/ $FICHERO",
        "git checkout -- $RUTA",
    ],
)
def test_lo_que_solo_se_sabe_al_expandir_no_lo_dispensa_un_allow_tampoco_aqui(
    comando,
):
    reglas = (Regla("bash", "*", "allow"),)
    contexto = _ctx(PermissionMode.PREGUNTAR, reglas)
    assert decidir_comando(comando, contexto).accion is Accion.CONFIRMAR


# `patch` sin fichero y `git apply`: los ficheros van en el diff (P-095)

DIFF_OPACO = [
    "patch -p1 < d.diff",
    "patch < d.diff",
    "patch -i d.diff",
    "patch -p1 -i d.diff",
    "patch --input=d.diff",
    "patch -R -p1 < d.diff",
    "cat d.diff | patch -p1",
    "git apply d.diff",
    "git apply -p0 d.diff",
    "git apply --apply d.diff",
    "git apply --check --apply d.diff",
    "git apply --index d.diff",
    "git apply --reverse d.diff",
    "git apply < d.diff",
    "git -C otro apply d.diff",
    "git -C otro apply -",
    "cd otro && git apply ../d.diff",
    "sudo git apply d.diff",
    "sh -c 'patch -p1 < d.diff'",
    'pwsh -Command "git apply d.diff"',
    'pwsh -Command "Get-Content d.diff | patch -p1"',
    'cmd /c "git apply d.diff"',
]

DIFF_CON_DESTINO_O_SIN_ESCRIBIR = [
    "git apply --check d.diff",
    "git apply --stat d.diff",
    "git apply --numstat d.diff",
    "git apply --summary d.diff",
    "git apply --stat --summary d.diff",
    "git -C otro apply --check d.diff",
    "patch --dry-run -p1 < d.diff",
    "git diff",
    "git status",
    "echo patch",
]


@pytest.mark.parametrize("cwd", CONTEXTOS_DE_CWD)
@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", DIFF_OPACO)
def test_un_diff_que_no_se_lee_pide_confirmar_si_hay_reglas_edit_deny(
    comando, permiso, cwd
):
    decision = decidir_comando(comando, _ctx(permiso), cwd)
    assert decision.accion is Accion.CONFIRMAR, decision.motivo
    assert "diff" in decision.motivo
    assert "edit deny" in decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", DIFF_OPACO)
def test_un_allow_no_dispensa_la_confirmacion_del_diff(comando, permiso):
    reglas = (Regla("bash", "*", "allow"), *PROD)
    decision = decidir_comando(comando, _ctx(permiso, reglas))
    assert decision.accion is Accion.CONFIRMAR, decision.motivo


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", DIFF_OPACO)
def test_sin_reglas_edit_deny_el_diff_se_aplica_como_antes(comando, permiso):
    reglas = (Regla("edit", "*", "ask"),)
    antes = decidir_comando(comando, _ctx(permiso, REGLAS_DEFECTO))
    decision = decidir_comando(comando, _ctx(permiso, reglas))
    assert "edit deny" not in decision.motivo
    assert decision.accion is antes.accion


def test_sin_reglas_edit_deny_bypass_sigue_permitiendo_el_diff():
    reglas = (Regla("edit", "*", "ask"),)
    for comando in DIFF_OPACO:
        assert decidir_comando(comando, _ctx(reglas=reglas)).accion is Accion.PERMITIR


@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize("comando", DIFF_CON_DESTINO_O_SIN_ESCRIBIR)
def test_lo_que_no_escribe_o_se_ve_no_pide_confirmar_por_el_diff(comando, permiso):
    decision = decidir_comando(comando, _ctx(permiso))
    assert "edit deny" not in decision.motivo, decision.motivo


@pytest.mark.parametrize("comando", ["git apply --check d.diff", "git apply --stat d"])
def test_git_apply_que_no_escribe_sigue_permitido_en_bypass(comando):
    assert decidir_comando(comando, _ctx()).accion is Accion.PERMITIR


@pytest.mark.parametrize("cwd", CONTEXTOS_DE_CWD)
@pytest.mark.parametrize("permiso", MODOS)
@pytest.mark.parametrize(
    "comando",
    [
        "patch prod/x < d.diff",
        "patch -p1 prod/x < d.diff",
        "patch -o prod/x < d.diff",
        "patch -d prod < d.diff",
        "patch -d prod -p1 -i d.diff",
    ],
)
def test_patch_con_destino_conocido_se_rige_por_las_reglas_de_esa_ruta(
    comando, permiso, cwd
):
    decision = decidir_comando(comando, _ctx(permiso), cwd)
    assert decision.accion is Accion.DENEGAR, decision.motivo
    assert "edit prod/*" in decision.motivo


@pytest.mark.parametrize("comando", ["patch otro/x < d.diff", "patch -d otro < d.diff"])
def test_patch_con_destino_conocido_fuera_de_prod_no_pide_confirmar_por_el_diff(
    comando,
):
    assert decidir_comando(comando, _ctx()).accion is Accion.PERMITIR


def test_la_regla_deny_de_otra_herramienta_no_activa_la_confirmacion_del_diff():
    reglas = (Regla("read", "prod/*", "deny"),)
    assert decidir_comando("git apply d.diff", _ctx(reglas=reglas)).accion is (
        Accion.PERMITIR
    )
