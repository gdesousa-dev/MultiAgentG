#!/usr/bin/env python3
"""
autonomous_agent.py — Agente local autónomo para MultiAgentG.

Lo pones en marcha UNA vez con setup_autonomous.ps1 y queda autónomo:
- Hace git pull cada N minutos
- Lee MEMORIA.md por si hay instrucciones del cerebro remoto
- Ejecuta mag doctor, mag bench, pytest
- Escribe local_validation.log y actualiza bench_results.json
- Si hay cambios, commit + push (con [skip ci] para no loop)
- Opcional: arranca mag server en 127.0.0.1:8082 para UI

Diseñado para Windows primario, Linux secundario.
Cerebro remoto (yo) hace 95% del trabajo, este agente solo valida final.
"""

import argparse
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path


def run(cmd, cwd=None, check=False):
    print(f"$ {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout[-2000:])  # tail
    if result.stderr:
        print(result.stderr[-2000:], file=sys.stderr)
    if check and result.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd)}")
    return result


def git_pull(repo_dir: Path):
    print("\n=== git pull ===")
    run(["git", "fetch", "--all"], cwd=repo_dir)
    # Intenta rebase sobre origin/main o arena branch
    branch = run(["git", "branch", "--show-current"], cwd=repo_dir).stdout.strip()
    print(f"Rama actual: {branch}")
    # Si estamos en arena branch, pull de arena, si no de main
    try:
        run(["git", "pull", "--rebase", "origin", branch], cwd=repo_dir, check=True)
    except Exception:
        print("  pull rebase falló, intentando merge...")
        run(["git", "pull", "origin", branch], cwd=repo_dir)


def run_validation(repo_dir: Path, log_path: Path):
    print("\n=== Validación local ===")
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"\n\n## Validación autónoma {datetime.now(UTC).isoformat()}\n")
        log.write(f"Repo: {repo_dir}\n")

        # mag version
        result = run(["uv", "run", "mag", "version", "--verbose"], cwd=repo_dir)
        log.write(f"\n### mag version\n{result.stdout}\n{result.stderr}\n")

        # mag doctor
        result = run(["uv", "run", "mag", "doctor"], cwd=repo_dir)
        log.write(
            f"\n### mag doctor (exit {result.returncode})\n{result.stdout}\n{result.stderr}\n"
        )

        # pytest slices
        result = run(
            [
                "uv",
                "run",
                "pytest",
                "tests/multiagentg/",
                "-v",
                "--noconftest",
                "-o",
                "addopts=",
                "-p",
                "no:xdist",
            ],
            cwd=repo_dir,
        )
        log.write(
            f"\n### pytest multiagentg (exit {result.returncode})\n{result.stdout[-5000:]}\n{result.stderr[-2000:]}\n"
        )

        # bench
        result = run(
            [
                "uv",
                "run",
                "mag",
                "bench",
                "--models",
                "mock-model",
                "--output",
                "bench_results.json",
            ],
            cwd=repo_dir,
        )
        log.write(f"\n### mag bench\n{result.stdout}\n{result.stderr}\n")
        if (repo_dir / "bench_results.json").exists():
            log.write(
                f"bench_results.json: {(repo_dir / 'bench_results.json').read_text()[:1000]}\n"
            )

        # Check MEMORIA for instructions
        memoria = repo_dir / "MEMORIA.md"
        if memoria.exists():
            content = memoria.read_text()[:2000]
            log.write(f"\n### MEMORIA.md tail\n{content[-1000:]}\n")

    print(f"Log guardado en {log_path}")


def maybe_push(repo_dir: Path):
    print("\n=== git push si hay cambios ===")
    run(["git", "add", "local_validation.log", "bench_results.json"], cwd=repo_dir)
    status = run(["git", "status", "--porcelain"], cwd=repo_dir).stdout.strip()
    if not status:
        print("  Sin cambios para pushear")
        return

    run(["git", "config", "user.name", "gdesousa-dev"], cwd=repo_dir)
    run(
        [
            "git",
            "config",
            "user.email",
            "84420789+gdesousa-dev@users.noreply.github.com",
        ],
        cwd=repo_dir,
    )
    run(
        [
            "git",
            "commit",
            "-m",
            f"autonomous: validación {datetime.now(UTC).isoformat()} [skip ci]",
        ],
        cwd=repo_dir,
    )
    result = run(["git", "push"], cwd=repo_dir)
    if result.returncode == 0:
        print("  Push OK")
    else:
        print("  Push falló (puede ser falta de permisos o sin cambios remotos)")


def main():
    parser = argparse.ArgumentParser(description="Agente autónomo local MultiAgentG")
    parser.add_argument(
        "--repo", type=Path, default=Path.cwd(), help="Path al repo MultiAgentG"
    )
    parser.add_argument(
        "--loop", action="store_true", help="Ejecutar en loop infinito cada 30 min"
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=1800,
        help="Segundos entre ciclos en modo loop (default 1800=30min)",
    )
    parser.add_argument(
        "--once", action="store_true", help="Una sola ejecución (default)"
    )

    args = parser.parse_args()
    repo_dir = args.repo.resolve()
    if not (repo_dir / ".git").exists():
        # Si nos pasan el padre, buscar MultiAgentG dentro
        if (repo_dir / "MultiAgentG" / ".git").exists():
            repo_dir = repo_dir / "MultiAgentG"
        else:
            print(f"Error: {repo_dir} no es un repo git", file=sys.stderr)
            sys.exit(1)

    log_path = repo_dir / "local_validation.log"

    if args.loop:
        print(f"Modo loop cada {args.interval}s — Ctrl+C para parar")
        while True:
            try:
                git_pull(repo_dir)
                run_validation(repo_dir, log_path)
                maybe_push(repo_dir)
            except Exception as e:
                print(f"Error en ciclo: {e}", file=sys.stderr)
                with open(log_path, "a", encoding="utf-8") as log:
                    log.write(f"\nError: {e}\n")
            print(f"\nDurmiendo {args.interval}s...\n")
            time.sleep(args.interval)
    else:
        git_pull(repo_dir)
        run_validation(repo_dir, log_path)
        maybe_push(repo_dir)
        print("\n=== Fin validación única ===")
        print(f"Log: {log_path}")
        print(f"Bench: {repo_dir / 'bench_results.json'}")


if __name__ == "__main__":
    main()
