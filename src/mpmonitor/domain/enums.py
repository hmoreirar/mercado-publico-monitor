"""Enumeraciones del dominio, independientes de infraestructura."""

from __future__ import annotations

from enum import StrEnum


class Source(StrEnum):
    """Fuente oficial de una oportunidad."""

    LICITACION = "licitacion"
    COMPRA_AGIL = "compra_agil"

    @property
    def label(self) -> str:
        return {
            Source.LICITACION: "Licitación",
            Source.COMPRA_AGIL: "Compra Ágil",
        }[self]


class OpportunityStatus(StrEnum):
    """Estado normalizado de una oportunidad.

    Los códigos originales de cada API se conservan aparte en
    ``Opportunity.source_status``.
    """

    PUBLISHED = "publicada"
    CLOSED = "cerrada"
    DESERTED = "desierta"
    AWARDED = "adjudicada"
    REVOKED = "revocada"
    SUSPENDED = "suspendida"
    CANCELLED = "cancelada"
    PROVIDER_SELECTED = "proveedor_seleccionado"
    UNKNOWN = "desconocido"

    @property
    def label(self) -> str:
        return {
            OpportunityStatus.PUBLISHED: "Publicada",
            OpportunityStatus.CLOSED: "Cerrada",
            OpportunityStatus.DESERTED: "Desierta",
            OpportunityStatus.AWARDED: "Adjudicada",
            OpportunityStatus.REVOKED: "Revocada",
            OpportunityStatus.SUSPENDED: "Suspendida",
            OpportunityStatus.CANCELLED: "Cancelada",
            OpportunityStatus.PROVIDER_SELECTED: "Proveedor seleccionado",
            OpportunityStatus.UNKNOWN: "Desconocido",
        }[self]

    @property
    def is_terminal(self) -> bool:
        return self not in {OpportunityStatus.PUBLISHED, OpportunityStatus.UNKNOWN}


class Viability(StrEnum):
    """Clasificación preliminar de viabilidad."""

    ALTA = "alta"
    MEDIA = "media"
    BAJA = "baja"

    @property
    def label(self) -> str:
        return {
            Viability.ALTA: "Alta",
            Viability.MEDIA: "Media",
            Viability.BAJA: "Baja",
        }[self]


class WorkMode(StrEnum):
    """Modalidad de ejecución detectada en el texto de la oportunidad."""

    REMOTE = "remoto"
    ONSITE = "presencial"
    HYBRID = "mixto"
    UNKNOWN = "desconocido"

    @property
    def label(self) -> str:
        return {
            WorkMode.REMOTE: "Remoto",
            WorkMode.ONSITE: "Presencial",
            WorkMode.HYBRID: "Mixto",
            WorkMode.UNKNOWN: "No verificable",
        }[self]


class Confidence(StrEnum):
    """Confianza en una evaluación, separada de la viabilidad."""

    ALTA = "alta"
    MEDIA = "media"
    BAJA = "baja"


class Category(StrEnum):
    """Categoría detectada dentro del perfil comercial."""

    DESARROLLO_WEB = "desarrollo_web"
    APLICACIONES_WEB = "aplicaciones_web"
    SOFTWARE_A_MEDIDA = "software_a_medida"
    SISTEMAS_GESTION = "sistemas_gestion"
    PLATAFORMAS = "plataformas"
    AUTOMATIZACION = "automatizacion"
    INTEGRACIONES = "integraciones"
    SOPORTE_INFORMATICO = "soporte_informatico"
    HOSTING = "hosting"
    CONSULTORIA_INFORMATICA = "consultoria_informatica"
    UX_UI = "ux_ui"
    OTRA = "otra"

    @property
    def label(self) -> str:
        return {
            Category.DESARROLLO_WEB: "Desarrollo web",
            Category.APLICACIONES_WEB: "Aplicaciones web",
            Category.SOFTWARE_A_MEDIDA: "Software a medida",
            Category.SISTEMAS_GESTION: "Sistemas de gestión",
            Category.PLATAFORMAS: "Plataformas",
            Category.AUTOMATIZACION: "Automatización de procesos",
            Category.INTEGRACIONES: "Integraciones y APIs",
            Category.SOPORTE_INFORMATICO: "Soporte y mantenimiento informático",
            Category.HOSTING: "Hosting y servicios web",
            Category.CONSULTORIA_INFORMATICA: "Consultoría informática",
            Category.UX_UI: "Diseño UX/UI",
            Category.OTRA: "Otra",
        }[self]
