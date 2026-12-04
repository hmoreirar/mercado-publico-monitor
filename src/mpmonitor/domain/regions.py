"""Regiones de Chile y normalización de nombres provenientes de APIs."""

from __future__ import annotations

import re
import unicodedata
from enum import IntEnum


class Region(IntEnum):
    """Códigos de región usados por Mercado Público."""

    TARAPACA = 1
    ANTOFAGASTA = 2
    ATACAMA = 3
    COQUIMBO = 4
    VALPARAISO = 5
    OHIGGINS = 6
    MAULE = 7
    BIOBIO = 8
    ARAUCANIA = 9
    LOS_LAGOS = 10
    AYSEN = 11
    MAGALLANES = 12
    METROPOLITANA = 13
    LOS_RIOS = 14
    ARICA_PARINACOTA = 15
    NUBLE = 16

    @classmethod
    def from_code(cls, code: int) -> Region | None:
        try:
            return cls(code)
        except ValueError:
            return None

    @property
    def label(self) -> str:
        return REGION_LABELS[self]


REGION_LABELS: dict[Region, str] = {
    Region.TARAPACA: "Región de Tarapacá",
    Region.ANTOFAGASTA: "Región de Antofagasta",
    Region.ATACAMA: "Región de Atacama",
    Region.COQUIMBO: "Región de Coquimbo",
    Region.VALPARAISO: "Región de Valparaíso",
    Region.OHIGGINS: "Región del Libertador General Bernardo O'Higgins",
    Region.MAULE: "Región del Maule",
    Region.BIOBIO: "Región del Biobío",
    Region.ARAUCANIA: "Región de La Araucanía",
    Region.LOS_LAGOS: "Región de Los Lagos",
    Region.AYSEN: "Región de Aysén del General Carlos Ibáñez del Campo",
    Region.MAGALLANES: "Región de Magallanes y de la Antártica Chilena",
    Region.METROPOLITANA: "Región Metropolitana de Santiago",
    Region.LOS_RIOS: "Región de Los Ríos",
    Region.ARICA_PARINACOTA: "Región de Arica y Parinacota",
    Region.NUBLE: "Región de Ñuble",
}


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()


_SHORT_NAMES: dict[Region, tuple[str, ...]] = {
    Region.TARAPACA: ("tarapaca",),
    Region.ANTOFAGASTA: ("antofagasta",),
    Region.ATACAMA: ("atacama",),
    Region.COQUIMBO: ("coquimbo",),
    Region.VALPARAISO: ("valparaiso",),
    Region.OHIGGINS: ("ohiggins", "libertador general bernardo o higgins"),
    Region.MAULE: ("maule",),
    Region.BIOBIO: ("biobio", "bio bio"),
    Region.ARAUCANIA: ("araucania", "la araucania"),
    Region.LOS_LAGOS: ("los lagos",),
    Region.AYSEN: ("aysen", "aisen", "general carlos ibanez del campo"),
    Region.MAGALLANES: ("magallanes", "magallanes y antartica chilena"),
    Region.METROPOLITANA: ("metropolitana", "metropolitana de santiago", "rm", "santiago"),
    Region.LOS_RIOS: ("los rios",),
    Region.ARICA_PARINACOTA: ("arica", "arica y parinacota"),
    Region.NUBLE: ("nuble",),
}

_ROMAN_NUMERALS: dict[str, Region] = {
    "i": Region.TARAPACA,
    "ii": Region.ANTOFAGASTA,
    "iii": Region.ATACAMA,
    "iv": Region.COQUIMBO,
    "v": Region.VALPARAISO,
    "vi": Region.OHIGGINS,
    "vii": Region.MAULE,
    "viii": Region.BIOBIO,
    "ix": Region.ARAUCANIA,
    "x": Region.LOS_LAGOS,
    "xi": Region.AYSEN,
    "xii": Region.MAGALLANES,
    "xiii": Region.METROPOLITANA,
    "xiv": Region.LOS_RIOS,
    "xv": Region.ARICA_PARINACOTA,
    "xvi": Region.NUBLE,
}


def _build_aliases() -> dict[str, Region]:
    aliases: dict[str, Region] = {}
    for region, label in REGION_LABELS.items():
        aliases[_normalize(label)] = region
        aliases[str(int(region))] = region
        for name in _SHORT_NAMES[region]:
            aliases[_normalize(name)] = region
    for roman, region in _ROMAN_NUMERALS.items():
        aliases[roman] = region
        aliases[f"region {roman}"] = region
    return aliases


_REGION_ALIASES = _build_aliases()


def normalize_region(value: str | int | None) -> Region | None:
    """Convierte un código, nombre o alias de región a ``Region``.

    Devuelve ``None`` cuando el valor no es reconocible. No adivina regiones a
    partir de textos ambiguos.
    """

    if value is None:
        return None
    if isinstance(value, int):
        return Region.from_code(value)
    text = value.strip()
    if not text:
        return None
    if text.isdigit():
        return Region.from_code(int(text))
    return _REGION_ALIASES.get(_normalize(text))


def region_name(code: int | None) -> str | None:
    """Nombre oficial de una región o ``None`` si el código no existe."""

    if code is None:
        return None
    region = Region.from_code(code)
    return region.label if region is not None else None
