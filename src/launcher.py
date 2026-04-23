"""
Lanza Claude Code (CLI) en el workspace del agente configurado.
"""

import os
import subprocess
import sys
from pathlib import Path


def launch_agent(
    workspace: Path,
    initial_prompt: str,
    interactive: bool = False,
    print_mode: bool = False,
    extra_args: list[str] | None = None,
    capture_output: bool = False,
    output_file: Path | None = None,
    timeout: int | None = None,
    model: str = "claude-opus-4-7",
):
    """
    Lanza `claude` en el workspace del agente.

    Modos:
    - interactive=True: abre la consola interactiva de Claude Code (sin prompt inicial)
    - print_mode=True: ejecuta el prompt y sale (--print, sin interacción)
    - default: ejecuta el prompt inicial y sigue interactivo

    Si capture_output=True (solo en print_mode), captura stdout y lo retorna
    en un dict {returncode, stdout, stderr}. Si output_file está dado, también
    escribe stdout ahí.
    """
    cmd = _build_command(initial_prompt, interactive, print_mode, extra_args, model)

    print(f"\n{'═'*64}")
    print(f"  Workspace : {workspace}")
    print(f"  Modo      : {'interactivo' if interactive else 'print' if print_mode else 'estándar'}")
    print(f"  Modelo    : {model}")
    if not interactive:
        preview = initial_prompt[:80] + "..." if len(initial_prompt) > 80 else initial_prompt
        print(f"  Prompt    : {preview}")
    print(f"{'═'*64}\n")

    env = {**os.environ}
    # Forzar OAuth del CLI: si hay un ANTHROPIC_API_KEY residual e invalido
    # en el entorno, claude lo usa en lugar del token OAuth y falla.
    env.pop("ANTHROPIC_API_KEY", None)

    try:
        if capture_output and print_mode:
            result = subprocess.run(
                cmd,
                cwd=str(workspace),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if output_file:
                output_file.parent.mkdir(parents=True, exist_ok=True)
                output_file.write_text(result.stdout or "", encoding="utf-8")
            return {
                "returncode": result.returncode,
                "stdout": result.stdout or "",
                "stderr": result.stderr or "",
            }

        result = subprocess.run(
            cmd,
            cwd=str(workspace),
            env=env,
            timeout=timeout,
        )
        return result.returncode
    except FileNotFoundError:
        print(
            "\n[ERROR] No se encontró el comando 'claude'.\n"
            "Asegúrate de tener Claude Code instalado: npm install -g @anthropic-ai/claude-code\n",
            file=sys.stderr,
        )
        if capture_output and print_mode:
            return {"returncode": 1, "stdout": "", "stderr": "claude not found"}
        return 1
    except KeyboardInterrupt:
        print("\n\nAgente interrumpido por el usuario.")
        if capture_output and print_mode:
            return {"returncode": 130, "stdout": "", "stderr": "interrupted"}
        return 0
    except subprocess.TimeoutExpired as e:
        print(f"\n[TIMEOUT] El agente excedió {timeout}s.", file=sys.stderr)
        if capture_output and print_mode:
            return {"returncode": 124, "stdout": e.stdout or "", "stderr": f"timeout {timeout}s"}
        return 124


def _build_command(
    initial_prompt: str,
    interactive: bool,
    print_mode: bool,
    extra_args: list[str] | None,
    model: str = "claude-opus-4-7",
) -> list[str]:
    cmd = ["claude", "--model", model]

    if interactive:
        # Solo abre la consola, sin prompt inicial
        pass
    elif print_mode:
        cmd.extend(["--print", initial_prompt])
    else:
        # Modo estándar: usa --resume o simplemente pasa el prompt
        cmd.extend(["-p", initial_prompt])

    if extra_args:
        cmd.extend(extra_args)

    return cmd


def check_claude_installed() -> bool:
    """Verifica que `claude` CLI está disponible."""
    try:
        result = subprocess.run(
            ["claude", "--version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
