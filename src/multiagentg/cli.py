"""Command-line interface for MultiAgentG — slices 0-7."""

import argparse
import asyncio
import platform
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__, doctor


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mag",
        description="Agente de ejecución de código en local — cerebro remoto + ejecutor local.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"multiagentg {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    # version
    version_parser = subparsers.add_parser("version", help="Mostrar versión y entorno.")
    version_parser.add_argument("--verbose", action="store_true", help="Incluir intérprete, sistema y arquitectura.")

    # doctor
    doctor_parser = subparsers.add_parser("doctor", help="Comprobar el entorno sin modificar nada.")
    doctor_parser.add_argument("--port", type=int, default=doctor.DEFAULT_PORT, help=f"Puerto a comprobar (por defecto {doctor.DEFAULT_PORT}).")
    doctor_parser.add_argument("--host", default="127.0.0.1", help="Interfaz a comprobar. MultiAgentG nunca usa 0.0.0.0 por defecto.")

    # server (slice 3)
    server_parser = subparsers.add_parser("server", help="Arrancar servidor API local (127.0.0.1 + auth).")
    server_parser.add_argument("--host", default="127.0.0.1", help="Host (por defecto 127.0.0.1, 0.0.0.0 prohibido por defecto).")
    server_parser.add_argument("--port", type=int, default=doctor.DEFAULT_PORT)
    server_parser.add_argument("--data-dir", type=Path, default=None)

    # install-agent / uninstall (slice 5)
    ia_parser = subparsers.add_parser("install-agent", help="Instalar un agente de código bajo demanda.")
    ia_parser.add_argument("name", help="Nombre del agente (claude, codex, aider, opencode, etc.)")
    ia_parser.add_argument("--dry-run", action="store_true")

    un_parser = subparsers.add_parser("uninstall", help="Desinstalar MultiAgentG y limpiar estado.")
    un_parser.add_argument("--purge", action="store_true", help="Borrar también sesiones y datos.")
    un_parser.add_argument("--dry-run", action="store_true")

    # bench (slice 6)
    bench_parser = subparsers.add_parser("bench", help="Medir inteligencia de modelos (30 tareas).")
    bench_parser.add_argument("--models", nargs="+", default=["mock-model"], help="Modelos a medir")
    bench_parser.add_argument("--output", type=Path, default=Path("bench_results.json"))

    # ladder / health (slice 4 helpers)
    ladder_parser = subparsers.add_parser("ladder", help="Mostrar escalera de modelos por bandas.")
    ladder_parser.add_argument("--band", choices=["S", "A", "B", "C", "all"], default="all")

    health_parser = subparsers.add_parser("health", help="Mostrar estado de salud de proveedores.")
    health_parser.add_argument("--purge-expired", action="store_true", help="Purgar entradas expiradas")

    return parser


def _print_version(verbose: bool, stream) -> None:
    stream.write(f"multiagentg {__version__}\n")
    if verbose:
        stream.write(f"python      {platform.python_version()}\n")
        stream.write(f"plataforma  {platform.system()} {platform.release()}\n")
        stream.write(f"arquitectura {platform.machine()}\n")


def _print_doctor(args: argparse.Namespace, stream) -> int:
    checks = doctor.run_all(port=args.port, host=args.host)
    for check in checks:
        stream.write(check.render() + "\n")
    failures = sum(1 for c in checks if c.status is doctor.Status.FAIL)
    stream.write(f"\n{len(checks)} comprobaciones, {failures} con error.\n")
    return doctor.exit_code(checks)


def _run_server(args: argparse.Namespace, stream) -> int:
    from multiagentg.api.server import HAS_FASTAPI, ServerConfig, create_app

    try:
        cfg = ServerConfig(host=args.host, port=args.port, data_dir=args.data_dir)
    except ValueError as e:
        stream.write(f"Error: {e}\n")
        return 1

    if not HAS_FASTAPI:
        stream.write("FastAPI no disponible en este entorno (Python 3.11 sin deps). Servidor requiere Python 3.14 + fastapi[standard].\n")
        stream.write(f"Config validada: host={cfg.host} port={cfg.port} token={cfg.auth_token[:8]}...\n")
        stream.write("Modo simulado: no se arranca servidor real.\n")
        return 0

    # Real server path (requires fastapi + uvicorn)
    try:
        import uvicorn

        from multiagentg.store.sqlite import SqliteStore

        async def _start_store():
            s = SqliteStore(cfg.data_dir / "mag.db")
            await s.start()
            return s

        store = asyncio.run(_start_store())
        app = create_app(cfg, store)

        stream.write(f"MultiAgentG server en http://{cfg.host}:{cfg.port} (auth activa)\n")
        uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")
        return 0
    except Exception as e:
        stream.write(f"Error arrancando servidor: {e}\n")
        return 1


def _run_install_agent(args: argparse.Namespace, stream) -> int:
    from multiagentg.installer import install_agent

    result = install_agent(args.name, dry_run=args.dry_run)
    stream.write(f"{result.message}\n")
    if result.hint:
        stream.write(f"-> {result.hint}\n")
    return 0 if result.success else 1


def _run_uninstall(args: argparse.Namespace, stream) -> int:
    from multiagentg.installer import uninstall

    result = uninstall(purge=args.purge, dry_run=args.dry_run)
    stream.write(f"{result.message}\n")
    if result.hint:
        stream.write(f"-> {result.hint}\n")
    return 0 if result.success else 1


def _run_bench(args: argparse.Namespace, stream) -> int:
    from multiagentg.bench import run_bench

    async def _bench():
        results = await run_bench(args.models, output_path=args.output)
        for r in results:
            stream.write(f"{r.model_ref}: score={r.total_score:.2f} band={r.band} tasks={len(r.task_results)}\n")
        stream.write(f"Resultados guardados en {args.output}\n")

    asyncio.run(_bench())
    return 0


def _run_ladder(args: argparse.Namespace, stream) -> int:
    from multiagentg.ladder import Band, SEED_RANKINGS, sort_by_intelligence

    rankings = list(SEED_RANKINGS)
    if args.band != "all":
        rankings = [r for r in rankings if r.band == args.band]

    sorted_r = sort_by_intelligence(rankings)
    stream.write(f"{'Model':<40} {'Band':<12} {'Score':<8} {'Source'}\n")
    stream.write("-" * 80 + "\n")
    for r in sorted_r:
        score = f"{r.score:.1f}" if r.score is not None else "unmeasured"
        stream.write(f"{r.model_ref:<40} {r.band:<12} {score:<8} {r.source}\n")
    return 0


def _run_health(args: argparse.Namespace, stream) -> int:
    from multiagentg.ladder import HealthState, ProviderHealth, purge_expired

    # Demo health list
    import time

    now = int(time.time() * 1000)
    health_list = [
        ProviderHealth("groq", "llama-3.3-70b", HealthState.OK, last_seen_at=now),
        ProviderHealth("deepseek", "deepseek-chat", HealthState.COOLING, reset_at=now + 60_000, fails=1),
    ]

    if args.purge_expired:
        health_list = purge_expired(health_list, now_ms_val=now)
        stream.write("Purgados expirados\n")

    for h in health_list:
        status = "available" if h.is_available(now) else "unavailable"
        stream.write(f"{h.provider_id}/{h.model_id}: {h.state} ({status}) fails={h.fails}\n")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "version":
        _print_version(args.verbose, sys.stdout)
        return 0
    if args.command == "doctor":
        return _print_doctor(args, sys.stdout)
    if args.command == "server":
        return _run_server(args, sys.stdout)
    if args.command == "install-agent":
        return _run_install_agent(args, sys.stdout)
    if args.command == "uninstall":
        return _run_uninstall(args, sys.stdout)
    if args.command == "bench":
        return _run_bench(args, sys.stdout)
    if args.command == "ladder":
        return _run_ladder(args, sys.stdout)
    if args.command == "health":
        return _run_health(args, sys.stdout)

    parser.print_help(sys.stdout)
    return 0
