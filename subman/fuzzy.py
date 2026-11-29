"""Búsqueda tolerante a errores: «chldrens of men» encuentra «Children of Men».

Ignora mayúsculas, acentos y apóstrofes, una «s» de más al final de una palabra y una o dos letras
equivocadas. Las mismas reglas que usa la app de Roku (EfTask.bs: fzScore)."""
from __future__ import annotations

import re
import unicodedata


def norm(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"['’`´]", "", s)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _stem(t: str) -> str:
    return t[:-1] if len(t) > 3 and t.endswith("s") else t


def _lev(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j - 1] + (ca != cb), prev[j] + 1, cur[j - 1] + 1))
        prev = cur
    return prev[-1]


def _allowed(n: int) -> int:
    return 0 if n <= 3 else 1 if n <= 6 else 2


def score(query: str, title: str) -> float:
    """0 = no se parece; cuanto más alto, más cerca. ``query`` y ``title`` ya normalizados."""
    if not title or not query:
        return 0
    qc, tc = query.replace(" ", ""), title.replace(" ", "")
    if qc == tc:
        return 3
    if len(qc) >= 3 and qc in tc:
        return 2
    qt, tt = [_stem(t) for t in query.split()], [_stem(t) for t in title.split()]
    matched = cost = 0
    for a in qt:
        best = 99
        for b in tt:
            if a == b or (len(a) >= 3 and b.startswith(a)):
                d = 0
            elif abs(len(a) - len(b)) > 2:
                d = 99
            else:
                d = _lev(a, b)
            best = min(best, d)
        if best <= _allowed(len(a)):
            matched += 1
            cost += best
    ratio = matched / len(qt)
    if ratio >= 0.75:
        return ratio - cost * 0.05
    if len(qc) >= 4 and abs(len(qc) - len(tc)) <= 3:
        d = _lev(qc, tc)
        if d <= _allowed(len(qc)):
            return 1 - d * 0.1
    return 0


def best(query: str, names: list[str]) -> float:
    q = norm(query)
    return max((score(q, norm(n)) for n in names if n), default=0)


def variants(query: str) -> list[str]:
    """Otras búsquedas para TheMovieDB cuando la exacta no da nada: sin apóstrofes ni «s» de más,
    y dejando fuera cada vez una palabra (la que esté mal escrita)."""
    q = norm(query)
    words = q.split()
    out = [q, " ".join(_stem(w) for w in words)]
    if len(words) >= 2:
        out += [" ".join(words[:i] + words[i + 1:]) for i in range(len(words))]
    seen, res = {norm(query)} if norm(query) == query.strip().lower() else set(), []
    for v in out:
        if v and v not in seen and len(v) >= 2:
            seen.add(v)
            res.append(v)
    return res[:5]
