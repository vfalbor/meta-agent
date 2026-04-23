# meta-agent

Orquestador de agentes expertos sobre Claude Code. Dado cualquier tarea, analiza el dominio, diseña un agente senior especializado y lo lanza con la configuración óptima.

## Instalación

```bash
pip install anthropic  # solo si tienes ANTHROPIC_API_KEY
# Si usas Claude Code con OAuth, no necesitas nada más
```

## Uso básico

```bash
# Lanzar agente para una tarea (analiza + crea workspace + lanza claude)
python3 meta_agent.py "Desarrolla una API REST en Java con Spring Boot para gestión de inventario"

# Solo generar la configuración sin lanzar el agente
python3 meta_agent.py --config-only "Crea un scraper de noticias con Python y BeautifulSoup"

# Modo interactivo (abre la consola de Claude Code directamente)
python3 meta_agent.py -i "Optimiza el rendimiento de una base de datos PostgreSQL"

# Ver y listar agentes creados
python3 meta_agent.py list

# Reutilizar un agente existente con otra tarea
python3 meta_agent.py reuse spring_boot_inventory_api --prompt "Añade autenticación JWT"

# Ver la configuración generada
python3 meta_agent.py --show-config "Construye un pipeline de datos con Apache Kafka"

# Exportar la configuración a JSON
python3 meta_agent.py --export config.json "Diseña un sistema de recomendaciones con ML"
```

## Qué genera para cada agente

Para cada tarea, el sistema genera automáticamente en `agents/<dominio>/`:

```
agents/spring_boot_inventory_api/
├── CLAUDE.md                    # Contexto experto rico (rol, principios, estándares)
├── TASK.md                      # La tarea asignada
└── .claude/
    ├── settings.json            # Permisos específicos del dominio + hooks
    └── commands/                # Skills (slash commands) especializados
        ├── scaffold-entity.md   # /scaffold-entity
        ├── add-endpoint.md      # /add-endpoint
        ├── run-tests.md         # /run-tests
        ├── add-migration.md     # /add-migration
        ├── secure-endpoint.md   # /secure-endpoint
        └── api-docs.md          # /api-docs
```

### CLAUDE.md
Define quién es el agente: rol, años de experiencia, filosofía de trabajo, estándares de código, herramientas preferidas, antipatrones a evitar y criterios de calidad.

### Skills (slash commands)
Operaciones especializadas del dominio que el agente puede ejecutar con `/nombre`. Por ejemplo en Java: `/scaffold-entity Producto`, `/add-migration add_price_column`.

### Hooks
Comandos shell que se ejecutan automáticamente:
- **PreToolUse**: Valida comandos antes de ejecutarlos (p.ej. bloquea `rm -rf`)
- **PostToolUse**: Verifica archivos después de escribirlos (p.ej. checkea que `.java` compile)
- **Stop**: Muestra un checklist de calidad al finalizar

### Permisos
Configurados específicamente para el dominio: un agente Java tiene permisos para `./mvnw *`, `java *`, `docker *` pero no para `sudo *`.

## Cómo funciona

```
Usuario → meta_agent.py → Claude Opus (análisis) → Config JSON
                                                          ↓
                                              Workspace con CLAUDE.md
                                              + skills + settings.json
                                                          ↓
                                              claude CLI en ese workspace
                                              (actúa como experto senior)
```

## Subcomandos

| Comando | Descripción |
|---------|-------------|
| `run` (default) | Analiza tarea y lanza agente |
| `list` | Lista agentes existentes |
| `reuse <dominio>` | Reutiliza agente existente |

## Flags

| Flag | Descripción |
|------|-------------|
| `-i, --interactive` | Abre consola sin prompt inicial |
| `-p, --print-mode` | Ejecuta y sale (no interactivo) |
| `--config-only` | Solo genera workspace, no lanza |
| `--show-config` | Imprime la configuración generada |
| `--fresh` | Crea workspace nuevo aunque exista |
| `--export FILE` | Exporta config a JSON |
| `-v, --verbose` | Muestra respuesta raw del modelo |
