"""La frontera externa: lo que cae fuera del proyecto pregunta o se deniega.

Una ruta fuera del proyecto —el espacio de trabajo de la conversación— no se
decide con las reglas de dentro. Con la regla `read *` en allow, que es la que
viene por defecto, la puerta daba «permitir» para leer `/etc/passwd`,
`~/docs/x.txt` o `$HOME/secreto.txt` en un modo que no pregunta: ese es el
defecto de paridad §5, y su arreglo es una familia de reglas propia,
`external_directory`, cuyo defecto es PREGUNTAR, no permitir.

Lo que se exige aquí, punto por punto:

- el defecto de una ruta fuera del proyecto es preguntar o denegar, nunca
  permitir, tampoco en `bypass` —es seguridad, no una preferencia (el defecto
  de paridad del informe, §5);
- `~`, `$HOME` y la ruta absoluta escrita a mano son la MISMA ruta, expandidas
  con la expansión de la puerta (`gate_rutas`), y una regla escrita de
  cualquiera de esas formas casa con ella;
- dentro del proyecto no cambia nada: las reglas `read`/`edit` y el modo mandan
  como siempre, y una ruta protegida se sigue negando por encima de todo;
- la familia es la de `permisos.toml` (`Regla`), con su «gana la última» y sin
  lista cerrada de herramientas: no hace falta tocar `mag_api` para escribirla.
"""

from multiagentg.application.command_gate import (
    Accion,
    ContextoDePuerta,
    decidir_comando,
    decidir_herramienta,
    decidir_recursos,
)
from multiagentg.application.external_boundary import (
    HERRAMIENTA_EXTERNA,
    forma_fuera,
    fuera_del_proyecto,
    veredicto_externo,
)
from multiagentg.domain.risk import SecurityRisk
from multiagentg.domain.risk.modes import PermissionMode
from multiagentg.domain.risk.reglas import REGLAS_DEFECTO, Regla

HOGAR = "/home/yo"
PROYECTO = f"{HOGAR}/proyecto"
VARIABLES = (("HOME", HOGAR), ("USERPROFILE", HOGAR))
DOCS = f"{HOGAR}/docs"
MODOS = list(PermissionMode)

#: Las reglas del producto, que son las que dejarían pasar una ruta absoluta:
#: `read *` en allow. La frontera va por encima de ellas.
REALES = REGLAS_DEFECTO


def externa(patron: str, veredicto: str) -> tuple[Regla, ...]:
    return (Regla(HERRAMIENTA_EXTERNA, patron, veredicto),)


def _ctx(
    permiso=PermissionMode.BYPASS, reglas=REALES, protegidas=(), variables=VARIABLES
):
    return ContextoDePuerta(
        permiso=permiso,
        reglas=reglas,
        rutas_protegidas=protegidas,
        variables=variables,
    )


def _decision_lectura(ruta: str, **contexto):
    return decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(**contexto),
        recurso=("read", ruta),
        cwd=PROYECTO,
    )


# --- Lo que mide la política, sin la puerta ---------------------------------


def test_una_ruta_dentro_del_proyecto_no_es_externa():
    assert forma_fuera("src/a.py", VARIABLES, PROYECTO, PROYECTO) == (
        f"{PROYECTO}/src/a.py",
        False,
    )


def test_una_ruta_fuera_del_proyecto_lo_es():
    assert forma_fuera("/etc/passwd", VARIABLES, PROYECTO, PROYECTO) == (
        "/etc/passwd",
        True,
    )
    # El propio proyecto, y un hermano suyo, no son «fuera»: la frontera es él.
    assert fuera_del_proyecto(PROYECTO, PROYECTO) is False
    assert fuera_del_proyecto(f"{PROYECTO}/sub", PROYECTO) is False
    assert fuera_del_proyecto(f"{HOGAR}/proyecto-otro", PROYECTO) is True
    # Otro absoluto cualquiera, y otro disco en Windows, también.
    assert fuera_del_proyecto("/tmp/x", PROYECTO) is True
    assert fuera_del_proyecto("C:/otro/x", "D:/proyecto") is True


def test_la_tilde_la_variable_y_la_ruta_absoluta_son_la_misma_ruta():
    esperada = f"{DOCS}/guia.txt"
    assert forma_fuera("~/docs/guia.txt", VARIABLES, PROYECTO, PROYECTO) == (
        esperada,
        True,
    )
    assert forma_fuera("$HOME/docs/guia.txt", VARIABLES, PROYECTO, PROYECTO) == (
        esperada,
        True,
    )
    assert forma_fuera("${HOME}/docs/guia.txt", VARIABLES, PROYECTO, PROYECTO) == (
        esperada,
        True,
    )
    assert forma_fuera(esperada, VARIABLES, PROYECTO, PROYECTO) == (esperada, True)


def test_un_comodin_se_mide_por_su_prefacio_cierto():
    canonica, fuera = forma_fuera("~/docs/*/x", VARIABLES, PROYECTO, PROYECTO)
    assert canonica == f"{DOCS}/*/x"
    assert fuera is True
    # Un comodín dentro del proyecto no se demuestra fuera.
    _, dentro = forma_fuera("src/*/a.py", VARIABLES, PROYECTO, PROYECTO)
    assert dentro is False


def test_un_comodin_suelto_se_mide_por_el_directorio_donde_se_expande():
    # `cat *` no nombra nada escrito, pero lo que saque cae bajo el directorio
    # desde el que se expande: fuera del proyecto, se pregunta.
    _, fuera = forma_fuera("*", VARIABLES, f"{HOGAR}/otro", PROYECTO)
    assert fuera is True
    _, dentro = forma_fuera("*", VARIABLES, PROYECTO, PROYECTO)
    assert dentro is False


def test_sin_proyecto_no_hay_frontera_que_comparar():
    assert forma_fuera("/etc/passwd", VARIABLES, None, None) == ("/etc/passwd", False)


def test_el_defecto_de_la_familia_es_preguntar_no_permitir():
    assert veredicto_externo((), "/etc/passwd", VARIABLES) == "ask"
    assert veredicto_externo(REALES, "/etc/passwd", VARIABLES) == "ask"
    # Las reglas de dentro no alcanzan la familia: `read * allow` no permite
    # una ruta de fuera, y eso es todo el sentido de la frontera.
    assert (
        veredicto_externo((Regla("read", "*", "allow"),), "/etc/passwd", VARIABLES)
        == "ask"
    )


def test_la_regla_se_escribe_con_tilde_con_variable_o_absoluta():
    for patron in (f"{DOCS}/*", "~/docs/*", "$HOME/docs/*"):
        assert (
            veredicto_externo(externa(patron, "allow"), f"{DOCS}/x.txt", VARIABLES)
            == "allow"
        )
    # Y no se sale de su patrón: al lado no.
    assert (
        veredicto_externo(
            externa("~/docs/*", "allow"), f"{HOGAR}/docsx/x.txt", VARIABLES
        )
        == "ask"
    )
    assert (
        veredicto_externo(
            externa("~/docs/*", "allow"), f"{HOGAR}/otro/x.txt", VARIABLES
        )
        == "ask"
    )


def test_gana_la_ultima_regla_de_la_familia_como_las_demas():
    permitida = (*externa("~/docs/*", "allow"), *externa("~/docs/privado/*", "deny"))
    assert veredicto_externo(permitida, f"{DOCS}/privado/x.txt", VARIABLES) == "deny"
    negada = (*externa("~/docs/*", "deny"), *externa("~/docs/publico/*", "allow"))
    assert veredicto_externo(negada, f"{DOCS}/publico/x.txt", VARIABLES) == "allow"


# --- La puerta, sobre las herramientas que tienen ruta -----------------------


def test_leer_fuera_del_proyecto_pregunta_aunque_el_modo_no_pida_nada():
    """El defecto de la frontera: preguntar. Antes daba «permitir» (§5)."""
    decision = _decision_lectura("/etc/passwd")
    assert decision.accion is Accion.CONFIRMAR
    assert "fuera del proyecto" in decision.motivo


def test_leer_fuera_del_proyecto_pregunta_en_todos_los_modos():
    for permiso in MODOS:
        decision = _decision_lectura("/etc/passwd", permiso=permiso)
        assert decision.accion is Accion.CONFIRMAR, permiso
        assert "external_directory" in decision.motivo


def test_una_regla_allow_de_la_familia_deja_pasarla_ruta():
    # Con `preguntar`, que pregunta hasta lo de solo lectura: la regla de
    # dentro (`read *` en allow) dispensa la confirmación igual que dentro.
    decision = _decision_lectura(
        f"{DOCS}/x.txt",
        permiso=PermissionMode.PREGUNTAR,
        reglas=(*REALES, *externa("~/docs/*", "allow")),
    )
    assert decision.accion is Accion.PERMITIR
    assert "regla" in decision.motivo


def test_una_regla_deny_de_la_familia_niega_en_todos_los_modos():
    for permiso in MODOS:
        decision = _decision_lectura(
            "/etc/passwd", permiso=permiso, reglas=(*REALES, *externa("/etc/*", "deny"))
        )
        assert decision.accion is Accion.DENEGAR, permiso
        assert "external_directory" in decision.motivo


def test_dentro_del_proyecto_la_familia_no_cambia_nada():
    assert _decision_lectura("src/a.py").accion is Accion.PERMITIR
    assert (
        _decision_lectura("src/a.py", reglas=(Regla("read", "*", "deny"),)).accion
        is Accion.DENEGAR
    )
    # `preguntar` pregunta lo que ninguna regla dispensa; con la `read *` en
    # allow de siempre, la lectura de dentro se dispensa como siempre.
    assert (
        _decision_lectura("src/a.py", permiso=PermissionMode.PREGUNTAR).accion
        is Accion.PERMITIR
    )
    assert (
        _decision_lectura(
            "src/a.py",
            permiso=PermissionMode.PREGUNTAR,
            reglas=(Regla("edit", "*", "ask"),),
        ).accion
        is Accion.CONFIRMAR
    )


def test_una_ruta_protegida_se_niega_por_encima_de_la_frontera():
    token = f"{PROYECTO}/.env"
    decision = _decision_lectura(
        token,
        reglas=(*REALES, *externa("*", "allow")),
        protegidas=(token,),
    )
    assert decision.accion is Accion.DENEGAR
    assert "protegida" in decision.motivo


def test_una_regla_read_deny_de_dentro_niega_tambien_fuera_permitido():
    decision = _decision_lectura(
        f"{DOCS}/x.txt",
        reglas=(*externa("~/docs/*", "allow"), Regla("read", f"{DOCS}/*", "deny")),
    )
    assert decision.accion is Accion.DENEGAR


def test_sin_cwd_la_ruta_no_se_demuestra_fuera():
    # Sin proyecto no hay frontera que comparar: mandan las reglas de dentro,
    # como antes. La conversación real siempre trae su espacio de trabajo.
    decision = decidir_herramienta(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(permiso=PermissionMode.PREGUNTAR),
        recurso=("read", "/etc/passwd"),
    )
    assert decision.accion is Accion.PERMITIR
    assert "regla" in decision.motivo


def test_la_tanda_de_recursos_hereda_la_decision_mas_estricta():
    dentro = decidir_recursos(
        solo_lectura=True,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(),
        recursos=(("read", "src/a.py"),),
        cwd=PROYECTO,
    )
    assert dentro.accion is Accion.PERMITIR
    fuera = decidir_recursos(
        solo_lectura=False,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(),
        recursos=(("edit", "src/a.py"), ("edit", "/fuera/x.py")),
        cwd=PROYECTO,
    )
    assert fuera.accion is Accion.CONFIRMAR
    negado = decidir_recursos(
        solo_lectura=False,
        riesgo=SecurityRisk.LOW,
        contexto=_ctx(reglas=(*REALES, *externa("/fuera/*", "deny"))),
        recursos=(("edit", "src/a.py"), ("edit", "/fuera/x.py")),
        cwd=PROYECTO,
    )
    assert negado.accion is Accion.DENEGAR


# --- La puerta, sobre los comandos -------------------------------------------


def test_un_comando_que_lee_fuera_pregunta_aunque_no_pida_el_modo():
    decision = decidir_comando("cat /etc/passwd", _ctx(), PROYECTO)
    assert decision.accion is Accion.CONFIRMAR
    assert "fuera del proyecto" in decision.motivo
    assert decidir_comando("cat $HOME/docs/x.txt", _ctx(), PROYECTO).accion is (
        Accion.CONFIRMAR
    )


def test_una_regla_allow_de_la_familia_deja_leer_fuera_por_comando():
    decision = decidir_comando(
        "cat ~/docs/x.txt",
        _ctx(reglas=(*REALES, *externa("~/docs/*", "allow"))),
        PROYECTO,
    )
    assert decision.accion is Accion.PERMITIR


def test_una_regla_deny_de_la_familia_niega_el_comando_en_todos_los_modos():
    for permiso in MODOS:
        decision = decidir_comando(
            "cat /etc/passwd",
            _ctx(permiso=permiso, reglas=(*REALES, *externa("/etc/*", "deny"))),
            PROYECTO,
        )
        assert decision.accion is Accion.DENEGAR, permiso


def test_un_comando_dentro_del_proyecto_no_cambia():
    assert decidir_comando(
        "cat notas.txt", _ctx(PermissionMode.AUTOMATICO), PROYECTO
    ).accion is (Accion.PERMITIR)
    assert decidir_comando(
        "git status", _ctx(PermissionMode.PREGUNTAR), PROYECTO
    ).accion is (Accion.PERMITIR)


def test_el_programa_no_es_un_operando_que_la_frontera_mida():
    """Un intérprete de fuera se ejecuta; lo que se lee o se escribe se mide."""
    assert (
        decidir_comando(
            "/usr/bin/python3 -m pytest", _ctx(PermissionMode.BYPASS), PROYECTO
        ).accion
        is Accion.PERMITIR
    )


def test_lo_relativo_se_mide_desde_el_directorio_al_que_el_guion_hace_cd():
    decision = decidir_comando("cd /fuera && cat x.txt", _ctx(), PROYECTO)
    assert decision.accion is Accion.CONFIRMAR
    assert "fuera" in decision.motivo
    # Un cd dentro del proyecto no activa la frontera.
    assert decidir_comando("cd src && cat a.py", _ctx(), PROYECTO).accion is (
        Accion.PERMITIR
    )


def test_una_ruta_que_se_sale_con_puntos_tambien_es_fuera():
    decision = decidir_comando("cat ../../etc/passwd", _ctx(), PROYECTO)
    assert decision.accion is Accion.CONFIRMAR
