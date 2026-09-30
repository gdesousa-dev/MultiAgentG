"""verify: cada comprobación dice OK, FALLO o NO VERIFICADO, y nunca finge."""

import importlib.util
import io
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "verify.py"


def _modulo():
    spec = importlib.util.spec_from_file_location("verify_bajo_prueba", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    sys.modules["verify_bajo_prueba"] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def test_solo_un_fallo_rompe_la_salida():
    verify = _modulo()
    assert verify.codigo_de_salida([("a", "OK", ""), ("b", "NO VERIFICADO", "x")]) == 0
    assert verify.codigo_de_salida([("a", "OK", ""), ("b", "FALLO", "x")]) == 1


def test_estricto_trata_lo_no_verificado_como_fallo():
    verify = _modulo()
    resultados = [("a", "OK", ""), ("b", "NO VERIFICADO", "sin token")]
    assert verify.codigo_de_salida(resultados, estricto=True) == 1


def test_un_estado_desconocido_es_un_error_de_programa():
    verify = _modulo()
    try:
        verify.codigo_de_salida([("a", "QUIZA", "")])
    except ValueError as exc:
        assert "QUIZA" in str(exc)
    else:
        raise AssertionError("un estado inventado no puede pasar por bueno")


def test_lista_las_comprobaciones_sin_ejecutarlas():
    salido = subprocess.run(
        [sys.executable, str(SCRIPT), "--listar"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert salido.returncode == 0, salido.stderr
    nombres = salido.stdout.split()
    for esperado in (
        "puertas_formato",
        "puertas_pytest",
        "servidor_arranca",
        "auth_sin_token_es_401",
        "mcp_llamada_real",
        "shell_ejecuta_un_comando",
        "docker_demonio",
        "github_credenciales",
        "monkey_test",
    ):
        assert esperado in nombres, esperado


def test_los_envoltorios_llaman_al_nucleo():
    ps1 = (RAIZ / "scripts" / "verify.ps1").read_text(encoding="utf-8")
    sh = (RAIZ / "scripts" / "verify.sh").read_text(encoding="utf-8")
    assert "verify.py" in ps1 and "verify.py" in sh
    assert "exit" in ps1.lower() and "exit" in sh


def test_imprime_caracteres_que_la_consola_no_codifica(monkeypatch):
    """Windows con cp1252: un carácter no representable no puede tumbar el informe."""
    verify = _modulo()
    consola = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", consola)
    verify.imprimir("FALLO x � fin")
    consola.flush()
    consola.buffer.seek(0)
    assert consola.buffer.read().startswith(b"FALLO x ")
