"""`mag health` de verdad (P-031): sondea los cerebros que hay en brains.toml.

Cada test levanta un servidor falso con la API de OpenAI en 127.0.0.1 (vivo) y,
cuando hace falta, apunta otro perfil a un puerto en el que no escucha nadie
(apagado). Antes del arreglo `mag health` imprimía siempre los mismos dos
proveedores inventados (groq y deepseek) sin mirar la configuración.
"""

import re
import sqlite3
import time
from pathlib import Path

import pytest

from multiagentg.application.ladder.health import HealthState, ProviderHealth
from multiagentg.infrastructure.store.salud_sqlite import SaludSqlite
from multiagentg.presentation import cli
from tests.multiagentg.bd_rota import bloquear_escrituras, escribir_basura
from tests.multiagentg.destinos_falsos import (
    PUBLICO,
    resolver_nombres,
    servidor_que_anota,
    sin_salida,
)
from tests.multiagentg.plazos import RETENCION_S
from tests.multiagentg.servidor_falso import ServidorFalso, puerto_libre


def _ahora_ms() -> int:
    """La hora al ejecutar el test, no al importar el módulo (P-097).

    Con una constante del módulo, un test que corre más de dos minutos después de
    la recogida (la suite completa tarda más de seis) veía caducado un fallo que
    debía seguir vigente.
    """
    return int(time.time() * 1000)


def _perfil(
    nombre: str, url: str, modelo: str = "modelo-a", clave_env: str = ""
) -> str:
    return (
        f'[[profiles]]\nname = "{nombre}"\nkind = "openai_compatible"\n'
        f'base_url = "{url}"\nmodel = "{modelo}"\nband = "B"\n'
        f'api_key_env = "{clave_env}"\n'
    )


def _brains(estado: Path, *perfiles: str, defecto: str = "vivo") -> None:
    (estado / "brains.toml").write_text(
        f'default_profile = "{defecto}"\n' + "".join(perfiles), encoding="utf-8"
    )


def _health(estado: Path, *extra: str) -> int:
    return cli.main(["health", "--state-dir", str(estado), *extra])


def url_apagada() -> str:
    return f"http://127.0.0.1:{puerto_libre()}/v1"


def _lineas_por_perfil(salida: str) -> dict[str, str]:
    """Las líneas `[ ok ] nombre ...` del informe, por nombre de perfil."""
    encontradas = {}
    for linea in salida.splitlines():
        partes = re.match(r"\[( ok |warn|fail|skip)\] (\S+)", linea)
        if partes:
            encontradas[partes.group(2)] = linea
    return encontradas


def test_health_distingue_el_servidor_vivo_del_apagado(
    tmp_path, monkeypatch, capsys
) -> None:
    """Sin opciones: el estado por defecto, como lo usa el resto del CLI."""
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    with ServidorFalso(modelos=("modelo-a", "modelo-b")) as srv:
        _brains(tmp_path, _perfil("vivo", srv.url), _perfil("apagado", url_apagada()))
        codigo = cli.main(["health"])
    out = capsys.readouterr().out
    lineas = _lineas_por_perfil(out)
    assert codigo == 1
    assert lineas["vivo"].startswith("[ ok ]")
    assert "alcanzable" in lineas["vivo"] and "2 modelos en vivo" in lineas["vivo"]
    assert " ms" in lineas["vivo"] and "[por defecto]" in lineas["vivo"]
    assert lineas["apagado"].startswith("[fail]")
    assert "inalcanzable" in lineas["apagado"]
    assert "2 comprobaciones, 1 con error." in out
    assert "groq" not in out and "deepseek" not in out
    modelos = [p for p in srv.peticiones if p.metodo == "GET"]
    assert [p.ruta for p in modelos] == ["/v1/models"]


def test_health_con_todo_en_pie_sale_cero(tmp_path, capsys) -> None:
    with ServidorFalso(modelos=("modelo-a",)) as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0
    assert "1 modelo en vivo" in out and "1 comprobaciones, 0 con error." in out


def test_health_lista_los_perfiles_que_hay_y_no_otros(tmp_path, capsys) -> None:
    with ServidorFalso() as srv:
        _brains(
            tmp_path,
            _perfil("uno", srv.url),
            _perfil("dos", srv.url),
            _perfil("tres", srv.url),
            defecto="dos",
        )
        _health(tmp_path)
    out = capsys.readouterr().out
    assert list(_lineas_por_perfil(out)) == ["uno", "dos", "tres"]
    assert len([p for p in srv.peticiones if p.metodo == "GET"]) == 3


def test_health_sin_brains_toml_dice_que_hacer_y_falla_como_el_doctor(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("MULTIAGENTG_HOME", str(tmp_path))
    codigo = cli.main(["health"])
    out = capsys.readouterr().out
    assert codigo == 1
    assert out.startswith("[fail] cerebros")
    assert "brains.toml" in out and "mag brain connect" in out
    assert "groq" not in out and "deepseek" not in out
    assert "1 comprobaciones, 1 con error." in out
    assert not (tmp_path / "mag.db").exists()


def test_health_con_brains_toml_roto_lo_dice(tmp_path, capsys) -> None:
    (tmp_path / "brains.toml").write_text("esto no es = = toml", encoding="utf-8")
    codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 1 and "[fail] cerebros" in out and "TOML" in out


def test_health_avisa_si_el_modelo_configurado_no_esta_en_vivo(
    tmp_path, capsys
) -> None:
    with ServidorFalso(modelos=("qwen3:8b",)) as srv:
        _brains(tmp_path, _perfil("vivo", srv.url, modelo="codegeex4"))
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0
    assert out.startswith("[warn] vivo")
    assert "codegeex4" in out and "no aparece en vivo" in out
    assert "mag brain use" in out


def test_health_avisa_si_el_servidor_no_sirve_ningun_modelo(tmp_path, capsys) -> None:
    with ServidorFalso(modelos=()) as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0 and "[warn] vivo" in out and "0 modelos en vivo" in out


def test_health_con_la_clave_buena_la_envia_y_esta_ok(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("MAG_PRUEBA_HEALTH_CLAVE", "clave-buena")
    with ServidorFalso(clave="clave-buena") as srv:
        _brains(tmp_path, _perfil("vivo", srv.url, clave_env="MAG_PRUEBA_HEALTH_CLAVE"))
        codigo = _health(tmp_path)
    assert codigo == 0
    assert "[ ok ] vivo" in capsys.readouterr().out
    assert [p.autorizacion for p in srv.peticiones] == ["Bearer clave-buena"]


def test_health_con_una_clave_mala_falla_sin_imprimirla(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("MAG_PRUEBA_HEALTH_CLAVE", "clave-mala")
    with ServidorFalso(clave="clave-buena") as srv:
        _brains(tmp_path, _perfil("vivo", srv.url, clave_env="MAG_PRUEBA_HEALTH_CLAVE"))
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 1
    assert "[fail] vivo" in out and "HTTP 401" in out and "rechazada" in out
    assert "MAG_PRUEBA_HEALTH_CLAVE" in out
    assert "clave-mala" not in out and "clave-buena" not in out


def test_health_sin_la_clave_en_el_entorno_nombra_la_variable(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.delenv("MAG_PRUEBA_HEALTH_CLAVE", raising=False)
    with ServidorFalso(clave="clave-buena") as srv:
        _brains(tmp_path, _perfil("vivo", srv.url, clave_env="MAG_PRUEBA_HEALTH_CLAVE"))
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 1
    assert "[fail] vivo" in out and "MAG_PRUEBA_HEALTH_CLAVE no está definida" in out


def test_health_sin_la_clave_pero_con_modelos_abiertos_avisa(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.delenv("MAG_PRUEBA_HEALTH_CLAVE", raising=False)
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url, clave_env="MAG_PRUEBA_HEALTH_CLAVE"))
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0
    assert "[warn] vivo" in out and "MAG_PRUEBA_HEALTH_CLAVE" in out


def test_health_url_sin_v1_apunta_a_la_base_url(tmp_path, capsys) -> None:
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url.removesuffix("/v1")))
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 1
    assert "HTTP 404" in out and "/v1" in out


def test_health_una_respuesta_que_no_es_openai_es_un_aviso(tmp_path, capsys) -> None:
    with ServidorFalso(cuerpo_modelos=b"<html>hola</html>") as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0
    assert "[warn] vivo" in out and "no es una lista de modelos" in out


def test_health_un_servidor_colgado_agota_el_tiempo(tmp_path, capsys) -> None:
    with ServidorFalso(retraso_modelos_s=RETENCION_S) as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        inicio = time.monotonic()
        codigo = _health(tmp_path, "--timeout", "0.3")
        duracion = time.monotonic() - inicio
    out = capsys.readouterr().out
    assert codigo == 1 and duracion < RETENCION_S
    assert "[fail] vivo" in out and "inalcanzable" in out and "tiempo agotado" in out


def test_health_no_sigue_redirecciones_con_la_clave_puesta(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("MAG_PRUEBA_HEALTH_CLAVE", "clave-secreta")
    with (
        ServidorFalso() as ajeno,
        ServidorFalso(redireccion_modelos=ajeno.url + "/models") as srv,
    ):
        _brains(
            tmp_path,
            _perfil("vivo", srv.url, clave_env="MAG_PRUEBA_HEALTH_CLAVE"),
        )
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 1 and "HTTP 302" in out and "redirige" in out
    assert ajeno.peticiones == []


# --- Las protecciones de destino del descubrimiento (P-055) valen también aquí ---
#
# Un perfil de brains.toml lo escribe el usuario (o la interfaz): `mag health` no
# puede ser el camino por el que se llega a los metadatos de la nube ni por el que
# la clave sale en claro a internet.

CLAVE_DE_PRUEBA = "MAG_PRUEBA_HEALTH_DESTINOS"


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data",
        "http://169.254.169.254:80/v1",
        "https://169.254.169.254/v1",
        "http://[fe80::1]:11434/v1",
        "http://[fd00:ec2::254]/v1",
    ],
)
def test_health_no_sale_a_direcciones_de_enlace_local(
    url, tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv(CLAVE_DE_PRUEBA, "clave-secreta")
    conexiones = sin_salida(monkeypatch)
    _brains(tmp_path, _perfil("vivo", url, clave_env=CLAVE_DE_PRUEBA))
    codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert conexiones == []
    assert codigo == 1
    assert "[fail] vivo" in out
    assert "destino no permitido" in out and "enlace local" in out
    assert "clave-secreta" not in out


def test_health_no_sale_a_un_nombre_que_resuelve_a_metadatos(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv(CLAVE_DE_PRUEBA, "clave-secreta")
    conexiones = sin_salida(monkeypatch)
    resolver_nombres(monkeypatch, {"metadatos.test": ["169.254.169.254"]})
    _brains(
        tmp_path,
        _perfil("vivo", "http://metadatos.test/v1", clave_env=CLAVE_DE_PRUEBA),
    )
    codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert conexiones == [] and codigo == 1
    assert "[fail] vivo" in out and "destino no permitido" in out


def test_health_no_manda_la_clave_por_http_a_un_host_publico(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv(CLAVE_DE_PRUEBA, "clave-secreta")
    resolver_nombres(monkeypatch, {"publico.test": [PUBLICO]})
    with servidor_que_anota(monkeypatch) as (recibidas, _):
        _brains(
            tmp_path,
            _perfil(
                "vivo",
                "http://publico.test/v1",
                modelo="m-x",
                clave_env=CLAVE_DE_PRUEBA,
            ),
        )
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert recibidas == [None]
    assert codigo == 0
    assert "[warn] vivo" in out
    assert "alcanzable" in out and "la clave no se envió" in out
    assert "https" in out
    assert "clave-secreta" not in out


def test_health_con_un_host_publico_por_http_que_pide_clave_dice_que_no_se_envio(
    tmp_path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv(CLAVE_DE_PRUEBA, "clave-secreta")
    with servidor_que_anota(monkeypatch, exigir_clave=True) as (recibidas, _):
        _brains(
            tmp_path,
            _perfil(
                "vivo", f"http://{PUBLICO}/v1", modelo="m-x", clave_env=CLAVE_DE_PRUEBA
            ),
        )
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert recibidas == [None]
    assert codigo == 1
    assert "[fail] vivo" in out and "HTTP 401" in out
    assert "pide clave y no se envió" in out
    assert "rechazada" not in out and "clave-secreta" not in out


def test_health_con_https_a_un_host_publico_no_retiene_la_clave(
    tmp_path, monkeypatch, capsys
) -> None:
    """Con https la clave va cifrada: no hay nada que retener ni que avisar."""
    monkeypatch.setenv(CLAVE_DE_PRUEBA, "clave-secreta")
    conexiones = sin_salida(monkeypatch)
    _brains(
        tmp_path,
        _perfil("vivo", f"https://{PUBLICO}/v1", clave_env=CLAVE_DE_PRUEBA),
    )
    _health(tmp_path)
    out = capsys.readouterr().out
    assert conexiones != []
    assert "no se envió" not in out and "destino no permitido" not in out


def test_health_sigue_enviando_la_clave_por_http_a_la_red_propia(
    tmp_path, monkeypatch, capsys
) -> None:
    """Ollama en otro equipo del LAN por http es el caso normal: no se toca."""
    monkeypatch.setenv(CLAVE_DE_PRUEBA, "clave-buena")
    with servidor_que_anota(monkeypatch) as (recibidas, _):
        _brains(
            tmp_path,
            _perfil(
                "vivo",
                "http://192.168.1.50:11434/v1",
                modelo="m-x",
                clave_env=CLAVE_DE_PRUEBA,
            ),
        )
        codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert recibidas == ["Bearer clave-buena"]
    assert codigo == 0 and "[ ok ] vivo" in out
    assert "no se envió" not in out


def test_health_no_abre_un_esquema_que_no_es_http(tmp_path, capsys) -> None:
    _brains(tmp_path, _perfil("vivo", "file:///etc/hostname"))
    codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 1 and "inalcanzable" in out and "esquema" in out


def test_health_sin_base_url_no_se_puede_sondear(tmp_path, capsys) -> None:
    _brains(tmp_path, _perfil("vivo", ""))
    codigo = _health(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0 and "[warn] vivo" in out and "sin base_url" in out


def test_health_no_crea_mag_db_si_no_existe(tmp_path, capsys) -> None:
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        _health(tmp_path)
    capsys.readouterr()
    assert not (tmp_path / "mag.db").exists()


def test_health_muestra_el_registro_de_fallos_del_router(tmp_path, capsys) -> None:
    salud = SaludSqlite(tmp_path / "mag.db")
    salud.guardar(
        ProviderHealth(
            "vivo",
            "modelo-a",
            HealthState.COOLING,
            reset_at=_ahora_ms() + 120_000,
            fails=2,
            last_error="rate limit",
        )
    )
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        _health(tmp_path)
    out = capsys.readouterr().out
    assert "Registro de fallos" in out
    assert "vivo/modelo-a: cooling" in out and "fallos=2" in out
    assert "rate limit" in out


def test_health_sin_fallos_registrados_lo_dice(tmp_path, capsys) -> None:
    SaludSqlite(tmp_path / "mag.db").guardar(ProviderHealth("x", "m", HealthState.OK))
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        _health(tmp_path)
    assert "ningún fallo activo" in capsys.readouterr().out


def test_purge_expired_limpia_de_verdad_el_registro(tmp_path, capsys) -> None:
    salud = SaludSqlite(tmp_path / "mag.db")
    salud.guardar(
        ProviderHealth("caducado", "m", HealthState.COOLING, reset_at=1, fails=3)
    )
    salud.guardar(
        ProviderHealth(
            "vigente", "m", HealthState.EXHAUSTED, reset_at=_ahora_ms() + 3_600_000
        )
    )
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        codigo = _health(tmp_path, "--purge-expired")
    out = capsys.readouterr().out
    assert codigo == 0
    assert "Purgadas 1 entradas expiradas" in out
    assert "vigente/m: exhausted" in out and "caducado" not in out
    conexion = sqlite3.connect(tmp_path / "mag.db")
    try:
        estados = dict(
            conexion.execute("SELECT provider_id, state FROM provider_health")
        )
    finally:
        conexion.close()
    assert estados == {"caducado": "ok", "vigente": "exhausted"}


def test_purge_expired_con_bd_de_solo_lectura_informa_cero_y_avisa(
    tmp_path, capsys
) -> None:
    """P-069: sin poder escribir, «Purgadas N» no puede decir N > 0."""
    db = tmp_path / "mag.db"
    SaludSqlite(db).guardar(
        ProviderHealth("caducado", "m", HealthState.COOLING, reset_at=1, fails=3)
    )
    bloquear_escrituras(db)
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        _health(tmp_path, "--purge-expired")
    out = capsys.readouterr().out
    assert "Purgadas 0 entradas expiradas" in out
    assert "Aviso" in out and "1 entrada" in out and "readonly" in out
    conexion = sqlite3.connect(db)
    try:
        estados = dict(
            conexion.execute("SELECT provider_id, state FROM provider_health")
        )
    finally:
        conexion.close()
    assert estados == {"caducado": "cooling"}


def test_purge_expired_con_bd_ilegible_no_dice_purgadas(tmp_path, capsys) -> None:
    escribir_basura(tmp_path / "mag.db")
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        codigo = _health(tmp_path, "--purge-expired")
    out = capsys.readouterr().out
    assert codigo == 0
    assert "Purgadas" not in out
    assert "no se pudo leer" in out
    assert "ningún fallo activo" not in out


def test_health_con_bd_ilegible_no_dice_que_no_hay_fallos(tmp_path, capsys) -> None:
    """«Sin fallos» y «no pude mirar» son cosas distintas (P-069)."""
    escribir_basura(tmp_path / "mag.db")
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        _health(tmp_path)
    out = capsys.readouterr().out
    assert "ningún fallo activo" not in out
    assert "Registro de fallos (mag.db): no se pudo leer" in out


def test_purge_expired_sin_registro_no_inventa_nada(tmp_path, capsys) -> None:
    with ServidorFalso() as srv:
        _brains(tmp_path, _perfil("vivo", srv.url))
        codigo = _health(tmp_path, "--purge-expired")
    assert codigo == 0
    assert "no existe mag.db" in capsys.readouterr().out
    assert not (tmp_path / "mag.db").exists()


def test_health_timeout_no_positivo_es_error_de_uso(tmp_path, capsys) -> None:
    assert _health(tmp_path, "--timeout", "0") == 2
    assert "--timeout" in capsys.readouterr().out


# --- `mag reset`: el retorno al inicio que promete el plan (§6.6, PC-02) ---
#
# «Cuando un proveedor en cooling se repone, no se vuelve a él a mitad de
# sesión. Se vuelve al inicio de la siguiente sesión, o con `mag reset`.»
# El registro de fallos de mag.db retiene al proveedor recuperado hasta la
# siguiente sesión; `mag reset` lo purga ahora. Los tests de aquí no escriben
# brains.toml a propósito: el reinicio solo toca el registro de fallos.


def _reset(estado: Path) -> int:
    return cli.main(["reset", "--state-dir", str(estado)])


def test_reset_aparece_en_la_ayuda_de_mag(capsys) -> None:
    with pytest.raises(SystemExit) as salida:
        cli.main(["--help"])
    assert salida.value.code == 0
    texto = " ".join(capsys.readouterr().out.split())
    assert "reset" in texto
    assert "purgar el registro de fallos" in texto


def test_reset_devuelve_los_recuperados_y_deja_los_demas(tmp_path, capsys) -> None:
    salud = SaludSqlite(tmp_path / "mag.db")
    salud.guardar(
        ProviderHealth("caducado", "m", HealthState.COOLING, reset_at=1, fails=3)
    )
    salud.guardar(
        ProviderHealth(
            "vigente", "m", HealthState.EXHAUSTED, reset_at=_ahora_ms() + 3_600_000
        )
    )
    salud.guardar(ProviderHealth("muerto", "m", HealthState.AUTH_DEAD))
    codigo = _reset(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0
    assert "Purgadas 1 entradas expiradas" in out
    assert "Sin registro" not in out
    conexion = sqlite3.connect(tmp_path / "mag.db")
    try:
        estados = dict(
            conexion.execute("SELECT provider_id, state FROM provider_health")
        )
    finally:
        conexion.close()
    assert estados == {"caducado": "ok", "vigente": "exhausted", "muerto": "auth_dead"}


def test_reset_no_necesita_brains_toml_ni_sondear_nada(tmp_path, capsys) -> None:
    """Es un comando del registro de fallos, no de los cerebros configurados."""
    SaludSqlite(tmp_path / "mag.db").guardar(
        ProviderHealth("caducado", "m", HealthState.COOLING, reset_at=1)
    )
    codigo = _reset(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0
    assert "Purgadas 1 entradas expiradas" in out
    assert not (tmp_path / "brains.toml").exists()


def test_reset_sin_registro_no_inventa_nada(tmp_path, capsys) -> None:
    codigo = _reset(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0
    assert "no existe mag.db" in out
    assert not (tmp_path / "mag.db").exists()


def test_reset_con_bd_ilegible_no_dice_purgadas(tmp_path, capsys) -> None:
    escribir_basura(tmp_path / "mag.db")
    codigo = _reset(tmp_path)
    out = capsys.readouterr().out
    assert codigo == 0
    assert "Purgadas" not in out
    assert "no se pudo leer" in out


def test_reset_con_bd_de_solo_lectura_informa_cero_y_avisa(tmp_path, capsys) -> None:
    """P-069: sin poder escribir, «Purgadas N» no puede decir N > 0."""
    db = tmp_path / "mag.db"
    SaludSqlite(db).guardar(
        ProviderHealth("caducado", "m", HealthState.COOLING, reset_at=1, fails=3)
    )
    bloquear_escrituras(db)
    _reset(tmp_path)
    out = capsys.readouterr().out
    assert "Purgadas 0 entradas expiradas" in out
    assert "Aviso" in out and "1 entrada" in out and "readonly" in out
    conexion = sqlite3.connect(db)
    try:
        estados = dict(
            conexion.execute("SELECT provider_id, state FROM provider_health")
        )
    finally:
        conexion.close()
    assert estados == {"caducado": "cooling"}
