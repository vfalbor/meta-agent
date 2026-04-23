"""
Crea y gestiona el workspace del agente: CLAUDE.md, skills, settings.json y hooks.
"""

import json
import shutil
from datetime import datetime
from pathlib import Path


AGENTS_DIR = Path(__file__).parent.parent / "agents"


def create_workspace(config: dict, task: str, reuse: bool = True) -> Path:
    """
    Crea un workspace completo para el agente en agents/<domain>/.
    Si ya existe y reuse=True, lo sobreescribe con la nueva configuración.
    """
    domain = config["domain"]
    workspace = AGENTS_DIR / domain
    claude_dir = workspace / ".claude"
    commands_dir = claude_dir / "commands"

    # Limpiar si existe
    if workspace.exists() and not reuse:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = AGENTS_DIR / f"{domain}_{timestamp}"
        shutil.move(str(workspace), str(backup))
        print(f"  Backup del agente anterior en: {backup.name}")

    commands_dir.mkdir(parents=True, exist_ok=True)

    # ── CLAUDE.md ──────────────────────────────────────────────────────────────
    _write_claude_md(workspace, config, task)

    # ── Skills (slash commands) ────────────────────────────────────────────────
    _write_skills(commands_dir, config.get("skills", []))

    # ── settings.json (permisos + hooks) ──────────────────────────────────────
    _write_settings(claude_dir, config)

    # ── TASK.md (tarea asignada) ───────────────────────────────────────────────
    task_file = workspace / "TASK.md"
    task_file.write_text(
        f"# Tarea Asignada\n\n{task}\n\n---\n*Generado por meta-agent el {datetime.now().strftime('%Y-%m-%d %H:%M')}*\n"
    )

    return workspace


def _write_claude_md(workspace: Path, config: dict, task: str):
    claude_md = workspace / "CLAUDE.md"
    header = f"# Agente Experto: {config['domain'].replace('_', ' ').title()}\n\n"
    header += f"**Tarea actual:** {task}\n\n"
    header += f"---\n\n"
    claude_md.write_text(header + config["claude_md"])


def _write_skills(commands_dir: Path, skills: list):
    # Limpiar skills anteriores
    for old in commands_dir.glob("*.md"):
        old.unlink()

    for skill in skills:
        name = skill.get("name", "unnamed").replace(" ", "_").lower()
        content = skill.get("content", "")
        description = skill.get("description", "")

        # Añadir cabecera si el contenido no empieza con #
        if not content.startswith("#"):
            content = f"# {name}\n\n{description}\n\n{content}"

        skill_file = commands_dir / f"{name}.md"
        skill_file.write_text(content)

    print(f"  Skills creados: {[s.get('name') for s in skills]}")


def _write_settings(claude_dir: Path, config: dict):
    permissions = config.get("permissions", {})
    hooks = config.get("hooks", {})

    # Normalizar hooks al formato correcto de Claude Code
    normalized_hooks = _normalize_hooks(hooks)

    settings = {}

    if permissions:
        settings["permissions"] = {
            "allow": permissions.get("allow", []),
            "deny": permissions.get("deny", []),
        }

    if normalized_hooks:
        settings["hooks"] = normalized_hooks

    settings_file = claude_dir / "settings.json"
    settings_file.write_text(json.dumps(settings, indent=2, ensure_ascii=False))


def _normalize_hooks(hooks: dict) -> dict:
    """
    Asegura que los hooks tienen el formato correcto de Claude Code.
    Formato válido:
      PreToolUse: list of { matcher?: str, hooks: [{ type: "command", command: str }] }
      PostToolUse: igual
      Stop: list of { hooks: [...] }  (sin matcher)
      Notification: list of { hooks: [...] }
    """
    normalized = {}

    for event, entries in hooks.items():
        if not isinstance(entries, list) or not entries:
            continue

        valid_entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue

            hook_list = entry.get("hooks", [])
            if not hook_list:
                # Si no tiene "hooks" sub-key, intentar construirlo desde "command"
                if "command" in entry:
                    hook_list = [{"type": "command", "command": entry["command"]}]
                else:
                    continue

            # Validar que los hooks tienen type y command
            valid_hooks = []
            for h in hook_list:
                if isinstance(h, dict) and h.get("type") == "command" and h.get("command"):
                    valid_hooks.append({"type": "command", "command": h["command"]})

            if not valid_hooks:
                continue

            clean_entry = {"hooks": valid_hooks}
            # Stop y Notification no llevan matcher
            if event not in ("Stop", "Notification") and "matcher" in entry:
                clean_entry["matcher"] = entry["matcher"]

            valid_entries.append(clean_entry)

        if valid_entries:
            normalized[event] = valid_entries

    return normalized


def list_agents() -> list[Path]:
    """Retorna los workspaces de agentes existentes."""
    if not AGENTS_DIR.exists():
        return []
    return sorted([d for d in AGENTS_DIR.iterdir() if d.is_dir() and not d.name.startswith(".")])


def get_agent_info(workspace: Path) -> dict:
    """Lee la información básica de un agente existente."""
    info = {"domain": workspace.name, "path": str(workspace)}

    task_file = workspace / "TASK.md"
    if task_file.exists():
        lines = task_file.read_text().splitlines()
        for line in lines:
            if line and not line.startswith("#") and not line.startswith("*") and not line.startswith("-"):
                info["task"] = line.strip()
                break

    commands_dir = workspace / ".claude" / "commands"
    if commands_dir.exists():
        info["skills"] = [f.stem for f in commands_dir.glob("*.md")]

    return info
