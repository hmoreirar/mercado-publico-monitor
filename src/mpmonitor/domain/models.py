"""Modelos de dominio puros.

No dependen de SQLAlchemy, httpx ni de las estructuras de respuesta de las APIs.
Los adaptadores de infraestructura se encargan de convertir sus datos a estos
modelos.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Self

from pydantic import (
    AnyHttpUrl,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from mpmonitor.domain.enums import (
    Category,
    Confidence,
    OpportunityStatus,
    Source,
    Viability,
    WorkMode,
)
from mpmonitor.domain.regions import Region, region_name


class Budget(BaseModel):
    """Presupuesto publicado o estimado."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    amount: Decimal | None = Field(default=None, ge=0)
    currency: str = Field(default="CLP", min_length=3, max_length=3)
    is_published: bool = False
    kind: str | None = Field(default=None, max_length=50)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def validate_published_amount(self) -> Self:
        if self.is_published and self.amount is None:
            raise ValueError("Un presupuesto publicado debe tener monto")
        return self


class Buyer(BaseModel):
    """Organismo comprador."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str | None = Field(default=None, max_length=100)
    name: str = Field(min_length=1, max_length=500)
    rut: str | None = Field(default=None, max_length=100)
    region_code: int | None = None
    region_name: str | None = Field(default=None, max_length=200)
    commune: str | None = Field(default=None, max_length=200)

    @field_validator("region_code")
    @classmethod
    def validate_region_code(cls, value: int | None) -> int | None:
        if value is not None and Region.from_code(value) is None:
            raise ValueError(f"Código de región inválido: {value}")
        return value

    @property
    def resolved_region_name(self) -> str | None:
        return self.region_name or region_name(self.region_code)


class Opportunity(BaseModel):
    """Oportunidad normalizada, independiente de su fuente."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: Source
    external_id: str = Field(min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    buyer: Buyer
    modality: str = Field(min_length=1, max_length=100)
    status: OpportunityStatus
    source_status: str = Field(min_length=1, max_length=100)
    published_at: AwareDatetime | None = None
    closes_at: AwareDatetime | None = None
    budget: Budget = Field(default_factory=Budget)
    official_url: AnyHttpUrl | None = None
    work_mode: WorkMode = WorkMode.UNKNOWN
    relevance_score: int = Field(default=0, ge=0, le=100)
    first_seen_at: AwareDatetime
    last_checked_at: AwareDatetime
    last_changed_at: AwareDatetime | None = None
    raw_data: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        if self.first_seen_at > self.last_checked_at:
            raise ValueError("first_seen_at no puede ser posterior a last_checked_at")
        if self.last_changed_at is not None and self.last_changed_at > self.last_checked_at:
            raise ValueError("last_changed_at no puede ser posterior a last_checked_at")
        if (
            self.published_at is not None
            and self.closes_at is not None
            and self.published_at > self.closes_at
        ):
            raise ValueError("published_at no puede ser posterior a closes_at")
        return self

    def is_open_at(self, moment: datetime) -> bool:
        """Indica si la oportunidad está publicada y aún no cierra.

        Una fecha de cierre desconocida no se interpreta como cerrada. El estado
        publicado se conserva como activo con una advertencia de dato faltante.
        """

        if moment.tzinfo is None:
            raise ValueError("moment debe incluir zona horaria")
        if self.status is not OpportunityStatus.PUBLISHED:
            return False
        return self.closes_at is None or self.closes_at > moment


class DetectedCategory(BaseModel):
    """Categoría detectada y evidencia textual que la sustenta."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    category: Category
    matched_terms: tuple[str, ...] = ()
    score: int = Field(default=0, ge=0)


class ViabilityAssessment(BaseModel):
    """Evaluación determinista de viabilidad.

    ``reasons`` explica la clasificación. ``data_gaps`` enumera datos que no se
    pudieron verificar, por ejemplo garantías o experiencia exigida.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    viability: Viability
    score: int = Field(ge=0, le=100)
    reasons: tuple[str, ...] = Field(min_length=1)
    data_gaps: tuple[str, ...] = ()
    confidence: Confidence = Confidence.MEDIA
    rules_version: str = Field(default="rules-v1", min_length=1, max_length=50)
    evaluated_at: AwareDatetime
