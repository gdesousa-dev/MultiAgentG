"""Measured rankings persisted in SQLite (same database, own connection).

`model_rankings` is the destination the owner chose for `mag bench` (P-065,
decision of 2026-11-07): the bench files each measurement there with
`source = "bench"`, and the router reads it to know the band in force instead of
the one `brains.toml` declares. The table already exists in the code store's
schema (`infrastructure/store/sqlite.py:215`) and nothing wrote or read it until
this adapter.

The connection is its own, as in `salud_sqlite.py`, because this runs beside the
server and the CLI: WAL lets them coexist. The table is created with
`CREATE TABLE IF NOT EXISTS` — the same statement the schema declares — so an
installation whose `mag.db` predates the table gets it without a migration, and
no existing column changes.
"""

import sqlite3
from pathlib import Path

from multiagentg.application.ladder.ranking import Band, ModelRanking
from multiagentg.application.ladder.vigencia import RankingsStore

#: The same DDL the code store declares for the table: a row per measured model
#: reference, keyed by `model_ref`, with the band, the score and when it was
#: measured. Copying it instead of importing it keeps this adapter independent
#: of the code store's connection.
_DDL_MODEL_RANKINGS = (
    "CREATE TABLE IF NOT EXISTS model_rankings("
    "model_ref TEXT PRIMARY KEY NOT NULL, "
    "band TEXT NOT NULL CHECK(band IN ('S','A','B','C','unmeasured')), "
    "score REAL, context_window INTEGER, supports_tools INTEGER, "
    "measured_at INTEGER, source TEXT NOT NULL, notes TEXT)"
)

_COLUMNAS = (
    "model_ref, band, score, context_window, supports_tools, measured_at, source, notes"
)


class RankingsNoDisponibles(Exception):
    """The ranking table cannot be read (database locked, corrupt or absent)."""


class RankingsSqlite(RankingsStore):
    """`RankingsStore` adapter over `mag.db`.

    As with health, the record is an aid to the router and not a requirement:
    `cargar` does not raise when the database fails, and `guardar` says whether
    the row was filed. A database that does not exist yet has nothing measured,
    so reading it answers "nothing" instead of creating the file.
    """

    def __init__(self, db: Path | str) -> None:
        self._db = str(db)
        self.error: str | None = None

    @property
    def ruta(self) -> str:
        """The database file, so a message can name it without knowing the adapter."""
        return self._db

    def _tabla(self, conn: sqlite3.Connection) -> bool:
        fila = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_rankings'"
        ).fetchone()
        return fila is not None

    def _conectar(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db, timeout=10)
        try:
            conn.execute(_DDL_MODEL_RANKINGS)
        except sqlite3.Error:
            conn.close()
            raise
        return conn

    def todas(self) -> list[ModelRanking]:
        """Every row of the table, whether it is in force or not.

        An empty list when there is nothing measured; `RankingsNoDisponibles`
        when the table cannot be read.
        """
        if not Path(self._db).exists():
            return []
        try:
            conn = sqlite3.connect(self._db, timeout=10)
            try:
                if not self._tabla(conn):
                    return []
                filas = conn.execute(
                    f"SELECT {_COLUMNAS} FROM model_rankings"
                ).fetchall()
            finally:
                conn.close()
        except sqlite3.Error as e:
            raise RankingsNoDisponibles(str(e)) from e
        rankings = []
        for fila in filas:
            ranking = self._a_ranking(fila)
            if ranking is not None:
                rankings.append(ranking)
        return rankings

    def cargar(self) -> list[ModelRanking]:
        """What the router needs at birth; if it cannot be read, nothing measured."""
        try:
            filas = self.todas()
        except RankingsNoDisponibles as e:
            self.error = str(e)
            return []
        self.error = None
        return filas

    def guardar(self, ranking: ModelRanking) -> bool:
        """Files the row (a newer measurement replaces the one for that reference).

        Returns whether it was filed, without raising: `error` keeps the reason
        when it was not.
        """
        soporta = ranking.supports_tools
        try:
            conn = self._conectar()
            try:
                conn.execute(
                    f"INSERT INTO model_rankings({_COLUMNAS})"
                    " VALUES(?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(model_ref) DO UPDATE SET"
                    " band=excluded.band, score=excluded.score,"
                    " context_window=excluded.context_window,"
                    " supports_tools=excluded.supports_tools,"
                    " measured_at=excluded.measured_at, source=excluded.source,"
                    " notes=excluded.notes",
                    (
                        ranking.model_ref,
                        str(ranking.band),
                        ranking.score,
                        ranking.context_window,
                        None if soporta is None else int(soporta),
                        ranking.measured_at,
                        ranking.source,
                        ranking.notes,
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

    @staticmethod
    def _a_ranking(fila: tuple[object, ...]) -> ModelRanking | None:
        """The row as a ranking, or None when its band is not one of the five.

        SQLite hands the columns back as `object`; what is not a number is not a
        score or a context window, and a row that lies about its band is skipped
        rather than guessed (`vigencia` then treats it as no measurement).
        """
        banda = fila[1]
        puntuacion = fila[2]
        contexto = fila[3]
        soporta = fila[4]
        medido = fila[5]
        try:
            band = Band(str(banda))
        except ValueError:
            return None
        return ModelRanking(
            model_ref=str(fila[0]),
            band=band,
            score=float(puntuacion) if isinstance(puntuacion, int | float) else None,
            context_window=int(contexto) if isinstance(contexto, int) else None,
            supports_tools=None if soporta is None else bool(soporta),
            measured_at=int(medido) if isinstance(medido, int) else None,
            source=str(fila[6]),
            notes="" if fila[7] is None else str(fila[7]),
        )
