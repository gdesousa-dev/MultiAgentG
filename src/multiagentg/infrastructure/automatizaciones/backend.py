"""El backend de corridas del producto, que el servicio vendido usa en modo local.

Cumple el contrato `ExecutionBackend` del servicio (lo que su despachador y su
vigilante piden) con el `EjecutorDeCorridas` del producto: el «entorno de
ejecución» es el propio servidor (que ya es el servidor de agentes), y la corrida
es un proceso suyo, no un comando de shell en un entorno aislado.

Importa lo vendido, así que se carga después de `preparar_vendor()`.
"""

from openhands.automation.backends.base import ExecutionBackend, ExecutionContext
from openhands.automation.exceptions import (
    ConcurrencyLimitReachedError,
    PermanentDispatchError,
)
from openhands.automation.execution import DispatchResult
from openhands.automation.utils.agent_server import (
    VerificationOutcome,
    VerificationResult,
)

from multiagentg.infrastructure.automatizaciones.config import ConfigAutomatizaciones
from multiagentg.infrastructure.automatizaciones.ejecutor import (
    EjecutorDeCorridas,
    HuecoAgotado,
)
from multiagentg.infrastructure.automatizaciones.guiones import GuionNoAdmitido


class BackendDeProcesos(ExecutionBackend):
    """Una corrida = un proceso del producto, con los topes del ejecutor."""

    def __init__(
        self, run, config: ConfigAutomatizaciones, ejecutor: EjecutorDeCorridas
    ) -> None:
        self._run = run
        self._config = config
        self._ejecutor = ejecutor

    @property
    def is_local_mode(self) -> bool:
        return True

    @property
    def _run_id(self) -> str:
        return str(self._run.id)

    async def get_execution_context(self, client) -> ExecutionContext:
        """Reserva un hueco de corridas a la vez; sin hueco a tiempo, la salta."""
        try:
            await self._ejecutor.esperar_hueco(self._run_id)
        except HuecoAgotado as e:
            raise ConcurrencyLimitReachedError(str(e)) from e
        return ExecutionContext(
            agent_url=self._config.url,
            session_key=self._config.token,
            sandbox_id=None,
        )

    async def release_context(self, client, ctx) -> None:
        """Solo se llama si la corrida falló antes de lanzarse: devuelve el hueco."""
        self._ejecutor.soltar_hueco(self._run_id)

    async def get_api_key(self) -> str:
        return self._config.token

    def build_env_vars(self) -> dict[str, str]:
        """Lo que el guion necesita para hablar con el servidor, por loopback."""
        return {
            "AGENT_SERVER_URL": self._config.url,
            "SESSION_API_KEY": self._config.token,
            "OH_SESSION_API_KEYS_0": self._config.token,
            "WORKSPACE_BASE": self.get_work_dir(self._run_id),
            "AUTOMATION_CALLBACK_API_KEY": self._config.token,
        }

    def get_work_dir(self, run_id: str) -> str:
        return str(self._config.raiz_de_corridas / run_id)

    async def execute(
        self,
        *,
        ctx,
        entrypoint,
        tarball_source,
        work_dir,
        env_vars=None,
        timeout=None,
        run_id=None,
    ) -> DispatchResult:
        run_id = run_id or self._run_id
        if not isinstance(tarball_source, bytes):
            raise PermanentDispatchError(
                "una automatización con el paquete en una URL no se ejecuta en "
                "local: solo las de tipo preset, guardadas por el propio producto"
            )
        try:
            pid = await self._ejecutor.lanzar(
                run_id=run_id,
                paquete=tarball_source,
                entorno=dict(env_vars or {}),
                duracion_s=int(timeout or self._config.topes.duracion_defecto_s),
            )
        except GuionNoAdmitido as e:
            raise PermanentDispatchError(str(e)) from e
        except (OSError, RuntimeError, ValueError) as e:
            return DispatchResult(success=False, error=str(e))
        return DispatchResult(success=True, bash_command_id=f"proceso-{pid}")

    async def verify_run(self, run_id: str) -> VerificationResult:
        estado = self._ejecutor.estado(run_id)
        if estado is None:
            return VerificationResult(
                outcome=VerificationOutcome.ENVIRONMENT_UNAVAILABLE,
                detail=(
                    "el servidor se reinició mientras la corrida estaba en marcha: "
                    "su proceso ya no existe"
                ),
            )
        if estado.viva:
            return VerificationResult(
                outcome=VerificationOutcome.STILL_RUNNING,
                detail="Command still running",
            )
        if estado.codigo == 0:
            return VerificationResult(
                outcome=VerificationOutcome.COMPLETED, exit_code=0, stdout=estado.cola
            )
        motivo = f"{estado.motivo}\n" if estado.motivo else ""
        return VerificationResult(
            outcome=VerificationOutcome.FAILED,
            exit_code=estado.codigo,
            stderr=motivo + estado.cola,
        )

    async def cleanup_after_verification(self, run_id: str) -> None:
        """Nada que limpiar: el servidor sigue en marcha y la carpeta caduca sola."""
