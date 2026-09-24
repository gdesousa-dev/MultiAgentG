"""Command-line interface for MultiAgentG — slices 0-7 + C11 batch."""

import argparse
import asyncio
import os
import platform
import sys
from collections.abc import Sequence
from pathlib import Path

from multiagentg import __version__
from multiagentg.infrastructure import doctor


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

    version_parser = subparsers.add_parser("version", help="Mostrar versión y entorno.")
    version_parser.add_argument(
        "--verbose",
        action="store_true",
        help="Incluir intérprete, sistema y arquitectura.",
    )

    doctor_parser = subparsers.add_parser(
        "doctor", help="Comprobar el entorno sin modificar nada."
    )
    doctor_parser.add_argument(
        "--port",
        type=int,
        default=doctor.DEFAULT_PORT,
        help=f"Puerto a comprobar (por defecto {doctor.DEFAULT_PORT}).",
    )
    doctor_parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Interfaz a comprobar. MultiAgentG nunca usa 0.0.0.0 por defecto.",
    )

    server_parser = subparsers.add_parser(
        "server", help="Arrancar servidor API local (127.0.0.1 + auth, batch)."
    )
    server_parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host de escucha. Siempre 127.0.0.1: un comodín o una IP de LAN no arranca.",
    )
    server_parser.add_argument("--port", type=int, default=doctor.DEFAULT_PORT)
    server_parser.add_argument("--data-dir", type=Path, default=None)
    server_parser.add_argument(
        "--auth-token",
        default=None,
        help=(
            "Token Bearer para /v1 y /api (precede a MAG_AUTH_TOKEN; "
            "sin ninguno se genera uno por arranque que no se muestra)."
        ),
    )

    ia_parser = subparsers.add_parser(
        "install-agent", help="Instalar un agente de código bajo demanda."
    )
    ia_parser.add_argument(
        "name", help="Nombre del agente (claude, codex, aider, opencode, etc.)"
    )
    ia_parser.add_argument("--dry-run", action="store_true")

    un_parser = subparsers.add_parser(
        "uninstall", help="Desinstalar MultiAgentG y limpiar estado."
    )
    un_parser.add_argument(
        "--purge", action="store_true", help="Borrar también sesiones y datos."
    )
    un_parser.add_argument("--dry-run", action="store_true")

    bench_parser = subparsers.add_parser(
        "bench", help="Medir inteligencia de modelos (30 tareas)."
    )
    bench_parser.add_argument(
        "--models", nargs="+", default=["mock-model"], help="Modelos a medir"
    )
    bench_parser.add_argument("--output", type=Path, default=Path("bench_results.json"))

    ladder_parser = subparsers.add_parser(
        "ladder", help="Mostrar escalera de modelos por bandas."
    )
    ladder_parser.add_argument(
        "--band", choices=["S", "A", "B", "C", "all"], default="all"
    )

    health_parser = subparsers.add_parser(
        "health", help="Mostrar estado de salud de proveedores."
    )
    health_parser.add_argument(
        "--purge-expired", action="store_true", help="Purgar entradas expiradas"
    )

    chips_parser = subparsers.add_parser(
        "modules",
        help="Cortes atómicos sobre componentes/: estado, siguiente corte y verificación.",
    )
    chips_parser.add_argument(
        "--next", action="store_true", help="Orden de trabajo del siguiente module."
    )
    chips_parser.add_argument(
        "--show", metavar="ID", default=None, help="Detalle de un module concreto."
    )
    chips_parser.add_argument(
        "--list",
        dest="list_all",
        action="store_true",
        help="Todos los modules con su presupuesto.",
    )
    chips_parser.add_argument(
        "--verify",
        metavar="ID",
        default=None,
        help="Comprueba un module: evidencia + que lo copiado no importe openhands.*",
    )
    chips_parser.add_argument(
        "--unidades",
        metavar="ID",
        default=None,
        help="Detalle unidad por unidad: qué se leyó, qué se decidió y qué se talló.",
    )

    layers_parser = subparsers.add_parser(
        "capas", help="Arquitectura por capas: mapa real y regla de dependencias."
    )
    layers_parser.add_argument(
        "--check", action="store_true", help="Exit 1 si se rompe alguna regla (R1..R6)."
    )
    layers_parser.add_argument(
        "--grafo",
        action="store_true",
        help="El grafo horizontal: cada componente y con quién habla.",
    )
    layers_parser.add_argument(
        "--puertos",
        action="store_true",
        help="Inventario de puertos: qué contrato y quién lo implementa.",
    )

    components_parser = subparsers.add_parser(
        "components", help="componentes OSS: qué robar de AgentServer, aider y SWE-agent."
    )
    components_parser.add_argument(
        "--modules", action="store_true", help="Mapa hueco → fichero concreto."
    )
    components_parser.add_argument(
        "--gaps",
        action="store_true",
        help="Resumen por hueco (fetch, edicion, permisos…).",
    )
    components_parser.add_argument(
        "--status",
        action="store_true",
        help="Estado de los árboles vs manifiesto/commit.",
    )
    components_parser.add_argument(
        "--import",
        dest="do_import",
        action="store_true",
        help="Copiar los árboles completos a componentes/ (versionado) con su manifiesto.",
    )
    components_parser.add_argument(
        "--with-assets",
        action="store_true",
        help="No omitir binarios grandes al importar (vídeos, zips, gifs).",
    )
    components_parser.add_argument(
        "--plan",
        action="store_true",
        help="Imprimir los comandos de clonado (no ejecuta nada).",
    )
    components_parser.add_argument(
        "--fetch",
        action="store_true",
        help="Clonar los componentes que falten (descarga red).",
    )
    components_parser.add_argument(
        "--NOTICES", action="store_true", help="Bloques listos para NOTICES.md."
    )
    components_parser.add_argument(
        "--root",
        type=Path,
        default=None,
        help=(
            "Raíz de los árboles de componentes (por defecto componentes/). "
            "La caché de clones va al lado, en .componentes-cache/."
        ),
    )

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


def _vendor_dir(anchor: Path | None = None) -> Path | None:
    """Raíz vendor con el SDK vendido, si está materializada.

    Puro y sin imports del vendor (testeable sin tenerlo).
    """
    base = Path(anchor) if anchor is not None else Path(__file__)
    for parent in base.resolve().parents:
        candidate = parent / "vendor"
        if (candidate / "openhands").is_dir():
            return candidate
    return None


def _run_server(args: argparse.Namespace, stream) -> int:
    # Bind lo decide el montaje batch de C11: siempre 127.0.0.1, haya auth o no.
    # Auth siempre activa, token nuestro, loopback, tiempo constante, .env nunca
    # commiteado. Sin telemetría. Persistencia: FileStore vendido (JSON) convive
    # con SqliteStore epoch/cursor (única BD SQL).
    # El namespace PEP 420 del vendido solo resuelve con vendor/ en el path, y
    # la sonda VENDOR_AVAILABLE corre al importar agent_server: esto va ANTES
    # de ese import (medido en vivo 2026-09-24). Solo el arranque real toca
    # sys.path.
    vendor = _vendor_dir()
    if vendor is not None and str(vendor) not in sys.path:
        sys.path.insert(0, str(vendor))
    from multiagentg.infrastructure.agent_server import resolve_bind_host

    try:
        host = resolve_bind_host(args.host, auth_enabled=True)
    except ValueError as e:
        stream.write(f"Error: {e}\n")
        return 1

    from multiagentg.infrastructure.api.server import ServerConfig as LegacyConfig

    # Flag > entorno > generado (el generado no se muestra: sin flag ni env,
    # /v1 queda inusable — P-016). Vacío cuenta como ausente, nunca como token.
    auth_token = args.auth_token or os.environ.get("MAG_AUTH_TOKEN") or None
    try:
        legacy_cfg = LegacyConfig(
            host=host, port=args.port, data_dir=args.data_dir, auth_token=auth_token
        )
    except ValueError as e:
        stream.write(f"Error: {e}\n")
        return 1

    try:
        import uvicorn

        from multiagentg.infrastructure.agent_server import (
            VENDOR_AVAILABLE,
            create_app_for_mag,
            mount_for_mag,
        )
        from multiagentg.infrastructure.store.sqlite import SqliteStore

        async def _start_store():
            s = SqliteStore(legacy_cfg.data_dir / "mag.db")
            await s.start()
            return s

        store = asyncio.run(_start_store())

        conversations_path = legacy_cfg.data_dir / "conversations"
        workspace_path = legacy_cfg.data_dir / "workspace"

        mount = mount_for_mag(
            store,
            host=legacy_cfg.host,
            port=legacy_cfg.port,
            auth_token=legacy_cfg.auth_token,
        )

        from multiagentg.presentation.ui import is_built as ui_is_built
        from multiagentg.presentation.ui import ui_dir as ui_dir_of

        static_dir = ui_dir_of() if ui_is_built() else None
        app, mount = create_app_for_mag(
            store,
            host=mount.host,
            port=mount.port,
            auth_token=mount.auth_token,
            conversations_path=conversations_path,
            workspace_path=workspace_path,
            static_files_path=static_dir,
        )

        stream.write(
            f"MultiAgentG server en http://{mount.host}:{mount.port} "
            f"(auth activa, vendor={'sí' if VENDOR_AVAILABLE else 'stub 3.11'}, "
            f"telemetría=none, /api/* + /v1/*)\n"
        )
        stream.write(
            f"  epoch={mount.epoch[:8]}... cursor={mount.cursor} "
            f"db={legacy_cfg.data_dir / 'mag.db'}\n"
        )
        if not VENDOR_AVAILABLE:
            stream.write(
                "  Nota: taller 3.11 no importa vendor (PEP 695). "
                "En CI 3.14 arranca buque completo.\n"
            )

        uvicorn.run(app, host=mount.host, port=mount.port, log_level="info")
        return 0
    except Exception as e:
        stream.write(f"Error arrancando servidor: {e}\n")
        import traceback

        stream.write(traceback.format_exc() + "\n")
        return 1


def _run_install_agent(args: argparse.Namespace, stream) -> int:
    from multiagentg.infrastructure.installer import install_agent

    result = install_agent(args.name, dry_run=args.dry_run)
    stream.write(f"{result.message}\n")
    if result.hint:
        stream.write(f"-> {result.hint}\n")
    return 0 if result.success else 1


def _run_uninstall(args: argparse.Namespace, stream) -> int:
    from multiagentg.infrastructure.installer import uninstall

    result = uninstall(purge=args.purge, dry_run=args.dry_run)
    stream.write(f"{result.message}\n")
    if result.hint:
        stream.write(f"-> {result.hint}\n")
    return 0 if result.success else 1


def _run_bench(args: argparse.Namespace, stream) -> int:
    from multiagentg.application.bench import run_bench

    async def _bench():
        results = await run_bench(args.models, output_path=args.output)
        for r in results:
            stream.write(
                f"{r.model_ref}: score={r.total_score:.2f} band={r.band} tasks={len(r.task_results)}\n"
            )
        stream.write(f"Resultados guardados en {args.output}\n")

    asyncio.run(_bench())
    return 0


def _run_ladder(args: argparse.Namespace, stream) -> int:
    from multiagentg.application.ladder import SEED_RANKINGS, sort_by_intelligence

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
    import time

    from multiagentg.application.ladder import (
        HealthState,
        ProviderHealth,
        purge_expired,
    )

    now = int(time.time() * 1000)
    health_list = [
        ProviderHealth("groq", "llama-3.3-70b", HealthState.OK, last_seen_at=now),
        ProviderHealth(
            "deepseek",
            "deepseek-chat",
            HealthState.COOLING,
            reset_at=now + 60_000,
            fails=1,
        ),
    ]

    if args.purge_expired:
        health_list = purge_expired(health_list, now_ms_val=now)
        stream.write("Purgados expirados\n")

    for h in health_list:
        status = "available" if h.is_available(now) else "unavailable"
        stream.write(
            f"{h.provider_id}/{h.model_id}: {h.state} ({status}) fails={h.fails}\n"
        )
    return 0


def _run_layers(args: argparse.Namespace, stream) -> int:
    from multiagentg.tooling import layers

    if args.check:
        return layers.check()
    if args.grafo:
        stream.write(layers.render_graph() + "\n")
        return 0
    if args.puertos:
        stream.write(layers.render_ports() + "\n")
        return 0
    stream.write(layers.render_map() + "\n\n" + layers.render_violations() + "\n")
    return 0


def _run_chips(args: argparse.Namespace, stream) -> int:
    from multiagentg.tooling import modules as ledger

    if args.unidades:
        module = ledger.get(args.unidades)
        stream.write(ledger.render_units(module) + "\n")
        return 0

    if args.verify:
        module = ledger.get(args.verify)
        present, missing = ledger.evidence(module)
        stream.write(f"module {module.label} — {module.title}\n")
        stream.write(
            f"  evidencia presente : {len(present)}/{len(module.targets)} ficheros\n"
        )
        for path in present:
            stream.write(f"    [ok] {path}\n")
        for path in missing:
            stream.write(f"    [--] {path}\n")
        offenders = ledger.leftover_vendored_imports(module)
        if offenders:
            stream.write(
                f"  enlazado al vendor : {len(offenders)} imports de openhands.*\n"
            )
            for offender in offenders[:10]:
                stream.write(f"    [!] {offender}\n")
        elif module.vendor_wired:
            stream.write("  enlazado al vendor : a propósito (module cableado)\n")
            stream.write(f"    motivo: {module.vendor_wired}\n")
        else:
            stream.write("  enlazado al vendor : ninguno (sobre verdad)\n")
        stream.write(f"  origen medido      : {ledger.source_loc(module)} líneas\n")
        return 0 if not missing and not offenders else 1

    if args.show:
        module = ledger.get(args.show)
        state = ledger.state(module, {c.id: ledger.state(c, {}) for c in ledger.modules})
        stream.write(ledger.render_work_order(module, state) + "\n")
        return 0

    if args.next:
        upcoming = ledger.next_chip()
        if upcoming is None:
            stream.write("No queda ningún module: las piedras están terminadas.\n")
            return 0
        module, state = upcoming
        stream.write(ledger.render_work_order(module, state) + "\n")
        stream.write(
            "\nRegla: este module, entero y solo este; **un commit** por unidad\n"
            "creada, cada uno verificado. El module no entra de una pieza: se talla.\n"
        )
        return 0

    if args.list_all:
        for module in ledger.modules:
            deps = ", ".join(module.deps_new) if module.deps_new else "—"
            stream.write(
                f"{module.id:<6}{module.loc:>7} líneas  {module.kind.value:<8} {module.title}\n"
            )
            stream.write(f"{'':<6}{'':>7}          deps nuevas: {deps}\n")
        return 0

    stream.write(ledger.render_status() + "\n")
    return 0


def _run_components(args: argparse.Namespace, stream) -> int:
    from multiagentg.tooling import components as catalog

    root = catalog.components_root(args.root)

    if args.plan:
        for line in catalog.user_commands(root):
            stream.write(line + "\n")
        return 0

    if args.fetch:
        cache = catalog.clone_cache_dir(root)
        stream.write(f"Clonando componentes en {cache} (caché, ignorada por git)...\n")
        statuses = catalog.fetch(root)
        for status in statuses:
            stream.write(status.render() + "\n")
        stream.write("\nAhora: mag components --import  (copia los árboles a componentes/)\n")
        return catalog.exit_code(statuses)

    if args.do_import:
        cache = catalog.clone_cache_dir(root)
        if not cache.is_dir():
            stream.write(
                f"No hay caché de clones en {cache}. Ejecuta antes: mag components --fetch\n"
            )
            return 1
        stream.write(f"Importando árboles completos a {root}...\n")
        reports = catalog.import_all(cache, root, with_assets=args.with_assets)
        for report in reports:
            stream.write(report.render() + "\n")
        total_files = sum(r.copied for r in reports)
        total_mb = sum(r.total_bytes for r in reports) / 1e6
        skipped = sum(r.skipped for r in reports)
        stream.write(f"\n{total_files} ficheros, {total_mb:.1f} MB dentro del repo")
        if skipped:
            stream.write(
                f" ({skipped} assets grandes omitidos; lista en componentes/*.skipped.txt)"
            )
        stream.write("\nManifiestos: componentes/<repo>.sha256\n")
        return 0

    if args.modules:
        current = None
        for module in catalog.MODULES:
            if module.gap is not current:
                current = module.gap
                stream.write(f"\n[{current.value}]\n")
            stream.write(
                f"  {module.verdict.value:<11} {module.loc:>6}  {module.component_id}/{module.path}\n"
            )
            stream.write(f"  {'':<11} {'':>6}  → {module.note}\n")
        stream.write(f"\nTotal mapeado: {sum(m.loc for m in catalog.MODULES)} líneas. ")
        stream.write(f"Módulos marcados 'copiar': {catalog.copy_budget()} líneas.\n")
        return 0

    if args.gaps:
        for gap in catalog.Gap:
            modules = catalog.modules_for(gap)
            loc = sum(m.loc for m in modules)
            stream.write(
                f"{gap.value:<10} {len(modules):>2} ficheros  {loc:>6} líneas\n"
            )
        return 0

    if args.NOTICES:
        for component in catalog.components:
            stream.write(catalog.NOTICES_block(component) + "\n")
        return 0

    if args.status:
        statuses = catalog.checkout_status(root)
        for status in statuses:
            stream.write(status.render() + "\n")
        return catalog.exit_code(statuses)

    stream.write(
        f"{'componente':<18} {'Licencia':<12} {'Prod':>7} {'Tests':>8} {'Veredicto':<11} Repo\n"
    )
    stream.write("-" * 110 + "\n")
    for component in catalog.components:
        tests = str(component.tests_loc) if component.tests_loc else "n/d"
        stream.write(
            f"{component.id:<18} {component.short_license:<12} {component.prod_loc:>7} "
            f"{tests:>8} {component.verdict.value:<11} {component.repo}@{component.short_commit}\n"
        )
    stream.write(
        "\nLíneas medidas con wc -l sobre el clon del commit pinneado (2026-09-17).\n"
    )
    stream.write("GPL-3.0 ! = copyleft: solo lectura, no se copia código.\n")
    stream.write(
        f"Raíz de clones: {root}  (mag components --plan | --fetch | --status | --modules)\n"
    )
    stream.write("Detalle y veredictos: docs/componentes.md\n")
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
    if args.command == "capas":
        return _run_layers(args, sys.stdout)
    if args.command == "modules":
        return _run_chips(args, sys.stdout)
    if args.command == "components":
        return _run_components(args, sys.stdout)

    parser.print_help(sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
