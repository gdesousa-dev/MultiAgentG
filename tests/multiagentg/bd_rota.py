"""Bases de datos rotas de mentira pero con errores de SQLite de verdad.

Sirven a los tests del registro de salud (`mag.db`): el que no se puede escribir
y el que ni siquiera es SQLite. Son iguales en Linux y en Windows.
"""

import sqlite3
from pathlib import Path


def bloquear_escrituras(db: Path) -> None:
    """Deja `mag.db` rechazando toda escritura, como una base de solo lectura.

    SQLite de verdad diciendo «attempt to write a readonly database»: con un
    disparador y no con permisos de fichero, porque root en Linux se salta los
    permisos y Windows usa otro mecanismo; así el test es igual en los dos.
    """
    conexion = sqlite3.connect(db)
    try:
        conexion.executescript(
            "CREATE TABLE IF NOT EXISTS provider_health("
            "provider_id TEXT NOT NULL, model_id TEXT NOT NULL, "
            "state TEXT NOT NULL, reset_at INTEGER, fails INTEGER DEFAULT 0, "
            "last_error TEXT, last_seen_at INTEGER, "
            "PRIMARY KEY(provider_id, model_id));"
            "CREATE TRIGGER sin_insertar BEFORE INSERT ON provider_health "
            "BEGIN SELECT RAISE(ABORT, 'attempt to write a readonly database'); END;"
            "CREATE TRIGGER sin_actualizar BEFORE UPDATE ON provider_health "
            "BEGIN SELECT RAISE(ABORT, 'attempt to write a readonly database'); END;"
        )
        conexion.commit()
    finally:
        conexion.close()


def escribir_basura(db: Path) -> None:
    """Un `mag.db` que no es SQLite (la cabecera no casa)."""
    db.write_bytes(b"esto no es una base de datos sqlite, ni de lejos " * 20)
