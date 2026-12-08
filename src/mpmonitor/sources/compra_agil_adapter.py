"""Normalización de Compra Ágil API v2 al dominio."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote

from mpmonitor.domain.enums import OpportunityStatus, Source
from mpmonitor.domain.models import Budget, Buyer, Opportunity
from mpmonitor.domain.regions import normalize_region
from mpmonitor.sources.compra_agil import (
    SOURCE,
    CompraAgilDetail,
    CompraAgilDetailDTO,
    CompraAgilListItemDTO,
    EstadoDTO,
    FechasDTO,
    InstitucionDTO,
    MontosDTO,
    PresupuestoDTO,
)
from mpmonitor.sources.errors import InvalidResponseError, NormalizationError
from mpmonitor.sources.timezones import ensure_observed_at, parse_source_datetime

NO_INFORMADO = "No informado"
UNKNOWN_CURRENCY = "XXX"
COMPRA_AGIL_URL = "https://buscador.mercadopublico.cl/ficha?code={codigo}"
MODALITY = "Compra Ágil"

STATUS_BY_CODE: dict[str, OpportunityStatus] = {
    "publicada": OpportunityStatus.PUBLISHED,
    "cerrada": OpportunityStatus.CLOSED,
    "desierta": OpportunityStatus.DESERTED,
    "cancelada": OpportunityStatus.CANCELLED,
    "proveedor_seleccionado": OpportunityStatus.PROVIDER_SELECTED,
}


def _status(code: str | None) -> OpportunityStatus:
    if code is None:
        return OpportunityStatus.UNKNOWN
    return STATUS_BY_CODE.get(code, OpportunityStatus.UNKNOWN)


def _buyer(institucion: InstitucionDTO | None) -> Buyer:
    if institucion is None:
        return Buyer(name=NO_INFORMADO)
    region = normalize_region(institucion.region)
    if region is None and institucion.nombre_region:
        region = normalize_region(institucion.nombre_region)
    region_name = institucion.nombre_region or (region.label if region is not None else None)
    return Buyer(
        name=institucion.organismo_comprador or institucion.unidad_compra or NO_INFORMADO,
        rut=institucion.rut,
        region_code=int(region) if region is not None else None,
        region_name=region_name,
    )


def _budget_from_values(
    *,
    amount: Decimal | None,
    currency: str | None,
    kind: str | None,
    normalized_clp: Decimal | None = None,
    estimated: Decimal | None = None,
) -> Budget:
    if amount is not None:
        return Budget(
            amount=amount,
            currency=(currency or UNKNOWN_CURRENCY).upper(),
            is_published=True,
            kind=kind,
        )
    if normalized_clp is not None:
        return Budget(
            amount=normalized_clp,
            currency="CLP",
            is_published=True,
            kind="monto_disponible_clp",
        )
    if estimated is not None:
        return Budget(
            amount=estimated,
            currency=(currency or UNKNOWN_CURRENCY).upper(),
            is_published=True,
            kind="presupuesto_estimado",
        )
    return Budget(currency=(currency or UNKNOWN_CURRENCY).upper())


def _budget_from_detail(presupuesto: PresupuestoDTO | None) -> Budget:
    if presupuesto is None:
        return Budget(currency=UNKNOWN_CURRENCY)
    return _budget_from_values(
        amount=presupuesto.monto_disponible,
        currency=presupuesto.moneda,
        kind=presupuesto.tipo_presupuesto,
        normalized_clp=presupuesto.monto_disponible_clp,
        estimated=presupuesto.presupuesto_estimado,
    )


def _budget_from_list(montos: MontosDTO | None) -> Budget:
    if montos is None:
        return Budget(currency=UNKNOWN_CURRENCY)
    return _budget_from_values(
        amount=montos.monto_disponible,
        currency=montos.moneda,
        kind="monto_disponible",
        normalized_clp=montos.monto_disponible_clp,
    )


def _common_fields(
    *,
    codigo: str,
    nombre: str,
    descripcion: str | None,
    estado: EstadoDTO | None,
    fechas: FechasDTO | None,
    institucion: InstitucionDTO | None,
    budget: Budget,
    raw: dict[str, Any],
    observed_at: datetime,
) -> Opportunity:
    if not codigo:
        raise NormalizationError(SOURCE, "Compra Ágil sin código")
    try:
        return Opportunity(
            source=Source.COMPRA_AGIL,
            external_id=codigo,
            title=nombre,
            description=descripcion,
            buyer=_buyer(institucion),
            modality=MODALITY,
            status=_status(estado.codigo if estado is not None else None),
            source_status=(
                estado.codigo if estado is not None and estado.codigo else "no_informado"
            ),
            published_at=parse_source_datetime(
                fechas.fecha_publicacion if fechas else None,
                source=SOURCE,
                field="fechas.fecha_publicacion",
            ),
            closes_at=parse_source_datetime(
                fechas.fecha_cierre if fechas else None,
                source=SOURCE,
                field="fechas.fecha_cierre",
            ),
            budget=budget,
            official_url=COMPRA_AGIL_URL.format(codigo=quote(codigo, safe="")),
            first_seen_at=ensure_observed_at(observed_at, source=SOURCE),
            last_checked_at=ensure_observed_at(observed_at, source=SOURCE),
            raw_data=dict(raw),
        )
    except InvalidResponseError:
        raise
    except ValueError as exc:
        raise NormalizationError(SOURCE, f"No se pudo normalizar la Compra Ágil: {exc}") from exc


def to_domain_from_list(
    item: CompraAgilListItemDTO,
    *,
    raw: dict[str, Any],
    observed_at: datetime,
) -> Opportunity:
    return _common_fields(
        codigo=item.codigo,
        nombre=item.nombre,
        descripcion=None,
        estado=item.estado,
        fechas=item.fechas,
        institucion=item.institucion,
        budget=_budget_from_list(item.montos),
        raw=raw,
        observed_at=observed_at,
    )


def to_domain_from_detail(detail: CompraAgilDetail, *, observed_at: datetime) -> Opportunity:
    item: CompraAgilDetailDTO = detail.item
    return _common_fields(
        codigo=item.codigo,
        nombre=item.nombre,
        descripcion=item.descripcion,
        estado=item.estado,
        fechas=item.fechas,
        institucion=item.institucion,
        budget=_budget_from_detail(item.presupuesto),
        raw=detail.raw,
        observed_at=observed_at,
    )
