"""Salud persistida en SQLite (misma BD, conexión propia síncrona)."""

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from multiagentg.application.ladder.health import (
    HealthState,
    ProviderHealth,
    purge_expired,
)


class SaludNoDisponible(Exception):
    """El registro de salud no se puede leer (BD bloqueada, dañada o ausente)."""


@dataclass(frozen=True, slots=True)
class Purga:
    """Resultado de purgar: lo que quedó escrito y lo que no se pudo escribir."""

    persistidas: int
    sin_persistir: int
    motivo: str | None = None


#: The `user_version` of a database whose stored errors carry no credential.
ERRORES_LIMPIOS = 1


def _olvidar_errores_antiguos(conn: sqlite3.Connection) -> None:
    """Borra una vez los errores que guardaron las versiones anteriores.

    Guardaban el texto del proveedor tal cual, y alguno repite la credencial que
    rechaza. No se puede saber cuáles: se borran todos, que solo eran un motivo para
    leer. `secure_delete` hace que tampoco queden en las páginas libres. Una base que
    no se deja escribir se sigue leyendo, y la próxima apertura lo intenta otra vez.
    """
    if conn.execute("PRAGMA user_version").fetchone()[0] >= ERRORES_LIMPIOS:
        return
    try:
        conn.execute("PRAGMA secure_delete = ON")
        conn.execute(
            "UPDATE provider_health SET last_error = NULL WHERE last_error IS NOT NULL"
        )
        conn.execute(f"PRAGMA user_version = {ERRORES_LIMPIOS}")
        conn.commit()
    except sqlite3.Error:
        conn.rollback()


class SaludSqlite:
    """Adaptador HealthStore sobre mag.db (WAL permite convivir).

    El registro es un apoyo del router, no su requisito: que la BD falle no
    debe tumbar una petición. Por eso `cargar` y `guardar` no lanzan, pero
    tampoco mienten: `guardar` dice si persistió (`error` guarda el motivo si
    no) y `todas` distingue «sin registro» (lista vacía) de «no se pudo leer»
    (`SaludNoDisponible`), que es lo que `mag health` enseña al usuario.
    """

    def __init__(self, db: Path | str) -> None:
        self._db = str(db)
        self.error: str | None = None

    def _conectar(self):
        conn = sqlite3.connect(self._db, timeout=10)
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS provider_health("
                "provider_id TEXT NOT NULL, model_id TEXT NOT NULL, "
                "state TEXT NOT NULL, reset_at INTEGER, fails INTEGER DEFAULT 0, "
                "last_error TEXT, last_seen_at INTEGER, "
                "PRIMARY KEY(provider_id, model_id))"
            )
            _olvidar_errores_antiguos(conn)
        except sqlite3.Error:
            conn.close()
            raise
        return conn

    def todas(self) -> list[ProviderHealth]:
        """Todas las filas del registro, disponibles o no.

        Lista vacía si no hay registro; `SaludNoDisponible` si no se pudo leer.
        """
        try:
            conn = self._conectar()
            try:
                filas = conn.execute(
                    "SELECT provider_id, model_id, state, reset_at, fails,"
                    " last_error, last_seen_at FROM provider_health"
                ).fetchall()
            finally:
                conn.close()
        except sqlite3.Error as e:
            raise SaludNoDisponible(str(e)) from e
        salud = []
        for f in filas:
            try:
                estado = HealthState(f[2])
            except ValueError:
                continue
            salud.append(
                ProviderHealth(
                    provider_id=f[0],
                    model_id=f[1],
                    state=estado,
                    reset_at=f[3],
                    fails=f[4] or 0,
                    last_error=f[5],
                    last_seen_at=f[6],
                )
            )
        return salud

    def fallos_activos(self, ahora_ms: int | None = None) -> dict[str, ProviderHealth]:
        """Los proveedores que hoy no están disponibles; lanza si no se puede leer."""
        ahora = ahora_ms if ahora_ms is not None else int(time.time() * 1000)
        return {h.provider_id: h for h in self.todas() if not h.is_available(ahora)}

    def cargar(self) -> dict[str, ProviderHealth]:
        """Lo que el router necesita al nacer; si no se puede leer, nada previo."""
        try:
            return self.fallos_activos()
        except SaludNoDisponible as e:
            self.error = str(e)
            return {}

    def purgar_expirados(self, ahora_ms: int | None = None) -> Purga:
        """Devuelve a ok las entradas cooling/exhausted ya vencidas.

        Cuenta solo las que quedaron escritas; las que no se pudieron guardar
        van aparte (`sin_persistir`, con el primer `motivo`). Si el registro no
        se puede ni leer, lanza `SaludNoDisponible`.
        """
        antes = self.todas()
        despues = purge_expired(antes, now_ms_val=ahora_ms)
        cambiadas = [
            d for a, d in zip(antes, despues, strict=True) if a.state != d.state
        ]
        persistidas = 0
        motivo = None
        for salud in cambiadas:
            if self.guardar(salud):
                persistidas += 1
            elif motivo is None:
                motivo = self.error
        return Purga(persistidas, len(cambiadas) - persistidas, motivo)

    def guardar(self, salud: ProviderHealth) -> bool:
        """Escribe la entrada; devuelve si quedó persistida (sin lanzar)."""
        try:
            conn = self._conectar()
            try:
                conn.execute(
                    "INSERT INTO provider_health(provider_id, model_id, state,"
                    " reset_at, fails, last_error, last_seen_at)"
                    " VALUES(?,?,?,?,?,?,?)"
                    " ON CONFLICT(provider_id, model_id) DO UPDATE SET"
                    " state=excluded.state, reset_at=excluded.reset_at,"
                    " fails=excluded.fails, last_error=excluded.last_error,"
                    " last_seen_at=excluded.last_seen_at",
                    (
                        salud.provider_id,
                        salud.model_id,
                        salud.state.value,
                        salud.reset_at,
                        salud.fails,
                        salud.last_error,
                        salud.last_seen_at,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        except sqlite3.Error as e:
            self.error = str(e)
            return False
        self.error = None
        return True
