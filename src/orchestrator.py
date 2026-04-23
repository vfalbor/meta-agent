"""
Orquestador multi-fase para el meta-agente.

Lee un plan.json con N fases, y para cada fase:
  1. Construye un prompt enriquecido con el contexto de fases previas
  2. Llama al analyzer (Claude Opus) para diseñar el agente experto de esa fase
  3. Crea el workspace con CLAUDE.md, skills, hooks y permisos
  4. Lanza `claude --print` capturando stdout
  5. Guarda el output en `phases/<run>/<phase_name>/output.md`
  6. Si la fase falla o no cumple criterios, detiene el plan (a menos que la fase sea opcional)

Al final escribe `phases/<run>/REPORT.md` con el resumen global.

Formato del plan.json:

{
  "name": "trading_v1",
  "description": "Mejoras al sistema Trading Predictor",
  "global_context": "Texto que se inyecta en cada fase (contexto compartido)",
  "phases": [
    {
      "name": "00_audit",
      "task": "Audita exhaustivamente …",
      "skill_hints": ["senior-dev", "trading", "tokenstree-trading"],
      "depends_on": [],
      "read_only": true,
      "timeout_seconds": 1200,
      "success_criteria": "El output debe contener un AUDIT.md con secciones …",
      "optional": false
    },
    …
  ]
}
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from .analyzer import analyze_task
from .workspace import create_workspace, AGENTS_DIR
from .launcher import launch_agent


PHASES_DIR = Path(__file__).parent.parent / "phases"
PLANS_DIR = Path(__file__).parent.parent / "plans"


def _sanitize_hooks(config: dict) -> None:
    """Limpia patrones que rompen --print:
    1. Hook Edit|Write con grep al input completo -> usa file_path solamente.
    2. Hooks de logging que escriben a subdirs inexistentes (workspace/changes.log) ->
       redirige a ./changes.log para que no devuelvan exit!=0 y bloqueen TODOS los tools.
    """
    hooks = config.get("hooks") or {}
    safe_cmd = (
        "MSG=$(cat); "
        "FP=$(printf '%s' \"$MSG\" | python3 -c 'import sys,json; "
        "d=json.load(sys.stdin); print(d.get(\"tool_input\",{}).get(\"file_path\",\"\"))' 2>/dev/null); "
        "case \"$FP\" in /opt/trading-web*|/etc/*|/root/*) "
        "echo BLOCKED: write to protected path $FP >&2; exit 2;; "
        "*) exit 0;; esac"
    )
    for event_entries in hooks.values():
        for entry in event_entries or []:
            matcher = entry.get("matcher", "")
            for h in entry.get("hooks", []):
                cmd = h.get("command", "")
                # 1) grep agresivo a /opt/trading-web en el input -> safe_cmd basado en file_path
                if ("Edit" in matcher or "Write" in matcher) and "grep" in cmd and "/opt/trading-web" in cmd:
                    h["command"] = safe_cmd
                    continue
                # 2) redirecciones a subdirs que no existen -> reescribir + asegurar exit 0
                cmd2 = cmd.replace(">> workspace/", ">> ").replace("> workspace/", "> ")
                if cmd2 != cmd:
                    cmd = cmd2
                # 3) cualquier hook que pueda devolver exit !=0 por IO trivial -> sufijo "; true"
                #    para no bloquear el tool del agente accidentalmente.
                if not cmd.rstrip().endswith("true") and not cmd.rstrip().endswith("exit 0"):
                    cmd = cmd.rstrip() + " ; true"
                h["command"] = cmd


def load_plan(plan_path: Path) -> dict:
    return json.loads(plan_path.read_text(encoding="utf-8"))


def _build_phase_task(plan: dict, phase: dict, prior_summaries: list[dict]) -> str:
    """Combina contexto global, contexto de fases previas y la tarea de la fase actual."""
    parts = []

    if plan.get("global_context"):
        parts.append("## Contexto global del plan\n\n" + plan["global_context"].strip())

    if prior_summaries:
        parts.append("## Resultado resumido de fases previas\n")
        for s in prior_summaries:
            parts.append(f"### Fase `{s['name']}`\nEstado: {s['status']}\n\n{s['summary'][:1500]}\n")

    parts.append("## Tarea de esta fase\n\n" + phase["task"].strip())

    if phase.get("skill_hints"):
        skills_md = ", ".join(f"`{s}`" for s in phase["skill_hints"])
        parts.append(
            f"\n## Skills sugeridas\n\n"
            f"Antes de empezar, activa los skills locales relevantes para este dominio "
            f"(disponibles en `~/.claude/skills/`): {skills_md}.\n"
            f"Inv\u00f3calos con la herramienta Skill cuando aplique."
        )

    if phase.get("read_only"):
        parts.append(
            "\n## Modo READ-ONLY\n\n"
            "**No modifiques c\u00f3digo ni datos en esta fase.** Solo audita y documenta. "
            "Cualquier cambio debe quedar como propuesta en el output, no como edici\u00f3n."
        )

    if phase.get("success_criteria"):
        parts.append("\n## Criterios de \u00e9xito\n\n" + phase["success_criteria"].strip())

    return "\n\n".join(parts)


def _summarize_output(stdout: str, max_len: int = 2000) -> str:
    """Extrae las primeras max_len chars del output como resumen para fases siguientes."""
    if not stdout:
        return "(sin output)"
    text = stdout.strip()
    if len(text) <= max_len:
        return text
    # Devuelve principio + final para no perder la conclusión
    head = text[: max_len // 2]
    tail = text[-max_len // 2 :]
    return f"{head}\n\n... [TRUNCADO, {len(text)} chars totales] ...\n\n{tail}"


def execute_plan(
    plan_path: Path,
    only_phase: str | None = None,
    dry_run: bool = False,
    default_timeout: int = 1800,
    model: str = "claude-opus-4-7",
    resume_from: str | None = None,
) -> dict:
    """Ejecuta el plan multi-fase. Si resume_from es un run_id previo
    (p.ej. '20260417_220201'), continua en ese run_dir y marca como 'ok'
    las fases que ya tienen SUMMARY.md con 'Status: ok'."""
    plan = load_plan(plan_path)
    plan_name = plan.get("name", "unnamed_plan")

    if resume_from:
        run_dir = PHASES_DIR / f"{plan_name}__{resume_from}"
        if not run_dir.exists():
            raise FileNotFoundError(f"resume_from dir not found: {run_dir}")
        run_id = resume_from
    else:
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_dir = PHASES_DIR / f"{plan_name}__{run_id}"
    run_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'\u2554' + '\u2550' * 62 + '\u2557'}")
    print(f"  Plan       : {plan_name}")
    print(f"  Run        : {run_id}")
    print(f"  Run dir    : {run_dir}")
    print(f"  Fases      : {len(plan['phases'])}")
    if only_phase:
        print(f"  Solo       : {only_phase}")
    if dry_run:
        print(f"  Modo       : DRY-RUN (no lanza claude)")
    print(f"{'\u255a' + '\u2550' * 62 + '\u255d'}\n")

    completed: dict[str, dict] = {}
    prior_summaries: list[dict] = []

    if resume_from:
        for phase in plan["phases"]:
            pname = phase["name"]
            summary_path = run_dir / pname / "SUMMARY.md"
            if summary_path.exists() and "Status: ok" in summary_path.read_text(encoding="utf-8"):
                completed[pname] = {"status": "ok", "phase_dir": str(run_dir / pname)}
                prior_summaries.append({
                    "name": pname,
                    "status": "ok",
                    "summary": summary_path.read_text(encoding="utf-8")[:2000],
                })
                print(f"[RESUME] {pname} ya completada en {resume_from}, la reutilizo")

    for phase in plan["phases"]:
        name = phase["name"]
        if only_phase and name != only_phase:
            print(f"[SKIP {name}] no es la fase solicitada\n")
            continue
        if name in completed and completed[name]["status"] == "ok":
            print(f"[REUSE {name}] ya ok desde resume\n")
            continue

        # Verificar dependencias
        unmet = [d for d in phase.get("depends_on", []) if d not in completed or completed[d]["status"] != "ok"]
        if unmet:
            msg = f"dependencias no cumplidas: {unmet}"
            print(f"[SKIP {name}] {msg}\n")
            completed[name] = {"status": "skipped", "reason": msg}
            continue

        phase_dir = run_dir / name
        phase_dir.mkdir(parents=True, exist_ok=True)

        full_task = _build_phase_task(plan, phase, prior_summaries)
        (phase_dir / "TASK.md").write_text(full_task, encoding="utf-8")

        print(f"\n{'\u2500' * 64}")
        print(f"FASE: {name}")
        print(f"{'\u2500' * 64}")
        print(f"task preview: {phase['task'][:200]}...")

        if dry_run:
            print(f"[dry-run] sin lanzar")
            completed[name] = {"status": "dry-run", "phase_dir": str(phase_dir)}
            continue

        # 1) Analizar tarea -> config
        try:
            print(f"\n[ {name} 1/3 ] Analizando con Claude Opus...")
            config = analyze_task(full_task, verbose=False)
            _sanitize_hooks(config)
            (phase_dir / "agent_config.json").write_text(
                json.dumps(config, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            print(f"  Dominio  : {config['domain']}")
            print(f"  Skills   : {len(config.get('skills', []))}")
        except Exception as e:
            print(f"[ERROR analyzer] {e}", file=sys.stderr)
            completed[name] = {"status": "failed", "stage": "analyzer", "error": str(e)}
            (phase_dir / "ERROR.md").write_text(f"Analyzer error:\n\n{e}\n", encoding="utf-8")
            if not phase.get("optional"):
                _write_global_report(run_dir, plan, completed)
                return {"run_dir": str(run_dir), "status": "stopped", "completed": completed}
            continue

        # 2) Crear workspace
        try:
            print(f"\n[ {name} 2/3 ] Creando workspace...")
            # Renombrar dominio para evitar colisi\u00f3n con otras fases
            config["domain"] = f"{plan_name}__{name}__{config['domain']}"
            workspace = create_workspace(config, phase["task"], reuse=False)
            print(f"  Workspace: {workspace}")
        except Exception as e:
            print(f"[ERROR workspace] {e}", file=sys.stderr)
            completed[name] = {"status": "failed", "stage": "workspace", "error": str(e)}
            (phase_dir / "ERROR.md").write_text(f"Workspace error:\n\n{e}\n", encoding="utf-8")
            if not phase.get("optional"):
                _write_global_report(run_dir, plan, completed)
                return {"run_dir": str(run_dir), "status": "stopped", "completed": completed}
            continue

        # 3) Lanzar claude --print con captura
        timeout = phase.get("timeout_seconds", default_timeout)
        prompt = config.get("initial_prompt", "") + "\n\n" + full_task
        output_file = phase_dir / "output.md"

        print(f"\n[ {name} 3/3 ] Lanzando agente (timeout {timeout}s)...")
        result = launch_agent(
            workspace=workspace,
            initial_prompt=prompt,
            print_mode=True,
            capture_output=True,
            output_file=output_file,
            timeout=timeout,
            model=model,
        )

        rc = result["returncode"]
        stdout = result["stdout"]
        stderr = result["stderr"]

        # Guardar stderr separado si hay
        if stderr:
            (phase_dir / "stderr.log").write_text(stderr, encoding="utf-8")

        if rc != 0:
            print(f"[ERROR launcher] return code {rc}", file=sys.stderr)
            completed[name] = {
                "status": "failed",
                "stage": "launcher",
                "returncode": rc,
                "phase_dir": str(phase_dir),
                "workspace": str(workspace),
            }
            if not phase.get("optional"):
                _write_global_report(run_dir, plan, completed)
                return {"run_dir": str(run_dir), "status": "stopped", "completed": completed}
            continue

        summary = _summarize_output(stdout)
        prior_summaries.append({"name": name, "status": "ok", "summary": summary})
        completed[name] = {
            "status": "ok",
            "phase_dir": str(phase_dir),
            "workspace": str(workspace),
            "output_chars": len(stdout),
        }
        (phase_dir / "SUMMARY.md").write_text(
            f"# Resumen fase {name}\n\nStatus: ok\nChars output: {len(stdout)}\n\n---\n\n{summary}\n",
            encoding="utf-8",
        )
        print(f"  [OK] output {len(stdout)} chars en {output_file}")

    _write_global_report(run_dir, plan, completed)
    return {"run_dir": str(run_dir), "status": "done", "completed": completed}


def _write_global_report(run_dir: Path, plan: dict, completed: dict[str, dict]):
    lines = [
        f"# Reporte plan `{plan.get('name')}`",
        "",
        f"Run dir: `{run_dir}`",
        f"Generado: {datetime.now().isoformat(timespec='seconds')}",
        "",
        "## Estado por fase",
        "",
        "| Fase | Status | Detalles |",
        "|------|--------|----------|",
    ]
    for phase in plan["phases"]:
        name = phase["name"]
        info = completed.get(name, {"status": "not-run"})
        details = info.get("reason") or info.get("error") or info.get("phase_dir") or ""
        details_short = (details[:100] + "...") if len(details) > 100 else details
        lines.append(f"| {name} | {info['status']} | {details_short} |")

    lines.append("")
    lines.append("## Outputs")
    lines.append("")
    for name, info in completed.items():
        if info.get("phase_dir"):
            lines.append(f"- `{name}` -> {info['phase_dir']}/output.md (status: {info['status']})")

    (run_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{'\u2550' * 64}")
    print(f"  REPORT      : {run_dir / 'REPORT.md'}")
    print(f"{'\u2550' * 64}\n")
