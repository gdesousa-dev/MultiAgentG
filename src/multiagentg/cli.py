"""Command-line interface for MultiAgentG."""


import argparse
import platform
import sys
from collections.abc import Sequence

from . import __version__, doctor


def build_parser() -> argparse.ArgumentParser:
    """Assemble the argument parser."""
    parser = argparse.ArgumentParser(
        prog="mag",
        description="Agente de ejecución de código en local.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"multiagentg {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    version_parser = subparsers.add_parser(
        "version",
        help="Mostrar versión y entorno.",
    )
    version_parser.add_argument(
        "--verbose",
        action="store_true",
        help="Incluir intérprete, sistema y arquitectura.",
    )

    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Comprobar el entorno sin modificar nada.",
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

    return parser


def _print_version(verbose: bool, stream) -> None:
    """Write version information to ``stream``."""
    stream.write(f"multiagentg {__version__}\n")
    if verbose:
        stream.write(f"python      {platform.python_version()}\n")
        stream.write(f"plataforma  {platform.system()} {platform.release()}\n")
        stream.write(f"arquitectura {platform.machine()}\n")


def _print_doctor(args: argparse.Namespace, stream) -> int:
    """Run the self-checks and write a report to ``stream``."""
    checks = doctor.run_all(port=args.port, host=args.host)
    for check in checks:
        stream.write(check.render() + "\n")
    failures = sum(1 for c in checks if c.status is doctor.Status.FAIL)
    stream.write(
        f"\n{len(checks)} comprobaciones, {failures} con error.\n"
    )
    return doctor.exit_code(checks)


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the ``mag`` console script."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "version":
        _print_version(args.verbose, sys.stdout)
        return 0

    if args.command == "doctor":
        return _print_doctor(args, sys.stdout)

    parser.print_help(sys.stdout)
    return 0
