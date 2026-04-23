"""
Analiza una tarea y genera la configuración completa del agente experto.

Usa el CLI `claude` como backend para aprovechar la autenticación existente
(OAuth o API key). Si ANTHROPIC_API_KEY está disponible, usa el SDK directamente.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SYSTEM_PROMPT_PATH = Path(__file__).parent.parent / "prompts" / "system_analysis.md"


def load_system_prompt() -> str:
    return SYSTEM_PROMPT_PATH.read_text()


def analyze_task(task: str, verbose: bool = False) -> dict:
    """
    Genera la configuración completa del agente experto para la tarea dada.
    Intenta usar el SDK de Anthropic si hay API key; sino, usa el CLI de claude.
    """
    print("  Analizando dominio y diseñando agente experto...", flush=True)

    if os.environ.get("ANTHROPIC_API_KEY"):
        return _analyze_via_sdk(task, verbose)
    else:
        return _analyze_via_cli(task, verbose)


def _analyze_via_sdk(task: str, verbose: bool) -> dict:
    """Usa el SDK de Anthropic directamente (requiere ANTHROPIC_API_KEY)."""
    import anthropic

    client = anthropic.Anthropic()
    system_prompt = load_system_prompt()

    chunks = []
    with client.messages.stream(
        model="claude-opus-4-7",
        max_tokens=8096,
        system=system_prompt,
        messages=[{"role": "user", "content": f"TAREA A REALIZAR:\n\n{task}"}],
    ) as stream:
        for text in stream.text_stream:
            chunks.append(text)
            if verbose:
                print(text, end="", flush=True)

    if verbose:
        print()

    return _parse_config("".join(chunks))


def _analyze_via_cli(task: str, verbose: bool) -> dict:
    """
    Usa `claude --print` para generar la configuración.
    Escribe el prompt en un archivo temporal y lo pasa como contexto.
    """
    system_prompt = load_system_prompt()
    full_prompt = f"{system_prompt}\n\n---\n\nTAREA A REALIZAR:\n\n{task}"

    # Escribir prompt a archivo temporal para evitar problemas con caracteres especiales
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8") as f:
        f.write(full_prompt)
        prompt_file = f.name

    try:
        # Pasar el prompt por stdin (más robusto que argumentos largos)
        result = subprocess.run(
            ["claude", "--print", "--model", "claude-opus-4-7"],
            input=full_prompt,
            capture_output=True,
            text=True,
            timeout=300,
        )

        if result.returncode != 0:
            raise ValueError(
                f"claude CLI error (exit {result.returncode}):\n"
                f"stdout: {result.stdout[:300]}\n"
                f"stderr: {result.stderr[:300]}"
            )

        response = result.stdout
        if verbose:
            print(response)

        return _parse_config(response)

    finally:
        Path(prompt_file).unlink(missing_ok=True)


def _parse_config(response: str) -> dict:
    """Extrae y valida el JSON de configuración de la respuesta."""
    # Intentar extraer JSON si viene envuelto en markdown
    json_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", response, re.DOTALL)
    if json_match:
        raw = json_match.group(1)
    else:
        brace_match = re.search(r"\{.*\}", response, re.DOTALL)
        if brace_match:
            raw = brace_match.group()
        else:
            raise ValueError(
                "No se pudo extraer la configuración JSON de la respuesta.\n"
                f"Respuesta recibida:\n{response[:500]}..."
            )

    try:
        config = json.loads(raw)
    except json.JSONDecodeError:
        # Segundo intento: strip trailing commas, normalizar literales Python -> JSON
        cleaned = re.sub(r",\s*([}\]])", r"\1", raw)
        cleaned = re.sub(r"(?<![A-Za-z0-9_])None(?![A-Za-z0-9_])", "null", cleaned)
        cleaned = re.sub(r"(?<![A-Za-z0-9_])True(?![A-Za-z0-9_])", "true", cleaned)
        cleaned = re.sub(r"(?<![A-Za-z0-9_])False(?![A-Za-z0-9_])", "false", cleaned)
        try:
            config = json.loads(cleaned)
        except json.JSONDecodeError as e:
            raise ValueError(f"JSON inválido tras limpieza: {e}\nJSON recibido:\n{raw[:500]}...")

    required = ["domain", "expert_persona", "skills", "claude_md", "initial_prompt"]
    missing = [f for f in required if f not in config]
    if missing:
        raise ValueError(f"Configuración incompleta. Campos faltantes: {missing}")

    return config
