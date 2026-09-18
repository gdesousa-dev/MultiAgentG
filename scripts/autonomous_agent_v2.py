#!/usr/bin/env python3
"""
autonomous_agent_v2.py — Agente local autónomo para MultiAgentG v2.

Ejecuta instrucciones desde Arena sin tocar el PC:
- Lee INSTRUCCIONES.md del repo
- Ejecuta tareas automáticamente
- Registra resultados en CHAT.md
- Funciona en loop cada 2 minutos
"""

import argparse
import subprocess
import sys
import time
from datetime import datetime, timezone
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
    branch = run(["git", "branch", "--show-current"], cwd=repo_dir).stdout.strip()
    print(f"Rama actual: {branch}")
    try:
        run(["git", "pull", "--rebase", "origin", branch], cwd=repo_dir, check=True)
    except Exception:
        print("  pull rebase falló, intentando merge...")
        run(["git", "pull", "origin", branch], cwd=repo_dir)


def read_instructions(repo_dir: Path):
    """Lee INSTRUCCIONES.md del repo"""
    instructions_file = repo_dir / "INSTRUCCIONES.md"
    if not instructions_file.exists():
        return None

    content = instructions_file.read_text()
    print(f"=== Instrucciones leídas de INSTRUCCIONES.md ===")
    print(content[:500])
    return content


def execute_instructions(instructions: str, test_dir: Path, chat_log: Path):
    """Ejecuta las instrucciones de Arena"""
    print(f"\n=== Ejecutando instrucciones ===")
    print(f"Directorio de prueba: {test_dir}")

    with open(chat_log, "a", encoding="utf-8") as chat:
        chat.write(f"\n\n## Ejecución {datetime.now(timezone.utc).isoformat()}\n")
        chat.write(f"Instrucciones:\n{instructions}\n")

        # Ejemplo: crear archivo HTML de prueba
        if "Crea D:\\test-web\\prueba-autonoma.html" in instructions:
            test_dir.mkdir(parents=True, exist_ok=True)
            html_file = test_dir / "prueba-autonoma.html"
            html_file.write_text("<h1>Prueba autónoma OK</h1>")
            chat.write(f"[OK] Creado: {html_file}\n")
            print(f"[OK] Creado: {html_file}")

        # Ejecutar más instrucciones según el formato
        # Aquí se puede agregar lógica para diferentes tipos de tareas

        chat.write(f"\nEstado: Completado\n")


def log_to_chat(message: str, chat_log: Path):
    """Registra mensaje en CHAT.md"""
    with open(chat_log, "a", encoding="utf-8") as chat:
        chat.write(f"{datetime.now(timezone.utc).isoformat()}: {message}\n")


def maybe_push(repo_dir: Path):
    """Push si hay cambios"""
    print("\n=== git push si hay cambios ===")
    run(["git", "add", "CHAT.md"], cwd=repo_dir)
    status = run(["git", "status", "--porcelain"], cwd=repo_dir).stdout.strip()
    if not status:
        print("  Sin cambios para pushear")
        return

    run(["git", "config", "user.name", "gdesousarya-lang"], cwd=repo_dir)
    run(
        ["git", "config", "user.email", "gdesousarya-lang@users.noreply.github.com"],
        cwd=repo_dir,
    )
    run(
        [
            "git",
            "commit",
            "-m",
            f"autonomous v2: ejecución {datetime.now(timezone.utc).isoformat()} [skip ci]",
        ],
        cwd=repo_dir,
    )
    # Configurar URL con token temporalmente para push
    import os

    token = os.environ.get("GITHUB_TOKEN", "REDACTED")
    run(
        [
            "git",
            "remote",
            "set-url",
            "origin",
            f"https://{token}@github.com/gdesousarya-lang/MultiAgentG.git",
        ],
        cwd=repo_dir,
    )
    result = run(["git", "push"], cwd=repo_dir)
    # Restaurar URL sin token
    run(
        [
            "git",
            "remote",
            "set-url",
            "origin",
            "https://github.com/gdesousarya-lang/MultiAgentG.git",
        ],
        cwd=repo_dir,
    )
    if result.returncode == 0:
        print("  Push OK")
    else:
        print("  Push falló")


def main():
    parser = argparse.ArgumentParser(description="Agente autónomo local MultiAgentG v2")
    parser.add_argument(
        "--repo", type=Path, default=Path.cwd(), help="Path al repo MultiAgentG"
    )
    parser.add_argument(
        "--test-dir",
        type=Path,
        default=Path("D:\\test-web"),
        help="Directorio de pruebas",
    )
    parser.add_argument("--loop", action="store_true", help="Ejecutar en loop infinito")
    parser.add_argument(
        "--interval",
        type=int,
        default=120,
        help="Segundos entre ciclos (default 120=2min)",
    )
    parser.add_argument("--once", action="store_true", help="Una sola ejecución")

    args = parser.parse_args()
    repo_dir = args.repo.resolve()
    test_dir = args.test_dir.resolve()

    if not (repo_dir / ".git").exists():
        print(f"Error: {repo_dir} no es un repo git", file=sys.stderr)
        sys.exit(1)

    chat_log = repo_dir / "CHAT.md"

    if args.loop:
        print(f"Modo loop cada {args.interval}s — Ctrl+C para parar")
        while True:
            try:
                git_pull(repo_dir)
                instructions = read_instructions(repo_dir)
                if instructions:
                    execute_instructions(instructions, test_dir, chat_log)
                    maybe_push(repo_dir)
                else:
                    log_to_chat("Sin instrucciones nuevas", chat_log)
            except Exception as e:
                print(f"Error en ciclo: {e}", file=sys.stderr)
                log_to_chat(f"Error: {e}", chat_log)
            print(f"\nDurmiendo {args.interval}s...\n")
            time.sleep(args.interval)
    else:
        git_pull(repo_dir)
        instructions = read_instructions(repo_dir)
        if instructions:
            execute_instructions(instructions, test_dir, chat_log)
            maybe_push(repo_dir)
        else:
            log_to_chat("Sin instrucciones nuevas", chat_log)
        print("\n=== Fin ejecución única ===")
        print(f"Chat log: {chat_log}")


if __name__ == "__main__":
    main()
