"""Primera arranque: flag pendiente + proyecto por defecto."""

from multiagentg.application.onboarding import (
    arranque_pendiente,
    completar_arranque,
)


def test_primer_arranque_pendiente_y_se_completa(tmp_path):
    assert arranque_pendiente(tmp_path) is True
    proyecto = completar_arranque(tmp_path, crear_proyecto=True)
    assert proyecto is not None and proyecto.is_dir()
    assert arranque_pendiente(tmp_path) is False


def test_segundo_arranque_no_duplica(tmp_path):
    completar_arranque(tmp_path, crear_proyecto=True)
    assert completar_arranque(tmp_path, crear_proyecto=True) is None
    assert arranque_pendiente(tmp_path) is False


def test_sin_proyecto_solo_marca(tmp_path):
    assert completar_arranque(tmp_path, crear_proyecto=False) is None
    assert arranque_pendiente(tmp_path) is False
