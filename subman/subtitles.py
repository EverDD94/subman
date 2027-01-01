"""Lectura y escritura de subtítulos (SRT y WebVTT)."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

_TIME = r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
_TIMING = re.compile(_TIME + r"\s*-->\s*" + _TIME)


@dataclass(frozen=True)
class Cue:
    start: float  # segundos
    end: float
    text: str

    def shifted(self, start: float, end: float) -> "Cue":
        return replace(self, start=start, end=end)


def _secs(h, m, s, ms) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(enc)
            if enc == "utf-16" and "-->" not in text:
                continue
            return text
        except UnicodeDecodeError:
            pass
    # Los .srt en español suelen venir en cp1252 cuando no son UTF-8.
    return data.decode("cp1252", errors="replace")


def parse(text: str) -> list[Cue]:
    cues: list[Cue] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    for block in blocks:
        lines = block.strip("\n").split("\n")
        for i, line in enumerate(lines):
            m = _TIMING.search(line)
            if m:
                start = _secs(*m.groups()[:4])
                end = _secs(*m.groups()[4:])
                body = "\n".join(lines[i + 1:]).strip()
                if end > start and body:
                    cues.append(Cue(start, end, body))
                break
    cues.sort(key=lambda c: c.start)
    return _join(cues)


def _join(cues: list[Cue]) -> list[Cue]:
    """Une la misma línea cortada en dos seguidas (las transcripciones automáticas parten cada pocos
    segundos): esos arranques de mentira estorban al comparar con la voz."""
    out: list[Cue] = []
    for c in cues:
        if out and out[-1].text == c.text and abs(c.start - out[-1].end) < 0.05:
            out[-1] = out[-1].shifted(out[-1].start, c.end)
        else:
            out.append(c)
    return out


def load(path: str | Path) -> list[Cue]:
    return parse(decode(Path(path).read_bytes()))


def _fmt(t: float) -> str:
    ms = max(0, int(round(t * 1000)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def dumps(cues: list[Cue]) -> str:
    out = []
    for n, c in enumerate(cues, 1):
        out.append(f"{n}\n{_fmt(c.start)} --> {_fmt(c.end)}\n{c.text}\n")
    return "\n".join(out)


def save(cues: list[Cue], path: str | Path) -> None:
    Path(path).write_text(dumps(cues), encoding="utf-8")


_STOPWORDS = {
    "es": {"que", "de", "no", "la", "el", "y", "en", "es", "lo", "por", "un", "una", "qué", "está", "eso",
           "me", "te", "se", "los", "las", "con", "pero", "para", "sí", "bien", "como", "muy", "yo"},
    "en": {"the", "you", "to", "and", "is", "it", "that", "of", "what", "i", "a", "in", "this", "me",
           "my", "your", "are", "for", "on", "be", "have", "do", "don't", "i'm", "it's", "we", "just"},
    "pt": {"que", "de", "não", "o", "a", "e", "é", "um", "uma", "você", "eu", "isso", "com", "para", "está"},
    "fr": {"que", "de", "ne", "pas", "le", "la", "et", "est", "je", "vous", "tu", "les", "un", "une", "c'est"},
}


# Idiomas que se confunden con el español: se reconocen por palabras que el español no usa.
LOOKALIKES = ("ca", "gl", "pt")
_MARKERS = {
    "ca": {"amb", "però", "això", "què", "és", "aquest", "aquesta", "els", "dels", "als", "perquè", "doncs",
           "molt", "més", "jo", "tinc", "vull", "gràcies", "nosaltres", "meva", "teva", "està", "res", "ara"},
    "gl": {"non", "unha", "vostede", "moito", "moi", "teño", "tamén", "ao", "dunha", "nun", "grazas", "hai",
           "agora", "quero", "iso"},
    "pt": {"não", "você", "uma", "isso", "então", "obrigado", "estou", "muito", "ele", "ela", "em", "um", "tudo"},
}
_SPANISH_ONLY = {"pero", "qué", "esto", "porque", "muy", "más", "usted", "tengo", "gracias", "quiero",
                 "nosotros", "nada", "ahora", "los", "las", "yo", "está", "con", "y", "eso"}


def detect_language(cues: list[Cue]) -> str | None:
    """Idioma del texto por palabras frecuentes; None si no está claro."""
    words = re.findall(r"[a-záéíóúüñçãõàèêâôœ']+", " ".join(c.text for c in cues[:400]).lower())
    if len(words) < 50:
        return None
    marks = {lang: sum(w in mk for w in words) for lang, mk in _MARKERS.items()}
    other = max(marks, key=marks.get)
    if marks[other] >= 0.04 * len(words) and marks[other] > sum(w in _SPANISH_ONLY for w in words):
        return other
    scores = {lang: sum(w in sw for w in words) / len(words) for lang, sw in _STOPWORDS.items()}
    best = max(scores, key=scores.get)
    second = sorted(scores.values())[-2]
    return best if scores[best] >= 0.15 and scores[best] >= 1.3 * second else None
