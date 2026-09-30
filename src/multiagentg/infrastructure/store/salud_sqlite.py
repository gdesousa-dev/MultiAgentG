"""Salud persistida en SQLite (misma BD, conexión propia síncrona)."""

import sqlite3
from pathlib import Path

from multiagentg.application.ladder.health import (
    HealthState,
    ProviderHealth,
    purge_expired,
)


class SaludSqlite:
    """Adaptador HealthStore sobre mag.db (WAL permite convivir)."""

    def __init__(self, db: Path | str) -> None:
        self._db = str(db)

    def _conectar(self):
        conn = sqlite3.connect(self._db, timeout=10)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS provider_health("
            "provider_id TEXT NOT NULL, model_id TEXT NOT NULL, "
            "state TEXT NOT NULL, reset_at INTEGER, fails INTEGER DEFAULT 0, "
            "last_error TEXT, last_seen_at INTEGER, "
            "PRIMARY KEY(provider_id, model_id))"
        )
        return conn

    def todas(self) -> list[ProviderHealth]:
        """Todas las filas del registro, disponibles o no."""
        conn = self._conectar()
        try:
            filas = conn.execute(
                "SELECT provider_id, model_id, state, reset_at, fails,"
                " last_error, last_seen_at FROM provider_health"
            ).fetchall()
        except Exception:
            return []
        finally:
            conn.close()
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

    def cargar(self) -> dict[str, ProviderHealth]:
        import time

        ahora = int(time.time() * 1000)
        return {h.provider_id: h for h in self.todas() if not h.is_available(ahora)}

    def purgar_expirados(self, ahora_ms: int | None = None) -> int:
        """Devuelve a ok las entradas cooling/exhausted ya vencidas; cuántas."""
        antes = self.todas()
        despues = purge_expired(antes, now_ms_val=ahora_ms)
        cambiadas = [
            d for a, d in zip(antes, despues, strict=True) if a.state != d.state
        ]
        for salud in cambiadas:
            self.guardar(salud)
        return len(cambiadas)

    def guardar(self, salud: ProviderHealth) -> None:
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
        except Exception:
            pass
        finally:
            conn.close()
