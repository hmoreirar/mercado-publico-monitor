"""Cliente y parsing de Licitaciones API v1."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from mpmonitor.sources.base import BaseSourceClient
from mpmonitor.sources.errors import (
    APIConcurrencyError,
    AuthenticationError,
    InvalidResponseError,
    QuotaExhaustedError,
    SourceAPIError,
    SourceHTTPError,
    SourceNotFoundError,
)
from mpmonitor.sources.timezones import format_date_ddmmaaaa

SOURCE = "licitaciones"
BASE_URL = "https://api.mercadopublico.cl"
LIST_PATH = "/servicios/v1/publico/licitaciones.json"


class _DTO(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")


class CompradorDTO(_DTO):
    codigo_organismo: str | None = Field(default=None, alias="CodigoOrganismo")
    nombre_organismo: str | None = Field(default=None, alias="NombreOrganismo")
    rut_unidad: str | None = Field(default=None, alias="RutUnidad")
    codigo_unidad: str | None = Field(default=None, alias="CodigoUnidad")
    nombre_unidad: str | None = Field(default=None, alias="NombreUnidad")
    direccion_unidad: str | None = Field(default=None, alias="DireccionUnidad")
    comuna_unidad: str | None = Field(default=None, alias="ComunaUnidad")
    region_unidad: str | None = Field(default=None, alias="RegionUnidad")


class FechasDTO(_DTO):
    fecha_publicacion: str | None = Field(default=None, alias="FechaPublicacion")
    fecha_cierre: str | None = Field(default=None, alias="FechaCierre")
    fecha_adjudicacion: str | None = Field(default=None, alias="FechaAdjudicacion")
    fecha_estimada_adjudicacion: str | None = Field(default=None, alias="FechaEstimadaAdjudicacion")


class ItemDTO(_DTO):
    codigo_producto: int | str | None = Field(default=None, alias="CodigoProducto")
    codigo_categoria: str | None = Field(default=None, alias="CodigoCategoria")
    categoria: str | None = Field(default=None, alias="Categoria")
    nombre_producto: str | None = Field(default=None, alias="NombreProducto")
    descripcion: str | None = Field(default=None, alias="Descripcion")
    cantidad: Decimal | None = Field(default=None, alias="Cantidad")
    unidad_medida: str | None = Field(default=None, alias="UnidadMedida")


class ItemsDTO(_DTO):
    cantidad: int | None = Field(default=None, alias="Cantidad")
    listado: list[ItemDTO] = Field(default_factory=list, alias="Listado")


class LicitacionListItemDTO(_DTO):
    codigo: str = Field(min_length=1, alias="CodigoExterno")
    nombre: str = Field(min_length=1, alias="Nombre")
    codigo_estado: int | None = Field(default=None, alias="CodigoEstado")
    descripcion: str | None = Field(default=None, alias="Descripcion")
    fecha_cierre: str | None = Field(default=None, alias="FechaCierre")
    estado: str | None = Field(default=None, alias="Estado")
    comprador: CompradorDTO | None = Field(default=None, alias="Comprador")


class LicitacionDetailDTO(LicitacionListItemDTO):
    fechas: FechasDTO | None = Field(default=None, alias="Fechas")
    monto_estimado: Decimal | None = Field(default=None, alias="MontoEstimado")
    moneda: str | None = Field(default=None, alias="Moneda")
    visibilidad_monto: int | None = Field(default=None, alias="VisibilidadMonto")
    estimacion: int | None = Field(default=None, alias="Estimacion")
    tipo: str | None = Field(default=None, alias="Tipo")
    items: ItemsDTO | None = Field(default=None, alias="Items")


@dataclass(frozen=True)
class LicitacionesListing:
    items: tuple[LicitacionListItemDTO, ...]
    raw: dict[str, Any]


@dataclass(frozen=True)
class LicitacionDetail:
    item: LicitacionDetailDTO
    raw: dict[str, Any]


def validate_licitaciones_payload(payload: dict[str, Any]) -> None:
    """Detecta errores de negocio que vienen en el cuerpo JSON."""

    code = payload.get("Codigo")
    if code is None:
        return
    code_text = str(code)
    message = str(payload.get("Mensaje") or "Error informado por la API")
    if code_text in {"203", "401", "403"} or "ticket" in message.lower():
        raise AuthenticationError(SOURCE, message)
    if code_text == "10500" or "simultánea" in message.lower() or "simultanea" in message.lower():
        raise APIConcurrencyError(SOURCE, message)
    if code_text == "429":
        raise QuotaExhaustedError(SOURCE, message)
    try:
        status = int(code_text)
    except ValueError:
        status = 0
    if status >= 500:
        raise SourceHTTPError(SOURCE, message, status_code=status)
    raise SourceAPIError(SOURCE, message, code=code_text)


def _empty_listing(payload: dict[str, Any]) -> bool:
    if "Listado" in payload and payload["Listado"] is not None:
        return False
    count = payload.get("Cantidad")
    if count is None:
        return False
    try:
        return int(count) == 0
    except (TypeError, ValueError):
        return False


def parse_licitaciones_listing(payload: dict[str, Any]) -> LicitacionesListing:
    raw_items = payload.get("Listado")
    if raw_items is None:
        if not _empty_listing(payload):
            raise InvalidResponseError(
                SOURCE,
                "Respuesta sin 'Listado' y sin 'Cantidad' cero",
            )
        raw_items = []
    if not isinstance(raw_items, list):
        raise InvalidResponseError(SOURCE, "El campo 'Listado' no es una lista")

    items: list[LicitacionListItemDTO] = []
    for index, raw_item in enumerate(raw_items):
        if not isinstance(raw_item, dict):
            raise InvalidResponseError(SOURCE, f"El ítem {index} de 'Listado' no es un objeto")
        try:
            items.append(LicitacionListItemDTO.model_validate(raw_item))
        except ValidationError as exc:
            raise InvalidResponseError(
                SOURCE,
                f"Ítem {index} de 'Listado' inválido: {exc.error_count()} error(es)",
            ) from exc
    return LicitacionesListing(items=tuple(items), raw=payload)


def parse_licitacion_detail(payload: dict[str, Any], codigo: str) -> LicitacionDetail:
    raw_items = payload.get("Listado")
    if raw_items is None:
        raise SourceNotFoundError(
            SOURCE,
            f"Licitación {codigo} no encontrada",
            status_code=404,
        )
    if not isinstance(raw_items, list):
        raise InvalidResponseError(SOURCE, "El campo 'Listado' no es una lista")
    if not raw_items:
        raise SourceNotFoundError(
            SOURCE,
            f"Licitación {codigo} no encontrada",
            status_code=404,
        )
    raw_item = raw_items[0]
    if not isinstance(raw_item, dict):
        raise InvalidResponseError(SOURCE, "El detalle de la licitación no es un objeto")
    try:
        item = LicitacionDetailDTO.model_validate(raw_item)
    except ValidationError as exc:
        raise InvalidResponseError(
            SOURCE,
            f"Detalle de licitación inválido: {exc.error_count()} error(es)",
        ) from exc
    return LicitacionDetail(item=item, raw=raw_item)


class LicitacionesClient(BaseSourceClient):
    source = SOURCE
    base_url = BASE_URL

    def list_by_date(self, day: date) -> LicitacionesListing:
        payload = self._get_json(
            LIST_PATH,
            params={"fecha": format_date_ddmmaaaa(day), "ticket": self._ticket},
            validate=validate_licitaciones_payload,
        )
        return parse_licitaciones_listing(payload)

    def list_active(self) -> LicitacionesListing:
        payload = self._get_json(
            LIST_PATH,
            params={"estado": "activas", "ticket": self._ticket},
            validate=validate_licitaciones_payload,
        )
        return parse_licitaciones_listing(payload)

    def get_detail(self, codigo: str) -> LicitacionDetail:
        code = codigo.strip()
        if not code:
            raise ValueError("codigo no puede estar vacío")
        payload = self._get_json(
            LIST_PATH,
            params={"codigo": code, "ticket": self._ticket},
            validate=validate_licitaciones_payload,
        )
        return parse_licitacion_detail(payload, code)
