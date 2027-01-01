from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..library import Media


_TWO_TITLES = re.compile(r"^(.*?[^\s(])\s*\(([^()]{4,})\)$")


def titles(title: str) -> list[str]:
    """«Fight or Flight (Sicarios en el aire)» -> los dos títulos por separado: juntos no los
    reconoce ningún proveedor. Lo corto entre paréntesis («(US)») y los años no son otro título."""
    m = _TWO_TITLES.match(title.strip())
    if not m or m.group(2).strip().isdigit():
        return [title]
    return [m.group(1), m.group(2).strip()]


@dataclass
class Candidate:
    provider: str
    id: str                  # identificador para descargar
    lang: str
    release: str = ""
    hash_match: bool = False  # el proveedor dice que es para este archivo exacto
    downloads: int = 0
    trusted: bool = False
    machine_translated: bool = False
    hearing_impaired: bool = False
    fps: float | None = None
    extra: dict = field(default_factory=dict)

    def rank(self) -> tuple:
        """Orden de preferencia antes de sincronizar (después manda la verificación)."""
        return (self.hash_match, not self.machine_translated, self.trusted,
                not self.hearing_impaired, self.downloads)


class QuotaExceeded(Exception):
    """Se acabaron las descargas de hoy: no seguir pidiendo hasta mañana."""


class Provider(ABC):
    name: str

    @abstractmethod
    def search(self, media: Media, languages: list[str]) -> list[Candidate]: ...

    @abstractmethod
    def download(self, candidate: Candidate) -> bytes: ...
