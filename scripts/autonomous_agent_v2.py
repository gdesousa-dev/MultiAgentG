#!/usr/bin/env python3
"""
autonomous_agent_v2.py — Agente local autónomo para MultiAgentG v2 (Arquitectura por Capas)

Ejecuta instrucciones desde Arena siguiendo arquitectura por capas:
- Presentation Layer: UI y comunicación
- Application Layer: Lógica de negocio y orquestación
- Domain Layer: Modelos y contratos
- Infrastructure Layer: API, storage, procesos

Lee INSTRUCCIONES.md del repo, ejecuta tareas automáticamente, registra en CHAT.md.
Funciona en loop cada 2 minutos.
"""

import argparse
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

# El bloque que había aquí intentaba importar `SessionManager`, `Session` y
# `SqliteStore` «por capas» con un `except ImportError` de migración. Ninguno de
# los tres nombres existía (`src/multiagentg/application/session.py` no existe,
# `domain/models.py` no define `Session`), ninguno se usaba más abajo, y el
# `except` los dejaba en `None` con un aviso en stderr. `ty` en CI lo pilló: dos
# `unresolved-import` sobre importación muerta. El bucle trabaja con `subprocess`;
# si alguien quiere el árbol por capas de verdad, se importa cuando exista, no se
# simula.


def run(cmd, cwd=None, check=False):
    print(f"$ {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout[-2000:])
    if result.stderr:
        print(result.stderr[-2000:], file=sys.stderr)
    if check and result.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(cmd)}")
    return result


class InstructionParser:
    """Parser de instrucciones siguiendo arquitectura por capas"""

    def __init__(self):
        self.patterns = {
            "create_file": r"Crea\s+(.+?)\s+con\s+(.+)",
            "edit_file": r"Edita\s+(.+?)\s+(.+)",
            "run_command": r"Ejecuta\s+(.+)",
            "git_operation": r"Git\s+(pull|push|commit)\s+(.+)",
            "test": r"Testea\s+(.+)",
        }

    def parse(self, instruction: str) -> dict:
        """Parsea instrucción en estructura por capas"""
        result = {
            "type": "unknown",
            "action": None,
            "target": None,
            "content": None,
            "layer": "unknown",
        }

        # Detectar tipo de instrucción
        if "crea" in instruction.lower() and ".html" in instruction:
            result["type"] = "create_file"
            result["layer"] = "infrastructure"
            # Extraer ruta y contenido
            parts = instruction.split("con")
            if len(parts) >= 2:
                result["target"] = parts[0].strip().replace("Crea", "").strip()
                result["content"] = parts[1].strip()

        elif "edita" in instruction.lower():
            result["type"] = "edit_file"
            result["layer"] = "application"

        elif "ejecuta" in instruction.lower():
            result["type"] = "run_command"
            result["layer"] = "infrastructure"

        elif "git" in instruction.lower():
            result["type"] = "git_operation"
            result["layer"] = "infrastructure"

        elif "testea" in instruction.lower():
            result["type"] = "test"
            result["layer"] = "application"

        return result


class TaskExecutor:
    """Ejecutor de tareas siguiendo arquitectura por capas"""

    def __init__(self, test_dir: Path):
        self.test_dir = test_dir
        self.parser = InstructionParser()

    def execute(self, instruction: str) -> dict:
        """Ejecuta instrucción según capa correspondiente"""
        parsed = self.parser.parse(instruction)
        print(f"  [parser] Tipo: {parsed['type']}, Capa: {parsed['layer']}")

        result = {"success": False, "message": "", "layer": parsed["layer"]}

        try:
            if parsed["type"] == "create_file":
                result = self._create_file(parsed)
            elif parsed["type"] == "edit_file":
                result = self._edit_file(parsed)
            elif parsed["type"] == "run_command":
                result = self._run_command(parsed)
            elif parsed["type"] == "git_operation":
                result = self._git_operation(parsed)
            elif parsed["type"] == "test":
                result = self._run_test(parsed)
            else:
                result["message"] = f"Instrucción no reconocida: {instruction}"
        except Exception as e:
            result["message"] = f"Error ejecutando: {e}"

        return result

    def _create_file(self, parsed: dict) -> dict:
        """Infrastructure Layer: Crear archivo"""
        file_path = self.test_dir / parsed["target"]
        content = parsed["content"] or "<h1>Archivo creado</h1>"

        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")

        return {
            "success": True,
            "message": f"Archivo creado: {file_path}",
            "layer": "infrastructure",
        }

    def _edit_file(self, parsed: dict) -> dict:
        """Application Layer: Editar archivo"""
        # Implementación futura para edición de archivos
        return {
            "success": False,
            "message": "Edición de archivos no implementada aún",
            "layer": "application",
        }

    def _run_command(self, parsed: dict) -> dict:
        """Infrastructure Layer: Ejecutar comando"""
        # Implementación futura para ejecución de comandos
        return {
            "success": False,
            "message": "Ejecución de comandos no implementada aún",
            "layer": "infrastructure",
        }

    def _git_operation(self, parsed: dict) -> dict:
        """Infrastructure Layer: Operaciones Git"""
        # Implementación futura para operaciones git
        return {
            "success": False,
            "message": "Operaciones Git no implementadas aún",
            "layer": "infrastructure",
        }

    def _run_test(self, parsed: dict) -> dict:
        """Application Layer: Ejecutar tests"""
        # Implementación futura para ejecución de tests
        return {
            "success": False,
            "message": "Ejecución de tests no implementada aún",
            "layer": "application",
        }


def git_pull(repo_dir: Path):
    """Infrastructure Layer: Sincronización Git"""
    print("\n=== git pull ===")
    run(["git", "fetch", "--all"], cwd=repo_dir)
    branch = run(["git", "branch", "--show-current"], cwd=repo_dir).stdout.strip()
    print(f"Rama actual: {branch}")
    try:
        run(["git", "pull", "--rebase", "origin", branch], cwd=repo_dir, check=True)
    except Exception:
        print("  pull rebase falló, intentando merge...")
        run(["git", "pull", "origin", branch], cwd=repo_dir)


def read_instructions(repo_dir: Path) -> str | None:
    """Application Layer: Leer instrucciones"""
    instructions_file = repo_dir / "data" / "INSTRUCCIONES.md"
    if not instructions_file.exists():
        return None

    content = instructions_file.read_text()
    print("=== Instrucciones leídas de data/INSTRUCCIONES.md ===")
    print(content[:500])
    return content


def execute_instructions(instructions: str, test_dir: Path, chat_log: Path):
    """Ejecuta las instrucciones de Arena"""
    print("\n=== Ejecutando instrucciones ===")
    print(f"Directorio de prueba: {test_dir}")

    executor = TaskExecutor(test_dir)

    with open(chat_log, "a", encoding="utf-8") as chat:
        chat.write(f"\n\n## Ejecución {datetime.now(UTC).isoformat()}\n")
        chat.write(f"Instrucciones:\n{instructions}\n")

        # Ejecutar instrucciones
        lines = instructions.split("\n")
        for line in lines:
            line = line.strip()
            if line and not line.startswith("#"):
                result = executor.execute(line)
                chat.write(f"[{result['layer']}] {line}: {result['message']}\n")
                print(f"  [{result['layer']}] {result['message']}")

        chat.write("\nEstado: Completado\n")


def log_to_chat(message: str, chat_log: Path):
    """Presentation Layer: Registrar en chat"""
    with open(chat_log, "a", encoding="utf-8") as chat:
        chat.write(f"{datetime.now(UTC).isoformat()}: {message}\n")


def maybe_push(repo_dir: Path):
    """Infrastructure Layer: Push si hay cambios"""
    print("\n=== git push si hay cambios ===")
    run(["git", "add", "data/CHAT.md"], cwd=repo_dir)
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
            f"autonomous v2: ejecución {datetime.now(UTC).isoformat()} [skip ci]",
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
            f"https://{token}@github.com/gdesousa-dev/MultiAgentG.git",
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
            "https://github.com/gdesousa-dev/MultiAgentG.git",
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

    chat_log = repo_dir / "data" / "CHAT.md"

    print("=== MultiAgentG v2 - Arquitectura por Capas ===")
    print("Capas: Presentation → Application → Domain → Infrastructure")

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
