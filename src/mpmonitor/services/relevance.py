"""Filtro determinista de relevancia y modalidad de trabajo."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from mpmonitor.domain.enums import Category, WorkMode
from mpmonitor.domain.models import DetectedCategory, Opportunity

# Términos en su forma legible. La comparación normaliza mayúsculas y acentos.
CATEGORY_TERMS: dict[Category, tuple[str, ...]] = {
    Category.DESARROLLO_WEB: (
        "sitio web",
        "pagina web",
        "portal web",
        "desarrollo web",
        "frontend",
        "wordpress",
    ),
    Category.APLICACIONES_WEB: (
        "aplicacion web",
        "app web",
        "sistema web",
        "aplicacion movil",
        "app movil",
    ),
    Category.SOFTWARE_A_MEDIDA: (
        "software a medida",
        "desarrollo de software",
        "fabrica de software",
        "software",
    ),
    Category.SISTEMAS_GESTION: (
        "sistema de gestion",
        "gestion documental",
        "workflow",
        "expediente",
    ),
    Category.PLATAFORMAS: (
        "plataforma",
        "plataforma digital",
        "plataforma web",
    ),
    Category.AUTOMATIZACION: (
        "automatizacion",
        "automatizacion de procesos",
        "rpa",
        "robotizacion",
    ),
    Category.INTEGRACIONES: (
        "integracion",
        "integracion de sistemas",
        "interoperabilidad",
        "api",
        "apis",
        "webservice",
        "servicio web",
    ),
    Category.SOPORTE_INFORMATICO: (
        "soporte informatico",
        "mantenimiento informatico",
        "soporte tecnico",
        "mesa de ayuda",
        "helpdesk",
    ),
    Category.HOSTING: (
        "hosting",
        "cloud",
        "nube",
        "servidor",
        "certificado ssl",
        "dominio web",
    ),
    Category.CONSULTORIA_INFORMATICA: (
        "consultoria informatica",
        "asesoria informatica",
        "arquitectura de software",
    ),
    Category.UX_UI: (
        "ux",
        "ui",
        "usabilidad",
        "experiencia de usuario",
        "diseno de interfaz",
        "accesibilidad web",
    ),
}

NEGATIVE_TERMS: tuple[str, ...] = (
    "servicio de aseo",
    "aseo industrial",
    "suministro de alimentos",
    "servicio de alimentacion",
    "suministro de medicamentos",
    "farmacos",
    "obra civil",
    "obras civiles",
    "servicio de construccion",
    "combustible",
    "vestuario",
    "catering",
    "jardineria",
    "vigilancia",
    "seguridad privada",
)

REMOTE_TERMS: tuple[str, ...] = (
    "remoto",
    "remota",
    "teletrabajo",
    "trabajo a distancia",
    "en linea",
    "online",
    "virtual",
)

ONSITE_TERMS: tuple[str, ...] = (
    "presencial",
    "visita a terreno",
    "terreno",
    "en dependencias",
    "en oficinas",
    "domicilio del comprador",
    "ejecucion en terreno",
)

WEIGHT_TITLE = 6
WEIGHT_ITEMS = 5
WEIGHT_DESCRIPTION = 5
WEIGHT_ADDITIONAL_CATEGORY = 2
WEIGHT_MAULE = 2
WEIGHT_REMOTE = 2
WEIGHT_NEGATIVE = -3
NEGATIVE_CAP = -6


def normalize_text(value: str) -> str:
    """Minúsculas, sin acentos y con espacios colapsados."""

    decomposed = unicodedata.normalize("NFKD", value)
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()


def _contains(text: str, term: str) -> bool:
    if not term:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])"
    return re.search(pattern, text) is not None


def _items_text(opportunity: Opportunity) -> str:
    chunks: list[str] = []
    raw: dict[str, Any] = opportunity.raw_data
    items = raw.get("Items")
    if isinstance(items, dict):
        listado = items.get("Listado")
        if isinstance(listado, list):
            for item in listado:
                if not isinstance(item, dict):
                    continue
                for key in ("NombreProducto", "Categoria", "Descripcion"):
                    value = item.get(key)
                    if isinstance(value, str):
                        chunks.append(value)
    products = raw.get("productos_solicitados")
    if isinstance(products, list):
        for product in products:
            if not isinstance(product, dict):
                continue
            for key in ("nombre", "descripcion"):
                value = product.get(key)
                if isinstance(value, str):
                    chunks.append(value)
    return normalize_text(" ".join(chunks))


def _work_mode(text: str) -> WorkMode:
    remote = any(_contains(text, normalize_text(term)) for term in REMOTE_TERMS)
    onsite = any(_contains(text, normalize_text(term)) for term in ONSITE_TERMS)
    if "no remoto" in text or "sin teletrabajo" in text:
        remote = False
    if "no presencial" in text:
        onsite = False
    if "mixta" in text or "mixto" in text or "hibrida" in text or "hibrido" in text:
        return WorkMode.HYBRID
    if remote and onsite:
        return WorkMode.HYBRID
    if remote:
        return WorkMode.REMOTE
    if onsite:
        return WorkMode.ONSITE
    return WorkMode.UNKNOWN


def _match_categories(
    title: str,
    description: str,
    items: str,
) -> list[DetectedCategory]:
    matched: list[DetectedCategory] = []
    for category, terms in CATEGORY_TERMS.items():
        hits: list[str] = []
        score = 0
        for term in terms:
            normalized = normalize_text(term)
            if _contains(title, normalized):
                weight = WEIGHT_TITLE
            elif _contains(items, normalized):
                weight = WEIGHT_ITEMS
            elif _contains(description, normalized):
                weight = WEIGHT_DESCRIPTION
            else:
                continue
            hits.append(term)
            score += weight
        if hits:
            matched.append(
                DetectedCategory(
                    category=category,
                    matched_terms=tuple(hits),
                    score=score,
                )
            )
    return matched


@dataclass(frozen=True)
class RelevanceAssessment:
    is_relevant: bool
    score: int
    categories: tuple[DetectedCategory, ...]
    work_mode: WorkMode
    reasons: tuple[str, ...]


class RelevanceFilter:
    """Aplica reglas deterministas de perfil comercial."""

    def __init__(self, min_score: int = 5, maule_region_code: int = 7) -> None:
        if min_score < 1:
            raise ValueError("min_score debe ser positivo")
        self.min_score = min_score
        self.maule_region_code = maule_region_code

    def title_may_match(self, title: str) -> bool:
        """Prefiltro barato para decidir si vale consultar el detalle."""

        normalized = normalize_text(title)
        return any(
            _contains(normalized, normalize_text(term))
            for terms in CATEGORY_TERMS.values()
            for term in terms
        )

    def assess(self, opportunity: Opportunity) -> RelevanceAssessment:
        title = normalize_text(opportunity.title)
        description = normalize_text(opportunity.description or "")
        items = _items_text(opportunity)
        combined = " ".join(part for part in (title, description, items) if part)

        categories = _match_categories(title, description, items)
        work_mode = _work_mode(combined)
        reasons: list[str] = []

        if not categories:
            return RelevanceAssessment(
                is_relevant=False,
                score=0,
                categories=(),
                work_mode=work_mode,
                reasons=("Sin coincidencias con el perfil tecnológico",),
            )

        score = max(category.score for category in categories)
        score += WEIGHT_ADDITIONAL_CATEGORY * (len(categories) - 1)
        reasons.extend(f"{item.category.label}: {item.score}" for item in categories)

        negative_hits: list[str] = []
        for term in NEGATIVE_TERMS:
            if _contains(combined, normalize_text(term)):
                negative_hits.append(term)
        if negative_hits:
            penalty = max(NEGATIVE_CAP, WEIGHT_NEGATIVE * len(negative_hits))
            score += penalty
            reasons.append(f"Términos negativos: {', '.join(negative_hits)}")

        if opportunity.buyer.region_code == self.maule_region_code:
            score += WEIGHT_MAULE
            reasons.append("Región del Maule: prioridad alta")

        if work_mode is WorkMode.REMOTE:
            score += WEIGHT_REMOTE
            reasons.append("Ejecución remota explícita")
        elif work_mode is WorkMode.HYBRID:
            reasons.append("Ejecución mixta detectada")

        score = max(0, min(100, score))
        return RelevanceAssessment(
            is_relevant=score >= self.min_score,
            score=score,
            categories=tuple(categories),
            work_mode=work_mode,
            reasons=tuple(reasons),
        )
