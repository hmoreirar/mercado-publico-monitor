"""Normalización de Licitaciones API v1 al dominio."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from urllib.parse import quote

from mpmonitor.domain.enums import OpportunityStatus, Source
from mpmonitor.domain.models import Budget, Buyer, Opportunity
from mpmonitor.domain.regions import normalize_region
from mpmonitor.sources.errors import InvalidResponseError, NormalizationError
from mpmonitor.sources.licitaciones import SOURCE, LicitacionDetail
from mpmonitor.sources.timezones import ensure_observed_at, parse_source_datetime

NO_INFORMADO = "No informado"
UNKNOWN_CURRENCY = "XXX"
LICITACION_URL = (
    "https://www.mercadopublico.cl/Procurement/Modules/RFB/"
    "DetailsAcquisition.aspx?idlicitacion={codigo}"
)

STATUS_BY_CODE: dict[int, OpportunityStatus] = {
    5: OpportunityStatus.PUBLISHED,
    6: OpportunityStatus.CLOSED,
    7: OpportunityStatus.DESERTED,
    8: OpportunityStatus.AWARDED,
    18: OpportunityStatus.REVOKED,
    19: OpportunityStatus.SUSPENDED,
}

ESTIMACION_KIND: dict[int, str] = {
    1: "presupuesto_disponible",
    2: "precio_referencial",
    3: "monto_no_estimado",
}


def _status(item_code: int | None) -> OpportunityStatus:
    if item_code is None:
        return OpportunityStatus.UNKNOWN
    return STATUS_BY_CODE.get(item_code, OpportunityStatus.UNKNOWN)


def _buyer(detail: LicitacionDetail) -> Buyer:
    comprador = detail.item.comprador
    if comprador is None:
        return Buyer(name=NO_INFORMADO)
    raw_region = comprador.region_unidad.strip() if comprador.region_unidad else None
    region = normalize_region(raw_region)
    return Buyer(
        code=comprador.codigo_organismo,
        name=comprador.nombre_organismo or comprador.nombre_unidad or NO_INFORMADO,
        rut=comprador.rut_unidad,
        region_code=int(region) if region is not None else None,
        region_name=raw_region or (region.label if region is not None else None),
        commune=comprador.comuna_unidad,
    )


def _budget(detail: LicitacionDetail) -> Budget:
    item = detail.item
    amount = item.monto_estimado
    currency = item.moneda.strip().upper() if item.moneda else UNKNOWN_CURRENCY
    return Budget(
        amount=Decimal(amount) if amount is not None else None,
        currency=currency,
        is_published=amount is not None and item.visibilidad_monto == 1,
        kind=ESTIMACION_KIND.get(item.estimacion) if item.estimacion is not None else None,
    )


def to_domain(detail: LicitacionDetail, *, observed_at: datetime) -> Opportunity:
    """Convierte un detalle de licitación al modelo de dominio."""

    item = detail.item
    if not item.codigo:
        raise NormalizationError(SOURCE, "Detalle sin código externo")
    fechas = item.fechas
    try:
        return Opportunity(
            source=Source.LICITACION,
            external_id=item.codigo,
            title=item.nombre,
            description=item.descripcion,
            buyer=_buyer(detail),
            modality=item.tipo or "no_informada",
            status=_status(item.codigo_estado),
            source_status=(
                str(item.codigo_estado)
                if item.codigo_estado is not None
                else (item.estado or "no_informado")
            ),
            published_at=parse_source_datetime(
                fechas.fecha_publicacion if fechas else None,
                source=SOURCE,
                field="Fechas.FechaPublicacion",
            ),
            closes_at=parse_source_datetime(
                (fechas.fecha_cierre if fechas else None) or item.fecha_cierre,
                source=SOURCE,
                field="Fechas.FechaCierre",
            ),
            budget=_budget(detail),
            official_url=LICITACION_URL.format(codigo=quote(item.codigo, safe="")),
            first_seen_at=ensure_observed_at(observed_at, source=SOURCE),
            last_checked_at=ensure_observed_at(observed_at, source=SOURCE),
            raw_data=dict(detail.raw),
        )
    except InvalidResponseError:
        raise
    except ValueError as exc:
        raise NormalizationError(SOURCE, f"No se pudo normalizar la licitación: {exc}") from exc
