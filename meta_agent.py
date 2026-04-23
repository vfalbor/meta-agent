#!/usr/bin/env python3
"""
meta-agent: Lanzador de agentes expertos sobre Claude Code.

Uso:
  python meta_agent.py "Desarrolla una aplicación Java con Spring Boot para gestión de inventario"
  python meta_agent.py "Analiza este dataset de ventas y produce visualizaciones" --interactive
  python meta_agent.py --list                        # ver agentes creados
  python meta_agent.py --reuse java_developer        # reutilizar agente existente
  python meta_agent.py --config-only "tarea..."      # solo genera config, no lanza
"""

import argparse
import json
import sys
from pathlib import Path

# Añadir src al path
sys.path.insert(0, str(Path(__file__).parent))

from src.analyzer import analyze_task
from src.workspace import create_workspace, list_agents, get_agent_info
from src.launcher import launch_agent, check_claude_installed
from src.orchestrator import execute_plan, PLANS_DIR


BANNER = """
╔══════════════════════════════════════════════════════════════╗
║              META-AGENT · Orquestador de Expertos            ║
║              Powered by Claude Code + Claude Opus            ║
╚══════════════════════════════════════════════════════════════╝
"""


def cmd_run(args):
    """Analiza la tarea, crea el workspace y lanza el agente."""
    task = " ".join(args.task)

    print(BANNER)
    print(f"Tarea recibida:\n  {task}\n")

    # 1. Verificar que claude está instalado (salvo config-only)
    if not args.config_only and not check_claude_installed():
        print(
            "[AVISO] El comando 'claude' no está disponible.\n"
            "Instálalo con: npm install -g @anthropic-ai/claude-code\n"
            "Se generará la configuración igualmente.\n"
        )
        args.config_only = True

    # 2. Analizar tarea y generar configuración
    print("[ 1/3 ] Analizando tarea con Claude Opus...")
    try:
        config = analyze_task(task, verbose=args.verbose)
    except Exception as e:
        print(f"[ERROR] No se pudo analizar la tarea: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"\n  Dominio    : {config['domain']}")
    print(f"  Experto    : {config['expert_persona'][:80]}...")
    print(f"  Skills     : {len(config.get('skills', []))}")
    print(f"  Hooks      : {sum(len(v) for v in config.get('hooks', {}).values())}")

    # 3. Crear workspace
    print("\n[ 2/3 ] Creando workspace del agente...")
    try:
        workspace = create_workspace(config, task, reuse=not args.fresh)
        print(f"  Workspace  : {workspace}")
    except Exception as e:
        print(f"[ERROR] No se pudo crear el workspace: {e}", file=sys.stderr)
        sys.exit(1)

    # 4. Mostrar config si se pide
    if args.show_config:
        _print_config(config)

    # 5. Exportar config JSON si se pide
    if args.export:
        export_path = Path(args.export)
        export_path.write_text(json.dumps(config, indent=2, ensure_ascii=False))
        print(f"  Config exportada: {export_path}")

    if args.config_only:
        print("\n[config-only] Workspace listo. No se ha lanzado el agente.")
        print(f"Para lanzarlo manualmente:\n  cd {workspace} && claude\n")
        return

    # 6. Lanzar agente
    print("\n[ 3/3 ] Lanzando agente experto...\n")
    exit_code = launch_agent(
        workspace=workspace,
        initial_prompt=config["initial_prompt"],
        interactive=args.interactive,
        print_mode=args.print_mode,
    )

    print(f"\nAgente finalizado (exit code: {exit_code})")


def cmd_list(args):
    """Lista los agentes existentes."""
    agents = list_agents()
    if not agents:
        print("No hay agentes creados. Usa: python meta_agent.py \"tu tarea\"")
        return

    print(f"\n{'─'*60}")
    print(f"  {'DOMINIO':<25} {'SKILLS':<8} {'TAREA'}")
    print(f"{'─'*60}")
    for ws in agents:
        info = get_agent_info(ws)
        skills = ", ".join(info.get("skills", [])[:3])
        if len(info.get("skills", [])) > 3:
            skills += f" +{len(info['skills'])-3}"
        task_preview = info.get("task", "")[:35] + ("..." if len(info.get("task", "")) > 35 else "")
        print(f"  {info['domain']:<25} {len(info.get('skills', [])):<8} {task_preview}")
    print(f"{'─'*60}\n")


def cmd_reuse(args):
    """Reutiliza un agente existente."""
    from src.workspace import AGENTS_DIR
    workspace = AGENTS_DIR / args.reuse
    if not workspace.exists():
        print(f"[ERROR] No existe el agente '{args.reuse}'")
        print("Agentes disponibles:")
        cmd_list(args)
        sys.exit(1)

    info = get_agent_info(workspace)
    print(BANNER)
    print(f"Reutilizando agente: {info['domain']}")
    print(f"Skills disponibles: {', '.join(info.get('skills', []))}\n")

    prompt = args.prompt or (info.get("task", "") or "Continúa con la tarea asignada.")
    launch_agent(
        workspace=workspace,
        initial_prompt=prompt,
        interactive=args.interactive,
        print_mode=args.print_mode,
    )


def cmd_plan(args):
    """Ejecuta un plan multi-fase desde plan.json."""
    plan_path = Path(args.plan_file)
    if not plan_path.exists():
        # Buscar en plans/
        candidate = PLANS_DIR / args.plan_file
        if candidate.exists():
            plan_path = candidate
        else:
            print(f"[ERROR] No existe el plan: {args.plan_file}", file=sys.stderr)
            sys.exit(1)

    print(BANNER)
    print(f"Plan: {plan_path}")

    if not args.dry_run and not check_claude_installed():
        print("[ERROR] 'claude' CLI no disponible. Aborta.", file=sys.stderr)
        sys.exit(1)

    result = execute_plan(
        plan_path=plan_path,
        only_phase=args.only_phase,
        dry_run=args.dry_run,
        default_timeout=args.timeout,
        model=args.model,
        resume_from=args.resume_from,
    )

    print(f"\nPlan terminado con status: {result['status']}")
    print(f"Run dir: {result['run_dir']}")


def _print_config(config: dict):
    print("\n" + "─" * 60)
    print("CONFIGURACIÓN GENERADA:")
    print("─" * 60)
    print(f"\n[CLAUDE.md]\n{config['claude_md'][:600]}...\n")
    for skill in config.get("skills", []):
        print(f"[SKILL: {skill['name']}] {skill['description']}")
    for event, entries in config.get("hooks", {}).items():
        for entry in entries:
            for h in entry.get("hooks", []):
                print(f"[HOOK {event}] {entry.get('matcher','*')}: {h.get('command','')}")
    print("─" * 60 + "\n")


def main():
    parser = argparse.ArgumentParser(
        description="meta-agent: Lanzador de agentes expertos sobre Claude Code",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    sub = parser.add_subparsers(dest="command")

    # Subcomando: run (default)
    run_p = sub.add_parser("run", help="Analiza la tarea y lanza el agente")
    run_p.add_argument("task", nargs="+", help="Descripción de la tarea")
    run_p.add_argument("-i", "--interactive", action="store_true", help="Abrir consola interactiva")
    run_p.add_argument("-p", "--print-mode", action="store_true", help="Ejecutar y salir (no interactivo)")
    run_p.add_argument("--fresh", action="store_true", help="Crear workspace nuevo aunque ya exista")
    run_p.add_argument("--config-only", action="store_true", help="Solo generar config, no lanzar agente")
    run_p.add_argument("--show-config", action="store_true", help="Mostrar configuración generada")
    run_p.add_argument("--export", metavar="FILE", help="Exportar config a JSON")
    run_p.add_argument("-v", "--verbose", action="store_true", help="Mostrar respuesta raw del modelo")

    # Subcomando: list
    sub.add_parser("list", help="Listar agentes existentes")

    # Subcomando: reuse
    reuse_p = sub.add_parser("reuse", help="Reutilizar un agente existente")
    reuse_p.add_argument("reuse", help="Nombre del dominio del agente a reutilizar")
    reuse_p.add_argument("--prompt", help="Prompt inicial personalizado")
    reuse_p.add_argument("-i", "--interactive", action="store_true")
    reuse_p.add_argument("-p", "--print-mode", action="store_true")

    # Subcomando: plan (orquestador multi-fase)
    plan_p = sub.add_parser("plan", help="Ejecuta un plan multi-fase desde plan.json")
    plan_p.add_argument("plan_file", help="Ruta al plan.json (o nombre dentro de plans/)")
    plan_p.add_argument("--only-phase", help="Ejecuta sólo la fase indicada", default=None)
    plan_p.add_argument("--dry-run", action="store_true", help="No lanza claude, sólo muestra qué haría")
    plan_p.add_argument("--timeout", type=int, default=1800, help="Timeout por fase (s), default 1800")
    plan_p.add_argument("--model", default="claude-opus-4-7", help="Modelo a usar (default claude-opus-4-7)")
    plan_p.add_argument("--resume-from", default=None, help="Run ID previo a reanudar (p.ej. 20260417_220201)")

    # Si ninguno de los argv positionales es un subcomando conocido, insertar "run"
    known_commands = {"run", "list", "reuse", "plan"}
    positionals = [a for a in sys.argv[1:] if not a.startswith("-")]
    if not positionals or positionals[0] not in known_commands:
        sys.argv.insert(1, "run")

    args = parser.parse_args()

    if args.command == "run":
        cmd_run(args)
    elif args.command == "list":
        cmd_list(args)
    elif args.command == "reuse":
        cmd_reuse(args)
    elif args.command == "plan":
        cmd_plan(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
