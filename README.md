# mercado-publico-monitor

Monitor automatizado de oportunidades de contratación pública en Chile. La
versión 1 prioriza servicios tecnológicos que puede ejecutar un proveedor
pequeño o un desarrollador independiente.

Esta es la **Etapa 3**: estructura, dominio, persistencia SQLite, migraciones,
clientes HTTP, adaptadores, recolección manual, filtro de relevancia y
persistencia de oportunidades. Todavía no hay validación de vigencia,
evaluación de viabilidad, Telegram ni systemd.

## Requisitos

- Debian 13 o compatible.
- Python 3.13 o superior.
- `uv` para administrar el entorno virtual y las dependencias.
- SQLite (incluido en Python mediante `sqlite3`).

Las pruebas no requieren credenciales. Para ejecutar llamadas reales se
necesita `MERCADO_PUBLICO_TICKET`; el token de Telegram se usará en una etapa
posterior. No se asume que el ticket ya esté disponible.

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
| `MERCADO_PUBLICO_TICKET` | vacío | Ticket de API |
| `TELEGRAM_BOT_TOKEN` | vacío | Token de Telegram, etapa posterior |
| `TELEGRAM_CHAT_ID` | vacío | Chat de Telegram, etapa posterior |
| `HTTP_TIMEOUT_SECONDS` | `20` | Timeout HTTP |
| `HTTP_MIN_INTERVAL_SECONDS` | `1.2` | Espaciado entre solicitudes |
| `HTTP_USER_AGENT` | `mercado-publico-monitor/0.3.0` | User-Agent identificable |
| `HTTP_MAX_ATTEMPTS` | `3` | Intentos totales por solicitud |
| `HTTP_BACKOFF_BASE_SECONDS` | `1` | Base del backoff exponencial |
| `HTTP_BACKOFF_MAX_SECONDS` | `30` | Tope del backoff |
| `HTTP_RETRY_JITTER_SECONDS` | `0.5` | Jitter adicional |
| `DAILY_REQUEST_BUDGET` | `8000` | Tope local de cuota diaria |
| `RELEVANCE_MIN_SCORE` | `5` | Umbral mínimo de relevancia |
| `COMPRA_AGIL_LOOKBACK_HOURS` | `24` | Ventana inicial de Compra Ágil |
| `COLLECTION_OVERLAP_MINUTES` | `5` | Solapamiento entre ejecuciones |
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

La migración `0002_work_mode_relevance` agrega `work_mode` y
`relevance_score`. Las categorías detectadas se guardan en
`opportunity_categories`.

Revisar el estado de las migraciones:

```bash
uv run alembic current
uv run alembic history
```

## Uso

Comandos disponibles:

```bash
uv run mpmonitor --version
uv run mpmonitor config-check
uv run mpmonitor init-db
```

Recolección manual:

```bash
# Ambas fuentes, solo candidatos por título
uv run mpmonitor collect

# Sin persistir cambios
uv run mpmonitor collect --dry-run

# Una fuente
uv run mpmonitor collect --source licitaciones
uv run mpmonitor collect --source compra_agil

# Consultar detalle de todas las licitaciones activas
uv run mpmonitor collect --source licitaciones --full

# Limitar pruebas
uv run mpmonitor collect --limit 20
uv run mpmonitor collect --source compra_agil --since 2026-12-01 --max-pages 2
```

`collect` requiere `MERCADO_PUBLICO_TICKET` y una base migrada. Devuelve código
de salida 1 si alguna fuente termina en `partial` o `failed`.

`python -m mpmonitor` también funciona dentro del entorno virtual.

## Recolección y filtro

- **Licitaciones:** descarga activas, prefiltra por título y consulta detalle
  solo de candidatos. `--full` o `LICITACIONES_DETAIL_STRATEGY=full` consulta
  todas, pero puede consumir ~4.700 solicitudes y 80 minutos.
- **Compra Ágil:** sincronización incremental por `cambio_desde`. Usa la
  última ejecución exitosa menos un solapamiento de 5 minutos. Si no existe,
  usa 24 horas.
- **Filtro:** reglas deterministas por categoría tecnológica, términos
  negativos, prioridad Maule y modalidad de trabajo.
- **Remoto/presencial:** se detecta por texto. Sin evidencia queda
  `desconocido`; no se asume remoto.
- **Persistencia:** solo se guardan oportunidades que superan el umbral. Las
  categorías se reemplazan sin duplicar. `first_seen_at` se conserva.
- **Errores:** una fuente puede quedar `partial` o `failed`. No se convierte un
  fallo en una lista vacía.
- **Cuota:** `RequestBudget` compartido entre fuentes y registro diario en
  `api_usage`.

## Clientes HTTP

Los clientes también se pueden usar desde Python con el ticket configurado:

```python
from mpmonitor.config import get_settings
from mpmonitor.sources import CompraAgilClient, LicitacionesClient
from mpmonitor.sources.http import RequestBudget

settings = get_settings()
budget = RequestBudget(settings.daily_request_budget)

with LicitacionesClient.from_settings(settings, budget=budget) as licitaciones:
    activas = licitaciones.list_active()
    detalle = licitaciones.get_detail("CODIGO-DE-LICITACION")

with CompraAgilClient.from_settings(settings, budget=budget) as compra_agil:
    pagina = compra_agil.list(estado="publicada", region=7, page_size=50)
    detalle_ca = compra_agil.get_detail("CODIGO-COT26")
```

Los métodos devuelven DTO de parsing. La conversión al dominio se hace con:

```python
from datetime import UTC, datetime

from mpmonitor.sources.compra_agil_adapter import to_domain_from_detail
from mpmonitor.sources.licitaciones_adapter import to_domain

opportunity = to_domain(detalle, observed_at=datetime.now(UTC))
opportunity_ca = to_domain_from_detail(detalle_ca, observed_at=datetime.now(UTC))
```

Licitaciones entrega información básica en el listado. Para obtener comprador,
región, presupuesto e ítems hay que consultar el detalle. Compra Ágil incluye
esos datos en el listado.

Comparte el mismo `RequestBudget` entre ambos clientes si se usan en la misma
ejecución; de lo contrario cada instancia tendría su propio tope local.

Las fechas ingenuas se interpretan como `America/Santiago` y se convierten a
UTC. Los errores tipados están en `mpmonitor.sources.errors`. No se registran
tickets ni tokens.

La API de Compra Ágil usa `numero_pagina` y `tamano_pagina`. El cliente recibe
`page` y `page_size` como nombres internos y envía los nombres oficiales. Ver
`docs/api-notes.md`.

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
- Parsing de listados y detalles de ambas APIs.
- Paginación de Compra Ágil.
- Conversión de fechas ingenuas desde `America/Santiago`.
- Presupuesto nulo versus presupuesto cero.
- HTTP 203, 429, 401, 403, 404 y 5xx.
- Error de concurrencia 10500.
- Timeout y errores de conexión.
- Ticket ausente.
- JSON inválido.
- Reintentos con backoff y ausencia de concurrencia.
- Filtro por categorías, términos negativos y prioridad Maule.
- Detección de trabajo remoto, presencial, mixto y desconocido.
- Recolección end-to-end con clientes simulados.
- Deduplicación y actualización en una segunda ejecución.
- Skip de detalles para títulos no relevantes.
- Dry-run sin persistencia.
- Cuota agotada y fallo parcial sin ocultar errores.
- Ventana incremental de Compra Ágil.
- Migración con filas existentes desde `0001_initial`.

Las pruebas usan `httpx.MockTransport` y fixtures locales. No realizan llamadas
reales ni necesitan ticket.

## Estructura

```text
.
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       ├── 0001_initial.py
│       └── 0002_work_mode_relevance.py
├── src/mpmonitor/
│   ├── cli.py
│   ├── config.py
│   ├── logging.py
│   ├── py.typed
│   ├── domain/
│   │   ├── enums.py
│   │   ├── models.py
│   │   └── regions.py
│   ├── services/
│   │   ├── collector.py
│   │   └── relevance.py
│   ├── sources/
│   │   ├── base.py
│   │   ├── compra_agil.py
│   │   ├── compra_agil_adapter.py
│   │   ├── errors.py
│   │   ├── http.py
│   │   ├── licitaciones.py
│   │   ├── licitaciones_adapter.py
│   │   └── timezones.py
│   └── db/
│       ├── base.py
│       ├── models.py
│       ├── repositories.py
│       ├── session.py
│       └── types.py
├── docs/
│   ├── api-notes.md
│   └── relevance.md
├── tests/
│   ├── conftest.py
│   ├── fixtures/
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
  `SecretStr`, no se imprimen y los loggers de `httpx` se silencian porque la
  URL de Licitaciones contiene el ticket.
- **Sin concurrencia:** el transporte usa un lock y espacia solicitudes.
- **Errores tipados:** autenticación, cuota, HTTP, conexión, respuesta inválida
  y concurrencia.
- **Filtro determinista:** categorías, términos negativos, Maule y modalidad de
  trabajo. Sin IA.
- **Cobertura parcial explícita:** cada fuente registra `ok`, `partial` o
  `failed`; no se transforma un fallo en “sin coincidencias”.
- **Cuota doble:** tope local en memoria y registro diario en `api_usage`.
- **Sin IA.**

## Próximas etapas

1. Validación de vigencia y evaluación determinista de viabilidad.
2. Informes y notificaciones Telegram.
3. Automatización con systemd.

No avanzar a la Etapa 4 sin aprobación.
