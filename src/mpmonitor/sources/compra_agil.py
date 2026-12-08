"""Cliente y parsing de Compra Ágil API v2."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mpmonitor.domain.regions import Region
from mpmonitor.sources.base import BaseSourceClient
from mpmonitor.sources.errors import (
    AuthenticationError,
    InvalidResponseError,
    QuotaExhaustedError,
    SourceAPIError,
    SourceHTTPError,
)
from mpmonitor.sources.http import QueryValue
from mpmonitor.sources.timezones import format_api_datetime

SOURCE = "compra_agil"
BASE_URL = "https://api2.mercadopublico.cl"
LIST_PATH = "/v2/compra-agil"
VALID_ESTADOS = frozenset(
    {
        "publicada",
        "cerrada",
        "desierta",
        "cancelada",
        "proveedor_seleccionado",
        "oc_emitida",
    }
)


class _DTO(BaseModel):
    model_config = ConfigDict(extra="ignore")


class EstadoDTO(_DTO):
    id_estado: int | None = None
    codigo: str | None = None
    glosa: str | None = None


class ConvocatoriaDTO(_DTO):
    estado_convocatoria: int | None = None
    descripcion: str | None = None
    fecha_cierre_primer_llamado: str | None = None
    fecha_cierre_segundo_llamado: str | None = None


class FechasDTO(_DTO):
    fecha_publicacion: str | None = None
    fecha_cierre: str | None = None
    fecha_ultimo_cambio: str | None = None
    fecha_cancelacion: str | None = None


class MontosDTO(_DTO):
    moneda: str | None = None
    monto_disponible: Decimal | None = None
    monto_disponible_clp: Decimal | None = None


class InstitucionDTO(_DTO):
    organismo_comprador: str | None = None
    rut: str | None = None
    unidad_compra: str | None = None
    region: int | None = None
    nombre_region: str | None = None


class DocumentoDTO(_DTO):
    id: str | None = None
    nombre: str | None = None


class PaginacionDTO(_DTO):
    total_paginas: int
    numero_pagina: int
    tamano_pagina: int
    total_resultados: int


class ErrorDTO(_DTO):
    codigo: str
    mensaje: str | None = None
    detalle: str | None = None


class CompraAgilListItemDTO(_DTO):
    codigo: str = Field(min_length=1)
    nombre: str = Field(min_length=1)
    estado: EstadoDTO | None = None
    convocatoria: ConvocatoriaDTO | None = None
    documentos: list[DocumentoDTO] = Field(default_factory=list)
    fechas: FechasDTO | None = None
    montos: MontosDTO | None = None
    institucion: InstitucionDTO | None = None
    links: dict[str, Any] | None = None


class PresupuestoDTO(_DTO):
    tipo_presupuesto: str | None = None
    moneda: str | None = None
    presupuesto_estimado: Decimal | None = None
    monto_disponible: Decimal | None = None
    monto_disponible_clp: Decimal | None = None
    valor_cambio_moneda: Decimal | None = None
    fecha_cambio_moneda: str | None = None


class EntregaDTO(_DTO):
    direccion_entrega: str | None = None
    plazo_entrega_dias: int | None = None


class OrdenCompraDTO(_DTO):
    id_orden_compra: int | None = None
    id_oc: int | None = None
    codigo_orden_compra: str | None = None
    estado_orden_compra: str | None = None


class ProductoDTO(_DTO):
    codigo_producto: int | str | None = None
    nombre: str | None = None
    descripcion: str | None = None
    cantidad: Decimal | None = None
    unidad_medida: str | None = None


class CompraAgilDetailDTO(_DTO):
    codigo: str = Field(min_length=1)
    nombre: str = Field(min_length=1)
    descripcion: str | None = None
    estado: EstadoDTO | None = None
    convocatoria: ConvocatoriaDTO | None = None
    fechas: FechasDTO | None = None
    entrega: EntregaDTO | None = None
    documentos: list[DocumentoDTO] = Field(default_factory=list)
    presupuesto: PresupuestoDTO | None = None
    orden_compra: OrdenCompraDTO | None = None
    institucion: InstitucionDTO | None = None
    productos_solicitados: list[ProductoDTO] = Field(default_factory=list)
    proveedores_cotizando: list[dict[str, Any]] = Field(default_factory=list)
    resumen: dict[str, Any] | None = None
    motivos: dict[str, Any] | None = None
    flags: dict[str, Any] | None = None


@dataclass(frozen=True)
class CompraAgilListing:
    items: tuple[CompraAgilListItemDTO, ...]
    pagination: PaginacionDTO | None
    raw: dict[str, Any]


@dataclass(frozen=True)
class CompraAgilDetail:
    item: CompraAgilDetailDTO
    raw: dict[str, Any]


def _error_code(errors: object) -> ErrorDTO | None:
    if not isinstance(errors, list) or not errors:
        return None
    first = errors[0]
    if not isinstance(first, dict):
        return None
    try:
        return ErrorDTO.model_validate(first)
    except ValidationError:
        return None


def validate_compra_agil_payload(payload: dict[str, Any]) -> None:
    success = payload.get("success")
    errors = payload.get("errors")
    error = _error_code(errors)
    if error is not None:
        code = str(error.codigo)
        message = error.mensaje or "Error informado por la API"
        if code in {"401", "403"}:
            raise AuthenticationError(SOURCE, message)
        if code == "429":
            raise QuotaExhaustedError(SOURCE, message)
        if code in {"500", "502", "503", "504"}:
            raise SourceHTTPError(SOURCE, message, status_code=int(code))
        raise SourceAPIError(SOURCE, message, code=code)
    if success != "OK":
        raise InvalidResponseError(SOURCE, "Respuesta sin estado 'OK' ni errores")
    if not isinstance(payload.get("payload"), dict):
        raise InvalidResponseError(SOURCE, "Respuesta 'OK' sin objeto 'payload'")


def parse_compra_agil_listing(payload: dict[str, Any]) -> CompraAgilListing:
    raw_payload = payload.get("payload")
    if not isinstance(raw_payload, dict):
        raise InvalidResponseError(SOURCE, "Payload de listado inválido")
    raw_items = raw_payload.get("items")
    if not isinstance(raw_items, list):
        raise InvalidResponseError(SOURCE, "El payload no contiene una lista 'items'")

    items: list[CompraAgilListItemDTO] = []
    for index, raw_item in enumerate(raw_items):
        if not isinstance(raw_item, dict):
            raise InvalidResponseError(SOURCE, f"El ítem {index} no es un objeto")
        try:
            items.append(CompraAgilListItemDTO.model_validate(raw_item))
        except ValidationError as exc:
            raise InvalidResponseError(
                SOURCE,
                f"Ítem {index} inválido: {exc.error_count()} error(es)",
            ) from exc

    pagination_raw = raw_payload.get("paginacion")
    pagination: PaginacionDTO | None = None
    if pagination_raw is not None:
        if not isinstance(pagination_raw, dict):
            raise InvalidResponseError(SOURCE, "El campo 'paginacion' no es un objeto")
        try:
            pagination = PaginacionDTO.model_validate(pagination_raw)
        except ValidationError as exc:
            raise InvalidResponseError(
                SOURCE,
                f"Paginación inválida: {exc.error_count()} error(es)",
            ) from exc
    return CompraAgilListing(items=tuple(items), pagination=pagination, raw=payload)


def parse_compra_agil_detail(payload: dict[str, Any], codigo: str) -> CompraAgilDetail:
    raw_payload = payload.get("payload")
    if not isinstance(raw_payload, dict):
        raise InvalidResponseError(SOURCE, f"Detalle inválido para {codigo}")
    try:
        item = CompraAgilDetailDTO.model_validate(raw_payload)
    except ValidationError as exc:
        raise InvalidResponseError(
            SOURCE,
            f"Detalle de Compra Ágil inválido: {exc.error_count()} error(es)",
        ) from exc
    return CompraAgilDetail(item=item, raw=raw_payload)


def _estados(value: str | Sequence[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",") if part.strip()]
    else:
        parts = [str(part).strip() for part in value if str(part).strip()]
    invalid = [part for part in parts if part not in VALID_ESTADOS]
    if invalid:
        raise ValueError(f"Estados de Compra Ágil inválidos: {', '.join(invalid)}")
    return parts


def _regiones(value: int | Sequence[int] | None) -> list[int]:
    if value is None:
        return []
    values = [value] if isinstance(value, int) else list(value)
    invalid = [item for item in values if Region.from_code(int(item)) is None]
    if invalid:
        raise ValueError(f"Regiones inválidas: {invalid}")
    return [int(item) for item in values]


class CompraAgilClient(BaseSourceClient):
    source = SOURCE
    base_url = BASE_URL

    def list(
        self,
        *,
        publicado_desde: datetime | None = None,
        publicado_hasta: datetime | None = None,
        cambio_desde: datetime | None = None,
        cambio_hasta: datetime | None = None,
        ttl_cambio_ms: int | None = None,
        estado: str | Sequence[str] | None = None,
        region: int | Sequence[int] | None = None,
        q: str | None = None,
        id: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> CompraAgilListing:
        if q is not None and id is not None:
            raise ValueError("'q' e 'id' son mutuamente excluyentes")
        if ttl_cambio_ms is not None and (cambio_desde is not None or cambio_hasta is not None):
            raise ValueError("ttl_cambio_ms no se combina con cambio_desde/cambio_hasta")
        if (
            publicado_desde is not None
            and publicado_hasta is not None
            and publicado_desde > publicado_hasta
        ):
            raise ValueError("publicado_desde no puede ser posterior a publicado_hasta")
        if page < 1:
            raise ValueError("page debe ser mayor o igual a 1")
        if not 1 <= page_size <= 50:
            raise ValueError("page_size debe estar entre 1 y 50")
        if ttl_cambio_ms is not None and ttl_cambio_ms <= 0:
            raise ValueError("ttl_cambio_ms debe ser positivo")

        params: list[tuple[str, QueryValue]] = []
        for key, value in (
            ("publicado_desde", publicado_desde),
            ("publicado_hasta", publicado_hasta),
            ("cambio_desde", cambio_desde),
            ("cambio_hasta", cambio_hasta),
        ):
            if value is not None:
                params.append((key, format_api_datetime(value, source=SOURCE)))
        if ttl_cambio_ms is not None:
            params.append(("ttl_cambio_ms", str(ttl_cambio_ms)))

        estados = _estados(estado)
        if estados:
            params.append(("estado", ",".join(estados)))
        for region_code in _regiones(region):
            params.append(("region", str(region_code)))
        if q is not None:
            if not q.strip():
                raise ValueError("q no puede estar vacío")
            params.append(("q", q.strip()))
        if id is not None:
            if not id.strip():
                raise ValueError("id no puede estar vacío")
            params.append(("id", id.strip()))

        # Nombres oficiales documentados. La API no usa page/page_size.
        params.append(("numero_pagina", str(page)))
        params.append(("tamano_pagina", str(page_size)))

        payload = self._get_json(
            LIST_PATH,
            params=params,
            headers={"ticket": self._ticket},
            validate=validate_compra_agil_payload,
        )
        return parse_compra_agil_listing(payload)

    def get_detail(self, codigo: str) -> CompraAgilDetail:
        if not codigo.strip():
            raise ValueError("codigo no puede estar vacío")
        path = f"{LIST_PATH}/{quote(codigo.strip(), safe='')}"
        payload = self._get_json(
            path,
            headers={"ticket": self._ticket},
            validate=validate_compra_agil_payload,
        )
        return parse_compra_agil_detail(payload, codigo)

    def iter_pages(
        self,
        *,
        publicado_desde: datetime | None = None,
        publicado_hasta: datetime | None = None,
        cambio_desde: datetime | None = None,
        cambio_hasta: datetime | None = None,
        ttl_cambio_ms: int | None = None,
        estado: str | Sequence[str] | None = None,
        region: int | Sequence[int] | None = None,
        q: str | None = None,
        id: str | None = None,
        page: int = 1,
        page_size: int = 50,
        max_pages: int | None = None,
    ) -> Iterator[CompraAgilListing]:
        if max_pages is not None and max_pages < 1:
            raise ValueError("max_pages debe ser positivo")
        current = page
        yielded = 0
        while True:
            listing = self.list(
                publicado_desde=publicado_desde,
                publicado_hasta=publicado_hasta,
                cambio_desde=cambio_desde,
                cambio_hasta=cambio_hasta,
                ttl_cambio_ms=ttl_cambio_ms,
                estado=estado,
                region=region,
                q=q,
                id=id,
                page=current,
                page_size=page_size,
            )
            yield listing
            yielded += 1
            if max_pages is not None and yielded >= max_pages:
                return
            if listing.pagination is None:
                return
            if listing.pagination.numero_pagina >= listing.pagination.total_paginas:
                return
            current += 1
