"""The provider account model: four methods, one meaning each (B-09).

Pure rules, pure tests: the model raises `CuentaError` for what cannot exist,
and the store that keeps the accounts (`infrastructure/cerebros`) is exercised
in `test_cerebros_cuentas.py`.
"""

import pytest

from multiagentg.domain.cuenta import (
    METODO_CLAVE,
    METODO_COMANDO,
    METODO_ENTORNO,
    METODO_OAUTH,
    METODOS,
    Cuenta,
    CuentaError,
)


def test_los_cuatro_metodos_y_su_orden():
    assert METODOS == ("clave", "oauth", "comando", "entorno")


@pytest.mark.parametrize(
    "metodo,comando,guardada",
    [
        (METODO_CLAVE, "", True),
        (METODO_OAUTH, "", True),
        (METODO_COMANDO, "pass show openai/personal", False),
        (METODO_ENTORNO, "", False),
    ],
)
def test_una_cuenta_por_metodo(metodo, comando, guardada):
    cuenta = Cuenta(
        nombre="personal", metodo=metodo, env="OPENAI_API_KEY", comando=comando
    )
    assert cuenta.metodo == metodo
    assert cuenta.es_guardada() is guardada
    assert cuenta.comando == comando


def test_solo_el_metodo_comando_lleva_comando():
    with pytest.raises(CuentaError, match="método comando necesita el comando"):
        Cuenta(nombre="p", metodo=METODO_COMANDO, env="OPENAI_API_KEY")
    with pytest.raises(CuentaError, match="solo una cuenta de método comando"):
        Cuenta(
            nombre="p",
            metodo=METODO_CLAVE,
            env="OPENAI_API_KEY",
            comando="pass show openai",
        )


@pytest.mark.parametrize(
    "nombre",
    ["", "Con Mayusculas", "con espacio", "../fuera", "a" * 33],
)
def test_un_nombre_de_cuenta_no_valido_se_rechaza(nombre):
    with pytest.raises(CuentaError, match="nombre de cuenta"):
        Cuenta(nombre=nombre, metodo=METODO_ENTORNO, env="OPENAI_API_KEY")


@pytest.mark.parametrize(
    "env",
    ["", "minuscula", "CON ESPACIO", "1EMPIEZA", "A" * 65],
)
def test_una_variable_no_valida_se_rechaza(env):
    with pytest.raises(CuentaError, match="variable"):
        Cuenta(nombre="personal", metodo=METODO_CLAVE, env=env)


def test_un_metodo_que_no_existe_se_rechaza():
    with pytest.raises(CuentaError, match="método"):
        Cuenta(nombre="personal", metodo="telepatia", env="OPENAI_API_KEY")


def test_el_comando_se_guarda_sin_espacios_de_mas():
    cuenta = Cuenta(
        nombre="p",
        metodo=METODO_COMANDO,
        env="OPENAI_API_KEY",
        comando="  pass show openai/personal \n",
    )
    assert cuenta.comando == "pass show openai/personal"
