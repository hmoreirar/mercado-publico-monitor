# mercado-publico-monitor

Monitor automatizado de oportunidades de contratación pública en Chile. La
versión 1 prioriza servicios tecnológicos que puede ejecutar un proveedor
pequeño o un desarrollador independiente.

Esta es la **Etapa 1**: estructura del proyecto, dominio, persistencia SQLite,
migraciones Alembic, configuración y pruebas. Todavía no consulta las APIs de
Mercado Público ni envía mensajes por Telegram.

## Requisitos

- Debian 13 o compatible.
- Python 3.13 o superior.
- `uv` para administrar el entorno virtual y las dependencias.
- SQLite (incluido en Python mediante `sqlite3`).

No se requieren credenciales para esta etapa. El ticket de Mercado Público y
el token de Telegram se configurarán en etapas posteriores.

## Instalación

Instalar `uv` en el directorio del usuario, sin instalar dependencias
globalmente:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Asegurar que `~/.local/bin` esté en `PATH` y luego, desde la raíz del proyecto:

```bash
uv sync
cp .env.example .env
chmod 600 .env
```

`uv sync` crea `.venv/` e instala las dependencias declaradas en
`pyproject.toml`.

## Configuración

La configuración se lee desde variables de entorno y, opcionalmente, desde
`.env`. El archivo `.env` está ignorado por Git y nunca debe contener secretos
versionados.

Variables principales:

| Variable | Valor por defecto | Uso |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/mpmonitor.db` | Ruta de la base SQLite |
| `TIMEZONE` | `America/Santiago` | Zona horaria de presentación |
| `LOG_LEVEL` | `INFO` | Nivel de logging |
| `MERCADO_PUBLICO_TICKET` | vacío | Ticket de API, Etapa 2 |
| `TELEGRAM_BOT_TOKEN` | vacío | Token de Telegram, Etapa 5 |
| `TELEGRAM_CHAT_ID` | vacío | Chat de Telegram, Etapa 5 |
| `HTTP_TIMEOUT_SECONDS` | `20` | Timeout HTTP |
| `HTTP_MIN_INTERVAL_SECONDS` | `1.2` | Espaciado entre solicitudes |
| `DAILY_REQUEST_BUDGET` | `8000` | Tope local de cuota diaria |
| `MAULE_REGION_CODE` | `7` | Prioridad regional |
| `VIABILITY_HIGH_MAX_BUDGET_CLP` | `30000000` | Umbral de viabilidad alta |
| `VIABILITY_LOW_MIN_BUDGET_CLP` | `100000000` | Umbral de viabilidad baja |
| `DEADLINE_ALERT_HOURS` | `48,24` | Ventanas de alerta |
| `LICITACIONES_DETAIL_STRATEGY` | `keyword` | Estrategia de detalle |

Verificar la configuración:

```bash
uv run mpmonitor config-check
```

## Base de datos

Aplicar las migraciones:

```bash
uv run alembic upgrade head
```

También se puede usar el comando equivalente:

```bash
uv run mpmonitor init-db
```

La base queda en `data/mpmonitor.db` por defecto. La migración inicial crea:

- `opportunities`
- `opportunity_categories`
- `evaluations`
- `notifications`
- `collection_runs`
- `api_usage`

La tabla `opportunities` tiene una restricción única en
`(source, external_id)`. El repositorio implementa un upsert idempotente:
repetir la misma oportunidad actualiza el registro existente y conserva
`first_seen_at`.

Revisar el estado de las migraciones:

```bash
uv run alembic current
uv run alembic history
```

## Uso

Comandos disponibles en esta etapa:

```bash
uv run mpmonitor --version
uv run mpmonitor config-check
uv run mpmonitor init-db
```

`python -m mpmonitor` también funciona dentro del entorno virtual.

## Pruebas y calidad

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy
```

Las pruebas cubren:

- Validación de modelos de dominio y regiones.
- Configuración mediante variables de entorno y secretos.
- Inserción y actualización idempotente.
- Restricción única por fuente e identificador.
- Categorías sin duplicados.
- Una sola evaluación vigente por oportunidad.
- Migración desde una base vacía.
- Migración repetida sobre una base existente.
- Downgrade y upgrade.
- Comparación del esquema Alembic con los modelos ORM.

No se realizan llamadas reales a Mercado Público en las pruebas.

## Estructura

```text
.
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/0001_initial.py
├── src/mpmonitor/
│   ├── cli.py
│   ├── config.py
│   ├── logging.py
│   ├── py.typed
│   ├── domain/
│   │   ├── enums.py
│   │   ├── models.py
│   │   └── regions.py
│   └── db/
│       ├── base.py
│       ├── models.py
│       ├── repositories.py
│       ├── session.py
│       └── types.py
├── tests/
│   ├── conftest.py
│   └── unit/
├── .env.example
├── .gitignore
├── alembic.ini
├── pyproject.toml
├── uv.lock
└── README.md
```

El directorio `data/` se crea al aplicar las migraciones. Está ignorado por Git.

## Decisiones de diseño

- **Dominio puro:** los modelos Pydantic no dependen de SQLAlchemy ni de las
  APIs. La conversión a filas ORM es explícita.
- **Persistencia idempotente:** `OpportunityRepository.upsert()` usa
  `ON CONFLICT DO UPDATE` sobre `(source, external_id)`.
- **Fechas:** el dominio exige datetimes con zona horaria. SQLite almacena
  ISO-8601 UTC mediante un tipo SQLAlchemy propio.
- **Primera detección:** `first_seen_at` no se sobrescribe en una actualización.
- **Cambios reales:** `last_changed_at` solo cambia cuando cambia el contenido
  normalizado, no en cada comprobación.
- **Histórico:** las oportunidades cerradas se conservan y no se listan como
  activas.
- **Sin secretos:** `.env` está ignorado. Los secretos se representan con
  `SecretStr` y no se imprimen en la CLI.
- **Sin IA y sin llamadas externas en Etapa 1.**

## Próximas etapas

1. Clientes HTTP de Licitaciones y Compra Ágil, con throttling, reintentos y
   manejo de cuota.
2. Recolección, normalización y filtrado por palabras clave.
3. Validación y evaluación determinista de viabilidad.
4. Informes y notificaciones Telegram.
5. Automatización con systemd.

No avanzar a la Etapa 2 sin aprobación.
