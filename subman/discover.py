"""Descubrir: novedades, clásicos y recomendaciones de TheMovieDB, con tus calificaciones.

Calificaciones: 2 = me encanta, 1 = me gusta, -1 = no me gusta, 0 = no la he visto (sólo para no volver
a preguntarla en «Mis gustos»). «La tengo» se sabe sola mirando la
biblioteca (carpetas con ``[tmdbid-N]``, Jellyfin, o el mismo título y año), y se puede corregir a mano.
«Para ti» junta las recomendaciones de TheMovieDB de lo que te encanta (cuenta doble) y te gusta,
sube los géneros que te gustan, baja los que no, y quita lo que ya tienes o ya calificaste.

Además aprende de tus calificaciones (``learned``): cada «me encanta», «me gusta» o «no me gusta»
suma o resta a sus géneros, a su década, a películas o series y a su reparto y dirección. Esos pesos
ordenan «Para ti», «Mis gustos» y «Estrenos», y la gente que aparece en varias que te gustan trae
más títulos suyos.
"""
from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
import unicodedata
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date, timedelta

import requests

from . import jellyfin
from .library import Library
from .tmdb import TMDb

log = logging.getLogger(__name__)

_EN = {"the", "and", "of", "to", "a", "his", "her", "is", "with", "when", "their", "who", "but", "as", "he", "she", "an"}
_ES = {"el", "la", "los", "las", "de", "y", "que", "en", "un", "una", "su", "con", "por", "del", "se"}


def _looks_english(text: str) -> bool:
    words = [w.strip(".,;:!?«»\"'()").lower() for w in text.split()]
    en, es = sum(w in _EN for w in words), sum(w in _ES for w in words)
    return en >= 3 and en > 2 * es
IMG = "https://image.tmdb.org/t/p/w342"
BACKDROP = "https://image.tmdb.org/t/p/w780"
KINDS = ("movie", "tv")
# plataformas de streaming en España (ids de proveedor de TheMovieDB; «|» = cualquiera de ellos)
PLATFORMS = {
    "netflix": {"name": "Netflix", "ids": "8"},
    "prime": {"name": "Prime Video", "ids": "119"},
    "disney": {"name": "Disney+", "ids": "337"},
    "hbo": {"name": "HBO Max", "ids": "1899|384"},
    "apple": {"name": "Apple TV", "ids": "350"},
    "movistar": {"name": "Movistar Plus+", "ids": "149"},
    "skyshowtime": {"name": "SkyShowtime", "ids": "1773"},
    "filmin": {"name": "Filmin", "ids": "63"},
    "paramount": {"name": "Paramount+", "ids": "531"},
    "crunchyroll": {"name": "Crunchyroll", "ids": "283"},
    "rakuten": {"name": "Rakuten TV", "ids": "35"},
    # no están en España: se mira su catálogo de EE. UU.
    "peacock": {"name": "Peacock", "ids": "386|387", "region": "US"},
    "hulu": {"name": "Hulu", "ids": "15", "region": "US"},
    "starz": {"name": "Starz", "ids": "43", "region": "US"},
    "vix": {"name": "ViX", "ids": "457", "region": "US"},
    "amc": {"name": "AMC+", "ids": "526", "region": "US"},
    "mgm": {"name": "MGM+", "ids": "34", "region": "US"},
    "tubi": {"name": "Tubi", "ids": "73", "region": "US"},
}
_TMDBID = re.compile(r"\[tmdbid-(\d+)\]", re.I)

SCHEMA = """
CREATE TABLE IF NOT EXISTS discover (
    kind TEXT NOT NULL,            -- movie | tv
    tmdb INTEGER NOT NULL,
    rating INTEGER,                -- 2 me encanta | 1 me gusta | -1 no me gusta | 0 no la he visto | NULL
    have INTEGER,                  -- 1 la tengo | 0 no la tengo (a mano) | NULL = lo que diga la biblioteca
    info TEXT,                     -- JSON con título, año, póster... (para enseñarla sin preguntar otra vez)
    updated REAL,
    PRIMARY KEY (kind, tmdb)
);
CREATE TABLE IF NOT EXISTS credits (  -- reparto principal y dirección de lo calificado (no cambia)
    kind TEXT NOT NULL,
    tmdb INTEGER NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (kind, tmdb)
);
CREATE TABLE IF NOT EXISTS rate_asked (  -- títulos ya calificados desde la tele: «¿Qué te pareció?» no vuelve
    kind TEXT NOT NULL,
    tmdb INTEGER NOT NULL,
    PRIMARY KEY (kind, tmdb)
);
CREATE TABLE IF NOT EXISTS taste (  -- respuestas de «Mis gustos» (una sola fila)
    id INTEGER PRIMARY KEY CHECK (id = 1),
    data TEXT NOT NULL
);
"""
PROFILE = {"done": False, "genres": {}, "people": [], "people_no": [], "people_seen": [], "kinds": "both", "era": "all"}
PROFILE_IMG = "https://image.tmdb.org/t/p/w185"
TV_ALIAS = {10759: (28, 12), 10765: (878, 14), 10768: (10752,)}  # géneros de series con nombre en inglés
TV_SKIP = {10763, 10767}  # noticias y programas de entrevistas
RW = {2: 2.0, 1: 1.0, -1: -2.0}  # lo que pesa cada calificación al aprender (un «no me gusta» pesa como un «me encanta»)
CAST_FETCH = 40  # repartos nuevos que se piden a TheMovieDB cada vez (el resto, en la siguiente)


def _gids(ids) -> list[int]:
    """Géneros de película y de serie en la misma escala (Acción y aventura de series = Acción + Aventura)."""
    out = []
    for x in ids or []:
        for y in TV_ALIAS.get(int(x), (int(x),)):
            if y not in TV_SKIP and y not in out:
                out.append(y)
    return out


def _decade(year) -> int | None:
    return int(year) // 10 * 10 if year else None


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"^(the|el|la|los|las)\s+", "", s.strip())
    return re.sub(r"[^a-z0-9]+", "", s)


def card(kind: str, d: dict, genres: dict) -> dict:
    """Un resultado de TheMovieDB (película o serie) en el formato de la web."""
    when = d.get("release_date") if kind == "movie" else d.get("first_air_date")
    return {"kind": kind, "tmdb": int(d["id"]),
            "title": d.get("title") or d.get("name") or "",
            "original": d.get("original_title") or d.get("original_name") or "",
            "year": int(when[:4]) if when else None, "date": when or "",
            "poster": IMG + d["poster_path"] if d.get("poster_path") else "",
            "backdrop": BACKDROP + d["backdrop_path"] if d.get("backdrop_path") else "",
            "overview": d.get("overview") or "",
            "genres": [genres.get(g, "") for g in d.get("genre_ids") or [] if genres.get(g)],
            "genre_ids": d.get("genre_ids") or [],
            "vote": round(d.get("vote_average") or 0, 1)}


class Discover:
    def __init__(self, lib: Library, cfg: dict):
        self.lib = lib
        self.cfg = cfg
        self.db = lib.db
        self.db.executescript(SCHEMA)
        t = cfg.get("tmdb", {})
        self.language = t.get("language") or "es-MX"
        self.api = TMDb(t["api_key"], self.language)

    # --- lo que guarda el usuario -----------------------------------------------------
    def marks(self) -> dict[tuple[str, int], dict]:
        out = {}
        for r in self.db.execute("SELECT kind, tmdb, rating, have, info FROM discover"):
            out[(r["kind"], r["tmdb"])] = {"rating": r["rating"], "have": r["have"],
                                           "info": json.loads(r["info"] or "{}")}
        return out

    def rate_asked(self, kind: str, tmdb: int) -> bool:
        """¿Ya respondió alguna vez «¿Qué te pareció?» (aunque quitara la calificación)?"""
        return self.db.execute("SELECT 1 FROM rate_asked WHERE kind=? AND tmdb=?", (kind, int(tmdb))).fetchone() is not None

    def set_rate_asked(self, kind: str, tmdb: int) -> None:
        self.db.execute("INSERT OR IGNORE INTO rate_asked (kind, tmdb) VALUES (?,?)", (kind, int(tmdb)))
        self.db.commit()

    def mark(self, item: dict, rating=..., have=...) -> None:
        """Guarda la calificación y/o «la tengo» (``None`` la quita; ``...`` la deja como está)."""
        kind, tid = item["kind"], int(item["tmdb"])
        if kind not in KINDS:
            raise ValueError("tipo desconocido")
        row = self.db.execute("SELECT rating, have FROM discover WHERE kind=? AND tmdb=?", (kind, tid)).fetchone()
        r = row["rating"] if row else None
        h = row["have"] if row else None
        if rating is not ...:
            if rating not in (None, 2, 1, 0, -1):
                raise ValueError("calificación no válida")
            r = rating
        if have is not ...:
            h = None if have is None else int(bool(have))
        info = {k: item.get(k) for k in ("title", "original", "year", "date", "poster", "backdrop", "overview", "genres",
                                         "genre_ids", "vote")}
        if r is None and h is None:
            self.db.execute("DELETE FROM discover WHERE kind=? AND tmdb=?", (kind, tid))
        else:
            self.db.execute(
                """INSERT INTO discover (kind, tmdb, rating, have, info, updated) VALUES (?,?,?,?,?,?)
                   ON CONFLICT(kind, tmdb) DO UPDATE SET rating=excluded.rating, have=excluded.have,
                     info=CASE WHEN excluded.info IS NOT NULL AND excluded.info != '{}' THEN excluded.info
                          ELSE discover.info END, updated=excluded.updated""",
                (kind, tid, r, h, json.dumps(info, ensure_ascii=False) if item.get("title") else None, time.time()))
        self.db.commit()

    # --- lo que ya hay en la biblioteca ------------------------------------------------
    _owned: dict = {}

    _jf: dict = {}  # (url, clave) → lo último que dijo Jellyfin
    _jf_jobs: dict = {}  # (url, clave) → pregunta en marcha (una sola a la vez)
    _jf_lock = threading.Lock()

    @staticmethod
    def _jellyfin_ask(url: str, key: str) -> dict:
        out = {"movies": [], "series": [], "at": time.time()}
        for what, fn in (("movies", jellyfin.movies), ("series", jellyfin.series)):
            try:
                out[what] = fn(url, key)
            except Exception as e:
                log.info("descubrir: Jellyfin no respondió (%s); se mira sólo la carpeta", e)
        return out

    def _jellyfin_owned(self, wait: float | None) -> dict | None:
        """Lo que hay en Jellyfin (se recuerda 5 minutos). Con ``wait`` no se le espera más que eso: se usa
        lo último que dijo (o nada) mientras la pregunta sigue por detrás."""
        jf = self.cfg.get("jellyfin", {})
        if not (jf.get("url") and jf.get("api_key")):
            return None
        key = (jf["url"], jf["api_key"])
        with Discover._jf_lock:
            old = Discover._jf.get(key)
            if old and time.time() - old["at"] < 300:
                return old
            job = Discover._jf_jobs.get(key)
            if not job:
                job = Discover._jf_jobs[key] = Future()

                def run():
                    try:
                        res = self._jellyfin_ask(*key)
                        Discover._jf[key] = res
                        job.set_result(res)
                    except BaseException as e:
                        job.set_exception(e)
                    finally:
                        Discover._jf_jobs.pop(key, None)
                threading.Thread(target=run, daemon=True).start()
        if wait is not None and old:
            return old
        try:
            return job.result(wait)
        except FutureTimeout:
            return None

    def owned_index(self, wait: float | None = None) -> dict:
        """Qué hay en la biblioteca: números de TheMovieDB conocidos y títulos (normalizados).
        Con ``wait`` (segundos) no se queda esperando a un Jellyfin lento."""
        hit = Discover._owned.get("idx")
        if hit and time.time() - hit[0] < 300:  # se recuerda unos minutos
            return hit[1]
        ids = {"movie": set(), "tv": set()}
        movies: dict[str, set] = {}
        series: set[str] = set()
        for r in self.db.execute("SELECT path, kind, title, year FROM media"):
            if r["kind"] == "movie":
                m = _TMDBID.search(r["path"])
                if m:
                    ids["movie"].add(int(m.group(1)))
                movies.setdefault(_norm(r["title"]), set()).add(r["year"])
            else:
                series.add(_norm(r["title"]))
                m = _TMDBID.search(r["path"])  # «12 12 12 (2026) [tmdbid-254630]»: por número, que el título con cifras falla
                if m:
                    ids["tv"].add(int(m.group(1)))
        jf = self._jellyfin_owned(wait)
        for it in jf["movies"] if jf else []:
            if it.get("tmdb") and str(it["tmdb"]).isdigit():
                ids["movie"].add(int(it["tmdb"]))
        seasons: dict = {}  # número de TheMovieDB o nombre normalizado → (temporada, capítulo) más alto en la biblioteca
        for r in self.db.execute("SELECT title, season, MAX(episode) e FROM media WHERE kind='episode' AND season > 0 "
                                 "GROUP BY title, season"):
            n = _norm(r["title"])
            seasons[n] = max(seasons.get(n, (0, 0)), (r["season"], r["e"] or 0))
        for it in jf["series"] if jf else []:
            names = {_norm(it["name"]), _norm(it.get("original", ""))} - {""}
            series |= names
            for n in names:
                seasons[n] = max(seasons.get(n, (0, 0)), it["season"])
            if it.get("tmdb") and str(it["tmdb"]).isdigit():
                ids["tv"].add(int(it["tmdb"]))
                seasons[int(it["tmdb"])] = max(seasons.get(int(it["tmdb"]), (0, 0)), it["season"])
        idx = {"ids": ids, "movies": movies, "series": series, "seasons": seasons}
        # sin Jellyfin a tiempo (o con lo viejo) no se guarda: la próxima vez se mira otra vez
        url = self.cfg.get("jellyfin", {})
        if not (url.get("url") and url.get("api_key")) or (jf and time.time() - jf["at"] < 300):
            Discover._owned["idx"] = (time.time(), idx)
        return idx

    @staticmethod
    def in_library(c: dict, idx: dict) -> bool:
        if c["tmdb"] in idx["ids"][c["kind"]]:
            return True
        names = {_norm(c["title"]), _norm(c.get("original", ""))} - {""}
        if c["kind"] == "tv":
            return bool(names & idx["series"])
        for n in names:
            years = idx["movies"].get(n)
            if years and (c["year"] is None or None in years or any(abs(y - c["year"]) <= 1 for y in years if y)):
                return True
        return False

    _tr_done: dict = {}  # sinopsis traducidas por detrás, aún sin guardar en la base
    _tr_busy: set = set()

    def _spanish_overviews(self, cards: list[dict], wait: bool = True) -> None:
        """Las sinopsis que TheMovieDB sólo tiene en inglés se traducen al español con Gemini (una vez:
        quedan guardadas). Sin clave de Gemini se quedan en inglés. Con ``wait=False`` no se espera a
        Gemini: se traduce por detrás y sale en español la próxima vez."""
        en = [c for c in cards if c.get("overview") and (c.get("overview_lang") == "en" or _looks_english(c["overview"]))]
        if not en:
            return
        self.db.execute("CREATE TABLE IF NOT EXISTS overview_es (src TEXT PRIMARY KEY, es TEXT)")
        todo = []
        for c in en:
            r = self.db.execute("SELECT es FROM overview_es WHERE src=?", (c["overview"],)).fetchone()
            es = r[0] if r else Discover._tr_done.get(c["overview"])
            if es:
                if not r:
                    self.db.execute("INSERT OR REPLACE INTO overview_es (src, es) VALUES (?, ?)", (c["overview"], es))
                c["overview"], c["overview_lang"] = es, "es"
            else:
                todo.append(c)
        self.db.commit()
        key = (self.cfg.get("gemini") or {}).get("api_key")
        if not todo or not key:
            return
        todo = todo[:30]
        if not wait:
            texts = [c["overview"] for c in todo if c["overview"] not in Discover._tr_busy]
            if texts:
                Discover._tr_busy.update(texts)

                def run():
                    try:
                        Discover._tr_done.update(self._translate(key, texts))
                    finally:
                        Discover._tr_busy.difference_update(texts)
                threading.Thread(target=run, daemon=True).start()
            return
        out = self._translate(key, [c["overview"] for c in todo])
        for c in todo:
            es = out.get(c["overview"])
            if es:
                self.db.execute("INSERT OR REPLACE INTO overview_es (src, es) VALUES (?, ?)", (c["overview"], es))
                c["overview"], c["overview_lang"] = es, "es"
        self.db.commit()

    @staticmethod
    def _translate(key: str, texts: list[str]) -> dict[str, str]:
        from . import gemini
        try:
            prompt = ("Traduce al español latinoamericano estas sinopsis de películas y series, con naturalidad. "
                      "Responde sólo con un JSON: una lista de textos en el mismo orden.\n\n"
                      + json.dumps(texts, ensure_ascii=False))
            out = gemini.Gemini(key, timeout=40).ask(prompt)
            out = json.loads(out[out.index("["):out.rindex("]") + 1])
        except Exception as e:
            log.info("sinopsis en español: %s", e)
            return {}
        return {src: t.strip() for src, t in zip(texts, out) if isinstance(t, str) and t.strip()}

    def _decorate(self, cards: list[dict], idx: dict, marks: dict, wait: bool = True) -> list[dict]:
        try:
            self._spanish_overviews(cards, wait)
        except Exception as e:
            log.info("sinopsis en español: %s", e)
        for c in cards:
            mk = marks.get((c["kind"], c["tmdb"]), {})
            c["rating"] = mk.get("rating")
            c["auto_have"] = self.in_library(c, idx)
            c["have"] = bool(mk["have"]) if mk.get("have") is not None else c["auto_have"]
            c["have_manual"] = mk.get("have") is not None
        return cards

    # --- TheMovieDB --------------------------------------------------------------------
    _genres: dict = {}

    def genres(self) -> dict[int, str]:
        if self.language not in Discover._genres:
            g = {}
            for kind in KINDS:
                for x in self.api._get(f"/genre/{kind}/list").get("genres", []):
                    g[x["id"]] = x["name"]
            Discover._genres[self.language] = g
        return Discover._genres[self.language]

    def news(self, page: int = 1) -> list[dict]:
        today = date.today()
        movies = self._page("movie", "/discover/movie", page, sort_by="popularity.desc", include_adult="false",
                            **{"primary_release_date.gte": (today - timedelta(days=60)).isoformat(),
                               "primary_release_date.lte": (today + timedelta(days=30)).isoformat()})
        series = self._page("tv", "/discover/tv", page, sort_by="popularity.desc", include_adult="false",
                            **{"first_air_date.gte": (today - timedelta(days=90)).isoformat(),
                               "first_air_date.lte": (today + timedelta(days=30)).isoformat()})
        return _mix(movies, series)

    def classics(self, page: int = 1) -> list[dict]:
        trending = self._page("movie", "/trending/movie/week", page) + self._page("tv", "/trending/tv/week", page)
        best = self._page("movie", "/movie/top_rated", page) + self._page("tv", "/tv/top_rated", page)
        return _mix(trending, best)

    def _page(self, kind: str, path: str, page: int, **params) -> list[dict]:
        res = self.api._get(path, page=page, **params)
        return [card(kind, d, self.genres()) for d in res.get("results", []) if d.get("id")]

    _recs: dict = {}

    def _recommendations(self, kind: str, tid: int) -> list[dict]:
        key = (self.language, kind, tid)
        hit = Discover._recs.get(key)
        if not hit or time.time() - hit[0] > 24 * 3600:
            try:
                hit = (time.time(), self._page(kind, f"/{kind}/{tid}/recommendations", 1))
            except Exception as e:
                log.info("descubrir: sin recomendaciones para %s %s (%s)", kind, tid, e)
                hit = (time.time(), [])
            Discover._recs[key] = hit
        return [dict(c) for c in hit[1]]

    # --- lo que se aprende de tus calificaciones ---------------------------------------
    def _cast(self, kind: str, tid: int, fetch: bool = True) -> list[dict] | None:
        """Reparto principal y dirección de un título (se guarda en la base: no cambia)."""
        row = self.db.execute("SELECT data FROM credits WHERE kind=? AND tmdb=?", (kind, tid)).fetchone()
        if row:
            return json.loads(row["data"])
        if not fetch:
            return None
        try:
            d = self.api._get(f"/{kind}/{tid}/credits")
        except Exception as e:
            log.info("descubrir: sin reparto de %s %s (%s)", kind, tid, e)
            return None
        people = [{"id": x["id"], "name": x.get("name", "")} for x in (d.get("cast") or [])[:6] if x.get("id")]
        people += [{"id": x["id"], "name": x.get("name", "")} for x in d.get("crew") or []
                   if x.get("job") == "Director" and x.get("id")][:2]
        self.db.execute("INSERT OR REPLACE INTO credits (kind, tmdb, data) VALUES (?,?,?)",
                        (kind, tid, json.dumps(people, ensure_ascii=False)))
        self.db.commit()
        return people

    def learned(self, marks: dict | None = None, fetch: int = CAST_FETCH) -> dict:
        """Pesos aprendidos de tus calificaciones: géneros, décadas, películas/series y gente.

        Cada peso es la suma de lo que valen sus calificaciones dividida entre (cuántas + 2): con una sola
        no se fía mucho, y cuantas más coinciden, más pesa. La gente cuenta a partir de dos títulos.
        """
        marks = self.marks() if marks is None else marks
        rated = {k: v for k, v in marks.items() if v["rating"] in RW}
        acc: dict[str, dict] = {"genres": {}, "decades": {}, "kinds": {}, "people": {}}
        names: dict[int, str] = {}
        budget = fetch

        def add(table, key, w):
            s = acc[table].setdefault(key, [0.0, 0])
            s[0] += w
            s[1] += 1
        for (kind, tid), v in rated.items():
            w, info = RW[v["rating"]], v["info"]
            for g in _gids(info.get("genre_ids")):
                add("genres", g, w)
            if _decade(info.get("year")):
                add("decades", _decade(info.get("year")), w)
            add("kinds", kind, w)
            cast = self._cast(kind, tid, fetch=False)
            if cast is None and budget > 0:  # sin guardar todavía: se pide (unas pocas cada vez)
                budget -= 1
                cast = self._cast(kind, tid)
            if cast is None:
                continue
            for p in cast:
                add("people", p["id"], w)
                names[p["id"]] = p["name"]
        # la época se fía mucho menos: si te salen sobre todo viejas, que te gusten no quiere decir que prefieras lo viejo
        out = {k: {key: s / (n + (8 if k == "decades" else 2)) for key, (s, n) in t.items()}
               for k, t in acc.items() if k != "people"}
        out["people"] = sorted(({"id": pid, "name": names.get(pid, ""), "w": s / (n + 2), "n": n}
                                for pid, (s, n) in acc["people"].items() if n >= 2), key=lambda p: -abs(p["w"]))
        out["count"] = len(rated)
        return out

    @staticmethod
    def affinity(c: dict, L: dict) -> float:
        """Cuánto encaja un título con lo aprendido (0 = nada que decir; negativo = no es lo tuyo)."""
        gs = [L["genres"].get(g, 0.0) for g in _gids(c.get("genre_ids"))]
        a = sum(gs) / len(gs) if gs else 0.0
        if gs and min(gs) < 0:
            a += 0.5 * min(gs)  # un género que no te gusta pesa más que uno indiferente
        if _decade(c.get("year")):
            a += 0.15 * L["decades"].get(_decade(c.get("year")), 0.0)
        if (c.get("year") or 0) >= date.today().year - 5:
            a += 0.15  # lo reciente, un empujoncito
        a += 0.3 * L["kinds"].get(c.get("kind"), 0.0)
        return a

    def _with_learned(self, prof: dict, L: dict) -> dict:
        """«Mis gustos» completado con lo aprendido (lo que marcaste a mano manda)."""
        prof = {**prof, "genres": dict(prof["genres"])}
        for g, w in L["genres"].items():
            if str(g) not in prof["genres"] and abs(w) >= 0.6:
                prof["genres"][str(g)] = 1 if w > 0 else -1
        return prof

    def learned_summary(self) -> dict:
        """Lo aprendido, en palabras, para enseñarlo en «Mis gustos»."""
        L = self.learned()
        names = self.genres()
        g = sorted(L["genres"].items(), key=lambda kv: -kv[1])
        dec = sorted(((d, w) for d, w in L["decades"].items() if w >= 0.5), key=lambda kv: -kv[1])[:3]
        label = lambda d: f"años {d}" if d >= 2000 else f"años {d % 100:02d}"
        kinds = L["kinds"]
        dec_n: dict[int, int] = {}
        dec_r: dict[int, int] = {}
        kind_n = {k: 0 for k in KINDS}
        for (kind, _), v in self.marks().items():  # para las gráficas: lo que te gusta, por década y tipo
            if v["rating"] in RW and _decade(v["info"].get("year")):
                dec_r[_decade(v["info"].get("year"))] = dec_r.get(_decade(v["info"].get("year")), 0) + 1
            if (v["rating"] or 0) > 0:
                kind_n[kind] = kind_n.get(kind, 0) + 1
                if _decade(v["info"].get("year")):
                    dec_n[_decade(v["info"].get("year"))] = dec_n.get(_decade(v["info"].get("year")), 0) + 1
        return {"count": L["count"],
                "genre_w": {str(k): round(w, 2) for k, w in L["genres"].items()},
                "decade_n": [{"label": f"{d}" if d >= 2000 else f"{d % 100:02d}", "n": n, "of": dec_r.get(d, n)}
                             for d, n in sorted(dec_n.items()) if d >= 1950],
                "kind_n": kind_n,
                "likes": [names[k] for k, w in g if w >= 0.5 and k in names][:6],
                "dislikes": [names[k] for k, w in reversed(g) if w <= -0.5 and k in names][:6],
                "decades": [label(d) for d, _ in dec],
                "kind": ("series" if kinds.get("tv", 0) > kinds.get("movie", 0) + 0.4 else
                         "películas" if kinds.get("movie", 0) > kinds.get("tv", 0) + 0.4 else ""),
                "people": [p["name"] for p in L["people"] if p["w"] >= 0.5][:8],
                "people_no": [p["name"] for p in L["people"] if p["w"] <= -0.5][:6]}

    _watched: dict = {}

    def watched(self) -> list[dict]:
        """Lo que has visto en Jellyfin (se guarda 1 hora). Vacío si no hay Jellyfin."""
        jf = self.cfg.get("jellyfin", {})
        if not (jf.get("url") and jf.get("api_key")):
            return []
        hit = Discover._watched.get(jf["url"])
        if not hit or time.time() - hit[0] > 3600:
            try:
                hit = (time.time(), jellyfin.watched(jf["url"], jf["api_key"]))
            except Exception as e:
                log.info("descubrir: sin historial de Jellyfin (%s)", e)
                hit = (time.time(), (hit or (0, []))[1])
            Discover._watched[jf["url"]] = hit
        return hit[1]

    def for_you(self, limit: int = 60) -> list[dict]:
        marks = self.marks()
        prof = self.profile()
        liked = sorted(((k, v) for k, v in marks.items() if (v["rating"] or 0) > 0),
                       key=lambda kv: -kv[1]["rating"])[:40]
        # lo que ves en Jellyfin cuenta como un «me gusta» (lo más reciente, más); lo que calificaste manda
        seen = []
        for i, w in enumerate(self.watched()):
            k = (w["kind"], w["tmdb"])
            if k in marks and marks[k]["rating"] is not None:
                continue
            if w["kind"] == "tv" and w["n"] < 3:
                continue  # un par de capítulos no dice que te guste
            seen.append((k, 1.2 - 0.6 * min(len(seen), 30) / 30))
            if len(seen) >= 30:
                break
        if not liked and not seen and not prof["done"]:
            return []
        L = self.learned(marks)
        taste: dict[int, float] = {int(g): 3 * v for g, v in prof["genres"].items()}  # lo que marcaste a mano
        score: dict[tuple, float] = {}
        cards: dict[tuple, dict] = {}
        why: dict[tuple, list] = {}
        for c, reason in self._seed(self._with_learned(prof, L)):  # «Mis gustos» + lo aprendido
            k = (c["kind"], c["tmdb"])
            score[k] = score.get(k, 0) + (0.15 if reason == "popular" else 0.35)  # relleno: poco
            cards[k] = c
            why.setdefault(k, []).append(reason)
        for (kind, tid), v in liked:
            for rank, c in enumerate(self._recommendations(kind, tid)):
                k = (c["kind"], c["tmdb"])
                score[k] = score.get(k, 0) + v["rating"] * (1 - rank / 40)
                cards[k] = c
                why.setdefault(k, []).append(v["info"].get("title") or "")
        with ThreadPoolExecutor(8) as ex:
            recs = list(ex.map(lambda kw: (self._recommendations(*kw[0]), self._title(*kw[0])), seen))
        for (sk, w), (rl, src) in zip(seen, recs):
            for rank, c in enumerate(rl):
                k = (c["kind"], c["tmdb"])
                score[k] = score.get(k, 0) + w * (1 - rank / 40)
                cards[k] = c
                why.setdefault(k, []).append(f"viste {src}" if src else "")
        hits = {k: len(set(v)) for k, v in why.items()}  # recomendado por varias cosas tuyas a la vez
        for k, n in hits.items():
            if n >= 2:
                score[k] += 0.4 * (n - 1)
        watched_keys = {(w["kind"], w["tmdb"]) for w in self.watched()}
        for p in [x for x in L["people"] if x["w"] >= 0.5][:6]:  # gente que sale en varias que te gustan
            for c in self._credits(p["id"]):
                k = (c["kind"], c["tmdb"])
                score[k] = score.get(k, 0) + 0.5 * p["w"]
                cards.setdefault(k, c)
                why.setdefault(k, []).append(f"sale {p['name']}")
        bad = prof["people_no"][:20] + [x for x in L["people"] if x["w"] <= -0.5][:10]
        for p in bad:  # y la gente que no te gusta
            for c in self._credits(p["id"]):
                k = (c["kind"], c["tmdb"])
                if k in score:
                    score[k] -= 0.5
        for (kind, tid), v in marks.items():  # lo que no te gusta también aleja lo parecido
            if v["rating"] == -1:
                for c in self._recommendations(kind, tid)[:10]:
                    k = (c["kind"], c["tmdb"])
                    if k in score:
                        score[k] -= 0.5
        idx = self.owned_index()
        out = []
        for k, c in cards.items():
            mk = marks.get(k)
            if mk and (mk["rating"] not in (None, 0) or mk["have"] == 1):
                continue  # ya calificada o ya la tienes
            if k in watched_keys:
                continue  # ya la viste
            if c["vote"] and c["vote"] < 6:
                continue  # mala nota
            if not (mk and mk["have"] == 0) and self.in_library(c, idx):
                continue
            g = sum(taste.get(x, 0) for x in c["genre_ids"]) / max(1, len(c["genre_ids"]))
            if prof["kinds"] in KINDS and c["kind"] != prof["kinds"]:
                continue
            aff = self.affinity(c, L)
            recent = 0.5 if (c.get("year") or 0) >= date.today().year - 5 else 0.0  # que salgan también nuevas
            c["score"] = score[k] + 0.15 * g + 0.8 * aff + c["vote"] / 50 + recent
            c["because"] = [w for w in dict.fromkeys(why[k]) if w][:3]
            if not c["because"] and aff >= 0.5:
                top = max(_gids(c["genre_ids"]), key=lambda x: L["genres"].get(x, 0), default=None)
                if top in self.genres():
                    c["because"] = [f"te gusta: {self.genres()[top]}"]
            out.append(c)
        out.sort(key=lambda c: -c["score"])
        # variedad: como mucho 3 por cada motivo principal, y películas y series alternadas
        per: dict[str, int] = {}
        picked = []
        for c in out:
            top = c["because"][0] if c["because"] else ""
            if top and per.get(top, 0) >= 3:
                continue
            per[top] = per.get(top, 0) + 1
            picked.append(c)
        mv = [c for c in picked if c["kind"] == "movie"]
        tv = [c for c in picked if c["kind"] == "tv"]
        mixed = []
        while mv or tv:
            for lst in (mv, tv):
                if lst:
                    mixed.append(lst.pop(0))
        return self._decorate(mixed[:limit], idx, marks)

    _titles: dict = {}

    def _title(self, kind: str, tid: int) -> str:
        key = (self.language, kind, tid)
        if key not in Discover._titles:
            try:
                d = self.api._get(f"/{kind}/{tid}")
                Discover._titles[key] = d.get("title") or d.get("name") or ""
            except Exception:
                Discover._titles[key] = ""
        return Discover._titles[key]

    def wanted(self) -> list[dict]:
        """Por conseguir: sólo lo que marcaste «No la tengo» / «Agregar a mi lista». Lo que puntúas va a
        Mis gustos: que algo te encante no quiere decir que lo quieras bajar."""
        idx = self.owned_index()
        marks = self.marks()
        out = []
        for (kind, tid), v in marks.items():
            c = {"kind": kind, "tmdb": tid, **v["info"]}
            c.setdefault("title", "")
            c.setdefault("genre_ids", [])
            c.setdefault("year", None)
            if v["have"] == 0:
                out.append(c)
        out.sort(key=lambda c: (-(marks[(c["kind"], c["tmdb"])]["rating"] or 0), c["title"]))
        return self._decorate(out, idx, marks)

    def rated(self) -> list[dict]:
        marks = self.marks()
        rows = self.db.execute("SELECT kind, tmdb FROM discover WHERE rating IS NOT NULL AND rating != 0 ORDER BY updated DESC")
        out = [{"kind": r["kind"], "tmdb": r["tmdb"], "genre_ids": [], "year": None, "title": "",
                **marks[(r["kind"], r["tmdb"])]["info"]} for r in rows]
        return self._decorate(out, self.owned_index(), marks)

    def search(self, query: str, suggest: bool = False) -> list[dict]:
        """Buscar en TheMovieDB. Lo que no es imprescindible (Jellyfin, traducir sinopsis) no la frena, y si
        TheMovieDB no contesta se dice: una lista vacía significa que de verdad no hay nada."""
        def tmdb(q, **params):
            for attempt in (1, 2):
                try:
                    res = self.api._get("/search/multi", query=q, include_adult="false", **params)
                    break
                except (requests.Timeout, requests.ConnectionError):
                    if attempt == 2:
                        raise ValueError("TheMovieDB no contestó. Vuelve a intentarlo en un momento.")
            found = [d for d in res.get("results", []) if d.get("media_type") in KINDS and d.get("id")]
            try:
                genres = self.genres()
            except requests.RequestException as e:
                log.info("descubrir: sin géneros (%s)", e)
                genres = {}
            return [card(d["media_type"], d, genres) for d in found]

        cards = tmdb(query)
        seen = {c["kind"] + str(c["tmdb"]) for c in cards}

        def extra(q, limit=None, **params):  # de más: si falla, quedan los que ya había
            try:
                found = tmdb(q, **params)[:limit]
            except Exception as e:
                log.info("descubrir: búsqueda de apoyo «%s»: %s", q, e)
                return
            for c in found:
                if c["kind"] + str(c["tmdb"]) not in seen:
                    seen.add(c["kind"] + str(c["tmdb"]))
                    cards.append(c)

        if not cards:  # nada en tu idioma: se prueba como se conoce en España y en inglés
            for language in ("es-ES", "en-US"):
                if not cards and language != self.language:
                    extra(query, language=language)
        if len(cards) < 4 and len(query) >= 3:  # quizá mal escrito: se prueba con títulos parecidos de la biblioteca
            import difflib
            titles = {r["title"] for r in self.db.execute("SELECT DISTINCT title FROM media WHERE title != ''")}
            low = {t.lower(): t for t in titles}
            for t in difflib.get_close_matches(query.lower(), list(low), n=2, cutoff=0.6):
                extra(low[t], 4)
        out = self._decorate(cards, self.owned_index(wait=3), self.marks(), wait=False)
        if suggest:  # lo que ya tienes primero, y sólo con cartel
            out = sorted([c for c in out if c.get("poster")], key=lambda c: not c.get("have"))[:8]
        return out

    # --- Mis gustos -----------------------------------------------------------------------
    def profile(self) -> dict:
        row = self.db.execute("SELECT data FROM taste WHERE id=1").fetchone()
        return {**PROFILE, **(json.loads(row["data"]) if row else {})}

    def save_profile(self, data: dict) -> dict:
        prof = {**PROFILE, **{k: data[k] for k in PROFILE if k in data}}
        prof["genres"] = {str(int(g)): (1 if v > 0 else -1) for g, v in (prof["genres"] or {}).items() if v}
        for f in ("people", "people_no"):
            prof[f] = [{k: p.get(k) for k in ("id", "name", "photo", "known")} for p in prof[f] or [] if p.get("id")][:60]
        prof["people_seen"] = [int(x) for x in prof["people_seen"] or []][-3000:]
        if prof["kinds"] not in ("movie", "tv", "both"):
            prof["kinds"] = "both"
        if prof["era"] not in ("new", "all", "classic"):
            prof["era"] = "all"
        self.db.execute("INSERT INTO taste (id, data) VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                        (json.dumps(prof, ensure_ascii=False),))
        self.db.commit()
        return prof

    def reset_profile(self) -> None:
        self.db.execute("DELETE FROM taste")
        self.db.commit()

    def genre_list(self) -> list[dict]:
        """Géneros de películas y series juntos (los que se llaman igual, una sola vez)."""
        out: dict[str, dict] = {}
        by_id: dict[int, dict] = {}
        for kind in KINDS:
            for x in self.api._get(f"/genre/{kind}/list").get("genres", []):
                if x["id"] in TV_SKIP:
                    continue
                if x["id"] in TV_ALIAS:  # «Action & Adventure» de series va con Acción y Aventura de películas
                    for m in TV_ALIAS[x["id"]]:
                        if m in by_id and x["id"] not in by_id[m]["ids"]:
                            by_id[m]["ids"].append(x["id"])
                    if any(m in by_id for m in TV_ALIAS[x["id"]]):
                        continue
                g = out.setdefault(x["name"], {"id": x["id"], "name": x["name"], "ids": []})
                if x["id"] not in g["ids"]:
                    g["ids"].append(x["id"])
                by_id[x["id"]] = g
        return sorted(out.values(), key=lambda g: g["name"])

    def people(self, query: str) -> list[dict]:
        res = self.api._get("/search/person", query=query, include_adult="false")
        return [{"id": p["id"], "name": p.get("name", ""),
                 "photo": PROFILE_IMG + p["profile_path"] if p.get("profile_path") else "",
                 "known": ", ".join(k.get("title") or k.get("name") or "" for k in p.get("known_for") or [])[:120],
                 "job": p.get("known_for_department", "")}
                for p in res.get("results", [])[:8]]

    def popular_people(self, page: int = 1) -> list[dict]:
        """Actores y directores famosos para conocerlos por tarjetas (con sus títulos más conocidos)."""
        res = self.api._get("/person/popular", page=page)
        out = []
        for p in res.get("results", []):
            known = [k for k in p.get("known_for") or [] if k.get("media_type") in KINDS]
            if (p.get("adult") or not p.get("profile_path") or p.get("known_for_department") not in ("Acting", "Directing")
                    or not any((k.get("vote_count") or 0) >= 500 for k in known)):
                continue  # sólo gente conocida por películas o series que mucha gente ha visto
            out.append({"id": p["id"], "name": p.get("name", ""), "photo": PROFILE_IMG + p["profile_path"],
                        "job": "Dirige" if p.get("known_for_department") == "Directing" else "Actúa",
                        "known": ", ".join(k.get("title") or k.get("name") or "" for k in known)[:120],
                        "titles": [{"title": k.get("title") or k.get("name") or "",
                                    "poster": IMG + k["poster_path"] if k.get("poster_path") else ""} for k in known[:3]]})
        return out

    def _dates(self, era: str, kind: str) -> dict:
        field = "primary_release_date" if kind == "movie" else "first_air_date"
        year = date.today().year
        if era == "new":
            return {f"{field}.gte": f"{year - 6}-01-01"}
        if era == "classic":
            return {f"{field}.lte": f"{year - 20}-12-31"}
        return {}

    def _seed(self, prof: dict, pages=(1,)) -> list[tuple[dict, str]]:
        """Títulos sacados de tus respuestas: géneros que te gustan y tus actores o directores."""
        out = []
        like = [g for g, v in prof["genres"].items() if v > 0]
        hate = [g for g, v in prof["genres"].items() if v < 0]
        names = self.genres()
        kinds = [prof["kinds"]] if prof["kinds"] in KINDS else list(KINDS)
        for kind in kinds:
            if not like and not prof["people"]:
                like_k = []
            else:
                like_k = [g for g in like if int(g) in self._kind_genres(kind)]
            if like_k or not prof["people"]:
                for page in pages:
                    params = {"sort_by": "popularity.desc", "include_adult": "false", "vote_count.gte": 150,
                              **self._dates(prof["era"], kind)}
                    if like_k:
                        params["with_genres"] = "|".join(like_k)
                    hate_k = [g for g in hate if int(g) in self._kind_genres(kind)]
                    if hate_k:
                        params["without_genres"] = ",".join(hate_k)
                    try:
                        for c in self._page(kind, f"/discover/{kind}", page, **params):
                            g = next((names[int(x)] for x in like_k if int(x) in c["genre_ids"]), "")
                            out.append((c, f"te gusta: {g}" if g else "popular"))
                    except Exception as e:
                        log.info("descubrir: %s", e)
                if prof["era"] == "all" and like_k:  # sin época elegida, también lo reciente de tus géneros
                    try:
                        for c in self._page(kind, f"/discover/{kind}", pages[0], sort_by="popularity.desc",
                                            include_adult="false", **{"vote_count.gte": 50},
                                            with_genres="|".join(like_k), **self._dates("new", kind)):
                            out.append((c, "reciente"))
                    except Exception as e:
                        log.info("descubrir: %s", e)
        for p in prof["people"][:12]:
            for c in self._credits(p["id"]):
                if c["kind"] in kinds:
                    out.append((c, f"sale {p['name']}"))
        return out

    _kg: dict = {}

    def _kind_genres(self, kind: str) -> set[int]:
        if kind not in Discover._kg:
            Discover._kg[kind] = {x["id"] for x in self.api._get(f"/genre/{kind}/list").get("genres", [])}
        return Discover._kg[kind]

    _credit_cache: dict = {}

    def _credits(self, person: int) -> list[dict]:
        key = (self.language, person)
        hit = Discover._credit_cache.get(key)
        if not hit or time.time() - hit[0] > 24 * 3600:
            try:
                d = self.api._get(f"/person/{person}/combined_credits")
                rows = [x for x in d.get("cast", []) + [x for x in d.get("crew", []) if x.get("job") == "Director"]
                        if x.get("media_type") in KINDS and x.get("id") and (x.get("vote_count") or 0) >= 50
                        and 10767 not in (x.get("genre_ids") or []) and 10763 not in (x.get("genre_ids") or [])]
                rows.sort(key=lambda x: -(x.get("popularity") or 0))
                seen, cards = set(), []
                for x in rows:
                    if (x["media_type"], x["id"]) not in seen:
                        seen.add((x["media_type"], x["id"]))
                        cards.append(card(x["media_type"], x, self.genres()))
                hit = (time.time(), cards[:15])
            except Exception as e:
                log.info("descubrir: sin títulos de la persona %s (%s)", person, e)
                hit = (time.time(), [])
            Discover._credit_cache[key] = hit
        return [dict(c) for c in hit[1]]

    def deck(self, size: int = 20) -> list[dict]:
        """Tarjetas para calificar de una en una: según tus respuestas, sin repetir las ya contestadas."""
        prof = self.profile()
        marks = self.marks()
        n_done = sum(1 for v in marks.values() if v["rating"] is not None)
        pages = random.sample(range(1, 8), 2) if n_done > 20 else [1, 2]
        seen, out = set(), []
        L = self.learned(marks, fetch=8)
        pool = self._seed(self._with_learned(prof, L), pages)
        # también parecidas a lo que te encanta, para afinar
        for (kind, tid), v in sorted(marks.items(), key=lambda kv: -(kv[1]["rating"] or 0))[:5]:
            if (v["rating"] or 0) > 0:
                pool += [(c, f"parecida a {v['info'].get('title', '')}") for c in self._recommendations(kind, tid)[:8]]
        # primero lo que más encaja con lo aprendido, con algo de azar para no repetir siempre lo mismo
        random.shuffle(pool)
        pool.sort(key=lambda cw: -(self.affinity(cw[0], L) + random.random() * 0.8))
        for c, why in pool:
            k = (c["kind"], c["tmdb"])
            if k in seen or k in marks or not c["poster"]:
                continue
            if L["count"] >= 8 and self.affinity(c, L) <= -0.8:
                continue  # claramente no es lo tuyo
            seen.add(k)
            c["because"] = [why]
            out.append(c)
            if len(out) >= size:
                break
        return self._decorate(out, self.owned_index(), marks)

    def detail(self, kind: str, tid: int) -> dict:
        if kind not in KINDS:
            raise ValueError("tipo desconocido")
        lang = self.language.split("-")[0]
        d = self.api._get(f"/{kind}/{tid}", append_to_response="credits,videos",
                          include_video_language=f"{lang},en,null")
        c = card(kind, {**d, "genre_ids": [g["id"] for g in d.get("genres", [])]}, self.genres())
        if not c["overview"]:  # sin resumen en español: el de inglés
            try:
                c["overview"] = self.api._get(f"/{kind}/{tid}", language="en-US").get("overview") or ""
                c["overview_lang"] = "en"
            except Exception:
                pass
        cr = d.get("credits") or {}
        c["cast"] = [{"name": x.get("name", ""), "character": x.get("character", ""),
                      "photo": PROFILE_IMG + x["profile_path"] if x.get("profile_path") else ""}
                     for x in (cr.get("cast") or [])[:10]]
        c["directors"] = [x["name"] for x in cr.get("crew") or [] if x.get("job") == "Director"][:3]
        c["creators"] = [x.get("name", "") for x in d.get("created_by") or []]
        c["runtime"] = d.get("runtime") or (d.get("episode_run_time") or [None])[0]
        c["seasons"] = d.get("number_of_seasons")
        c["episodes"] = d.get("number_of_episodes")
        c["status"] = d.get("status", "")
        c["tagline"] = d.get("tagline", "")
        vids = [v for v in (d.get("videos") or {}).get("results", []) if v.get("site") == "YouTube"
                and v.get("type") in ("Trailer", "Teaser")]
        vids.sort(key=lambda v: (v.get("type") != "Trailer", v.get("iso_639_1") != lang))
        c["trailer"] = f"https://www.youtube.com/watch?v={vids[0]['key']}" if vids else ""
        if d.get("backdrop_path"):  # más grande para la ficha a pantalla completa
            c["backdrop"] = "https://image.tmdb.org/t/p/w1280" + d["backdrop_path"]
        owned, marks = self.owned_index(), self.marks()
        col = d.get("belongs_to_collection") if kind == "movie" else None
        if col and col.get("id"):  # las demás partes de la saga (Mi pobre angelito 1, 3...)
            try:
                parts = self.api._get(f"/collection/{col['id']}").get("parts") or []
                parts = sorted((p for p in parts if p.get("id") != tid), key=lambda p: p.get("release_date") or "9999")
                c["saga"] = {"name": col.get("name", ""),
                             "items": self._decorate([card("movie", p, self.genres()) for p in parts], owned, marks)}
            except Exception:
                pass
        return self._decorate([c], owned, marks)[0]

    def releases(self, kind: str, page: int = 1) -> list[dict]:
        """Estrenos de los últimos 12 meses (películas o series nuevas) que todavía no has contestado."""
        if kind not in KINDS:
            raise ValueError("tipo desconocido")
        today = date.today()
        field = "primary_release_date" if kind == "movie" else "first_air_date"
        marks = self.marks()
        res = self.api._get(f"/discover/{kind}", page=page, sort_by="popularity.desc", include_adult="false",
                            **{f"{field}.gte": (today - timedelta(days=365)).isoformat(),
                               f"{field}.lte": today.isoformat(), "vote_count.gte": 5})
        cards = [card(kind, d, self.genres()) for d in res.get("results", []) if d.get("id") and d.get("poster_path")]
        cards = [c for c in cards if (kind, c["tmdb"]) not in marks]
        L = self.learned(marks, fetch=8)  # que los estrenos salgan rápido
        if L["count"] >= 5:  # dentro de cada tanda, primero lo que más encaja contigo
            cards.sort(key=lambda c: -self.affinity(c, L))
        for c in cards:
            if not c["overview"]:  # sin resumen en español: el de inglés
                try:
                    c["overview"] = self.api._get(f"/{kind}/{c['tmdb']}", language="en-US").get("overview") or ""
                    c["overview_lang"] = "en"
                except Exception:
                    pass
        return self._decorate(cards, self.owned_index(), marks)

    def releases_summary(self) -> dict:
        """Para la portada de Estrenos: cuántos hay este año, cuántos llevas contestados, y los pósters de los más vistos."""
        today = date.today()
        since = (today - timedelta(days=365)).isoformat()
        marks = self.marks()
        out = {}
        for kind in KINDS:
            field = "primary_release_date" if kind == "movie" else "first_air_date"
            res = self.api._get(f"/discover/{kind}", page=1, sort_by="popularity.desc", include_adult="false",
                                **{f"{field}.gte": since, f"{field}.lte": today.isoformat(), "vote_count.gte": 5})
            top = [card(kind, d, self.genres()) for d in res.get("results", []) if d.get("id") and d.get("poster_path")]
            done = sum(1 for (k, _), m in marks.items() if k == kind and m["rating"] is not None
                       and (m["info"].get("date") or "") >= since)
            total = int(res.get("total_results") or 0)
            out[kind] = {"total": total, "done": done, "left": max(total - done, 0),
                         "posters": [c["poster"] for c in top[:5]], "top": [c["title"] for c in top[:3]]}
        return out

    def _platform_ask(self, pid: str, kind: str, new: bool, page: int) -> dict:
        field = "primary_release_date" if kind == "movie" else "first_air_date"
        today = date.today()
        extra = {f"{field}.gte": (today - timedelta(days=180)).isoformat(), f"{field}.lte": today.isoformat()} if new \
            else {"vote_count.gte": 30}
        return self.api._get(f"/discover/{kind}", page=page, sort_by="popularity.desc", include_adult="false",
                             watch_region=PLATFORMS[pid].get("region", "ES"), with_watch_providers=PLATFORMS[pid]["ids"],
                             with_watch_monetization_types="flatrate|free|ads", **extra)

    def platform(self, pid: str, kind: str, new: bool = True, page: int = 1) -> list[dict]:
        """Lo que hay en una plataforma en España: lo nuevo (últimos 6 meses) o lo más visto de todo su catálogo."""
        if pid not in PLATFORMS or kind not in KINDS:
            raise ValueError("plataforma desconocida")
        res = self._platform_ask(pid, kind, new, page)
        cards = [card(kind, d, self.genres()) for d in res.get("results", []) if d.get("id") and d.get("poster_path")]
        return self._decorate(cards, self.owned_index(), self.marks())

    def platforms_summary(self) -> list[dict]:
        """Para las puertas de Plataformas: los pósters de lo más visto que ha salido hace poco en cada una."""
        from concurrent.futures import ThreadPoolExecutor

        def one(pid):
            posters, total = [], 0
            for kind in KINDS:
                try:
                    res = self._platform_ask(pid, kind, True, 1)
                except Exception:
                    continue
                total += int(res.get("total_results") or 0)
                posters += [IMG + d["poster_path"] for d in res.get("results", [])[:3] if d.get("poster_path")]
            return {"id": pid, "name": PLATFORMS[pid]["name"], "region": PLATFORMS[pid].get("region", "ES"), "new": total, "posters": posters[:5]}
        with ThreadPoolExecutor(6) as ex:
            return list(ex.map(one, PLATFORMS))

    # días atrás de cada grupo de «Estrenos del mundo»: primero la última semana, luego la anterior y el resto del mes
    WORLD_WINDOWS = ((0, 7), (8, 14), (15, 31))
    # noticieros, realities, telenovelas diarias y programas de entrevistas: no cuentan como temporada nueva
    DAILY_GENRES = (10763, 10764, 10766, 10767)

    def _world_releases(self, today: date) -> list[dict]:
        """«Estrenos del mundo»: lo más nuevo primero y, dentro de cada grupo, lo más popular. Películas por su
        fecha para ver en casa (digital o disco en EE. UU.), series nuevas y temporadas nuevas."""
        def ask(kind, page=1, **params):
            res = self.api._get(f"/discover/{kind}", page=page, sort_by="popularity.desc",
                                include_adult="false", **params)
            return [d for d in res.get("results", []) if d.get("id") and d.get("poster_path")]

        def days(ago):
            return (today - timedelta(days=ago)).isoformat()

        def movies(window):
            new, old = window
            return ask("movie", region="US", with_release_type="4|5",
                       **{"release_date.gte": days(old), "release_date.lte": days(new),
                          # que un disco nuevo de una película vieja no cuente como estreno
                          "primary_release_date.gte": days(365), "vote_count.gte": 3})

        def series(window):
            new, old = window
            return ask("tv", **{"first_air_date.gte": days(old), "first_air_date.lte": days(new),
                                "vote_count.gte": 3})

        def season_of(d):
            """(ficha, fecha) si esta serie estrenó una temporada (de la 2 en adelante) este mes; si no, None."""
            try:
                full = self.api._get(f"/tv/{d['id']}")
            except Exception as e:
                log.warning("temporada nueva de %s: %s", d["id"], e)
                return None
            aired = [s.get("air_date") or "" for s in full.get("seasons") or [] if (s.get("season_number") or 0) > 1]
            aired = [a for a in aired if days(31) <= a <= days(0)]
            return (d, max(aired)) if aired else None

        def safe(fn, *args):
            try:
                return fn(*args)
            except Exception as e:
                log.warning("estrenos del mundo: %s", e)
                return []

        with ThreadPoolExecutor(8) as ex:
            film = [ex.submit(safe, movies, w) for w in self.WORLD_WINDOWS]
            show = [ex.submit(safe, series, w) for w in self.WORLD_WINDOWS]
            aired = [ex.submit(safe, lambda n=n: ask("tv", n, without_genres=",".join(map(str, self.DAILY_GENRES)),
                                                     **{"air_date.gte": days(31), "air_date.lte": days(0),
                                                        "vote_count.gte": 20}))
                     for n in (1, 2, 3)]
            running = {d["id"]: d for f in aired for d in f.result()
                       if not set(d.get("genre_ids") or []) & set(self.DAILY_GENRES)}
            seasons = [r for r in ex.map(season_of, running.values()) if r]
            film = [f.result() for f in film]
            show = [f.result() for f in show]

        out, seen = [], set()
        for (new, old), found_movies, found_series in zip(self.WORLD_WINDOWS, film, show):
            tv = {d["id"]: d for d in found_series}
            tv.update({d["id"]: d for d, when in seasons if days(old) <= when <= days(new)})
            a = [card("movie", d, self.genres()) for d in found_movies]
            b = [card("tv", d, self.genres())
                 for d in sorted(tv.values(), key=lambda d: -(d.get("popularity") or 0))[:20]]
            a, b = ([c for c in part if (c["kind"], c["tmdb"]) not in seen] for part in (a, b))
            for i in range(max(len(a), len(b))):  # película, serie, película…
                out += a[i:i + 1] + b[i:i + 1]
            seen.update((c["kind"], c["tmdb"]) for c in a + b)
        return out

    def _in_cinemas(self, today: date) -> list[dict]:
        """«Lo nuevo en cines»: lo que está ahora en cines en EE. UU., lo más nuevo primero y sin reestrenos."""
        since, now = (today - timedelta(days=90)).isoformat(), today.isoformat()
        found: dict[int, dict] = {}
        for page in (1, 2, 3):
            res = self.api._get("/movie/now_playing", region="US", page=page)
            for d in res.get("results", []):
                if d.get("id") and d.get("poster_path") and since <= (d.get("release_date") or "") <= now:
                    found[d["id"]] = d
            if page >= int(res.get("total_pages") or 1):
                break
        newest = sorted(found.values(), key=lambda d: (d["release_date"], d.get("popularity") or 0), reverse=True)
        return [card("movie", d, self.genres()) for d in newest]

    HOME_PLATFORMS = ("netflix", "prime", "apple", "hbo", "disney", "hulu", "paramount", "peacock", "starz",
                      "amc", "mgm", "crunchyroll")
    _home_cache: dict = {}
    _home_refreshing = False

    def tv_home(self, _force: bool = False) -> list[dict]:
        """Filas de fuera de la biblioteca para la portada de la tele: estrenos del último mes y lo nuevo
        en las plataformas grandes, películas y series mezcladas. Se guarda 6 horas (TheMovieDB no cambia tanto)."""
        import time
        from concurrent.futures import ThreadPoolExecutor
        import threading
        hit = Discover._home_cache.get(self.language)
        if _force:
            hit = None
        elif hit and time.time() - hit[0] >= 6 * 3600 and not Discover._home_refreshing:
            # caducado: la tele recibe lo de antes al momento y se renueva por detrás
            Discover._home_refreshing = True

            def renew():
                try:
                    self.tv_home(_force=True)
                except Exception as e:
                    log.warning("portada de la tele: %s", e)
                    Discover._home_cache[self.language] = hit
                finally:
                    Discover._home_refreshing = False
            threading.Thread(target=renew, name="portada-tele", daemon=True).start()
        if hit:
            rows = hit[1]
        else:
            today = date.today()

            def platform(pid, kind):
                res = self._platform_ask(pid, kind, True, 1)
                return [card(kind, d, self.genres()) for d in res.get("results", []) if d.get("id") and d.get("poster_path")]

            def mix(a, b):  # película, serie, película… para que la fila no sea toda de un tipo
                out = []
                for i in range(max(len(a), len(b))):
                    out += a[i:i + 1] + b[i:i + 1]
                return out

            with ThreadPoolExecutor(6) as ex:
                rel = ex.submit(self._world_releases, today)
                cine = ex.submit(self._in_cinemas, today)
                plats = {pid: [ex.submit(platform, pid, k) for k in KINDS] for pid in self.HOME_PLATFORMS}

                def got(fs):
                    lists = []
                    for f in fs:
                        try:
                            lists.append(f.result())
                        except Exception as e:
                            log.warning("portada de la tele: %s", e)
                            lists.append([])
                    return mix(*lists)
                try:
                    cinemas = cine.result()
                except Exception as e:
                    log.warning("lo nuevo en cines: %s", e)
                    cinemas = []
                rows = [{"id": "estrenos", "title": "Estrenos del mundo", "items": rel.result()},
                        {"id": "cines", "title": "Lo nuevo en cines", "items": cinemas}]
                rows += [{"id": pid, "title": f"Lo nuevo en {PLATFORMS[pid]['name']}", "items": got(plats[pid])}
                         for pid in self.HOME_PLATFORMS]
            # la letra de la tele no tiene chino, coreano, etc.: esos títulos salen en inglés
            def latin(t):
                return all(ord(ch) < 0x250 or 0x2000 <= ord(ch) < 0x2070 for ch in t)

            def fix(c):  # títulos raros y sinopsis que no están en español: se piden en inglés
                if latin(c["title"]) and c["overview"]:
                    return
                try:
                    d = self.api._get(f"/{c['kind']}/{c['tmdb']}", language="en-US")
                except Exception:
                    d = {}
                if not c["overview"] and d.get("overview"):
                    c["overview"], c["overview_lang"] = d["overview"], "en"
                if latin(c["title"]):
                    return
                for t in (d.get("title") or d.get("name") or "", c.get("original") or ""):
                    if t and latin(t):
                        c["title"] = t
                        return
            with ThreadPoolExecutor(8) as ex:
                list(ex.map(fix, [c for r in rows for c in r["items"]]))
            try:  # las de inglés, traducidas con Gemini (quedan guardadas)
                self._spanish_overviews([c for r in rows for c in r["items"]])
            except Exception as e:
                log.info("sinopsis en español: %s", e)
            Discover._home_cache[self.language] = (time.time(), rows)
        idx = self.owned_index()
        keep = ("kind", "tmdb", "title", "year", "poster", "backdrop", "overview", "genres", "vote")
        out = []
        recs = self._download_picks()
        if recs:  # lo primero de «Añadir contenido»: lo que te recomendamos descargar, distinto en cada carga
            out.append({"id": "descargar", "title": "Recomendado para descargar", "section": "Añadir contenido",
                        "items": [{k: c.get(k) for k in keep} | {"have": False} for c in recs]})
        for r in rows:
            # lo que ya está en la biblioteca no se vuelve a ofrecer, salvo una serie con temporada nueva
            items = [{k: c.get(k) for k in keep} | {"have": False} for c in r["items"]
                     if not self.in_library(c, idx) or self._new_season(c)]
            if items:
                out.append({"id": r["id"], "title": r["title"], "items": items})
        for r in out:  # todas son de «Añadir contenido»; cada aparato pone el encabezado en la primera que enseña
            r["section"] = "Añadir contenido"
        return out

    _picks_cache: dict = {}

    def _download_picks(self, n: int = 60) -> list[dict]:
        """«Recomendado para descargar»: una lista larga de lo que va con lo que ves (clásicas y nuevas) que aún no
        está en la biblioteca. La lista grande se calcula cada hora; cada carga saca otras al azar y en otro orden."""
        import time
        hit = Discover._picks_cache.get(self.language)
        if not hit or time.time() - hit[0] > 3600:
            try:
                pool = [c for c in self.for_you(limit=250) if c.get("poster")]
            except Exception as e:
                log.warning("recomendado para descargar: %s", e)
                pool = hit[1] if hit else []
            hit = Discover._picks_cache[self.language] = (time.time(), pool)
        idx = self.owned_index()
        pool = [c for c in hit[1] if not self.in_library(c, idx)]  # lo que bajaste en la última hora, fuera
        # las mejores tienen más papeletas, pero siempre entra de todo
        pool.sort(key=lambda c: -((c.get("score") or 0) * random.uniform(0.5, 1.5)))
        picks = pool[:n]
        random.shuffle(picks)
        return picks

    _seasons_cache: dict = {}

    def _new_season(self, c: dict) -> bool:
        """¿La serie (que ya está en la biblioteca) tiene un capítulo o temporada estrenados hace poco que aún no están?"""
        if c.get("kind") != "tv":
            return False
        import time
        hit = Discover._seasons_cache.get(c["tmdb"])
        if not hit or time.time() - hit[0] > 6 * 3600:
            try:
                d = self.api._get(f"/tv/{c['tmdb']}")
                last = d.get("last_episode_to_air") or {}
                hit = (time.time(), (int(last.get("season_number") or 0), int(last.get("episode_number") or 0)),
                       last.get("air_date") or "")
            except Exception:
                hit = (time.time(), (0, 0), "")
            Discover._seasons_cache[c["tmdb"]] = hit
        _, season, aired = hit
        if not season[0] or not aired or aired < (date.today() - timedelta(days=180)).isoformat():
            return False
        seasons = self.owned_index().get("seasons", {})
        keys = [c["tmdb"]] + [n for n in (_norm(c["title"]), _norm(c.get("original", ""))) if n]
        have = max([seasons.get(k, (0, 0)) for k in keys] + [(0, 0)])
        if not have[0]:  # está en la biblioteca pero no se sabe qué temporada: no se ofrece otra vez
            return False
        return season > have

    def stats(self) -> dict:
        rows = self.db.execute("SELECT rating, COUNT(*) n FROM discover WHERE rating IS NOT NULL GROUP BY rating")
        return {str(r["rating"]): r["n"] for r in rows}

    def mood(self, mood: str, kind: str = "") -> dict[str, list[dict]]:
        """Filas de la Portada para un ánimo: se piden a TheMovieDB y solo cuenta el género principal."""
        gs = MOODS.get(mood)
        if not gs:
            raise ValueError("Ánimo desconocido")
        today = date.today()
        L = self.learned(fetch=0)
        rows: dict[str, list[list[dict]]] = {"para-ti": [], "novedades": [], "mejores": []}
        for k in [kind] if kind in KINDS else KINDS:
            ids = gs[k]
            if not ids:
                continue
            base = {"with_genres": "|".join(map(str, ids)), "include_adult": "false"}
            date_key = "primary_release_date" if k == "movie" else "first_air_date"
            asks = {"para-ti": dict(sort_by="popularity.desc", **{"vote_count.gte": 50}),
                    "novedades": dict(sort_by="popularity.desc", **{f"{date_key}.gte": (today - timedelta(days=365)).isoformat(),
                                                                    f"{date_key}.lte": today.isoformat()}),
                    "mejores": dict(sort_by="vote_average.desc", **{"vote_count.gte": 500})}
            for row, params in asks.items():
                got = []
                for page in range(1, 6 if row == "para-ti" else 4):  # «Para ti» se ordena por tus gustos: que haya donde elegir
                    got += [c for c in self._page(k, f"/discover/{k}", page, **base, **params)
                            if set(c["genre_ids"][:2]) & set(ids)]  # su género principal o el segundo
                rows[row].append(got)
            # y lo parecido a lo que te gustó de este ánimo
            liked = [tid for (kk, tid), m in self.marks().items() if kk == k and (m["rating"] or 0) > 0
                     and (m["info"].get("genre_ids") or [None])[0] in ids]
            similar = [c for tid in liked[:8] for c in self._recommendations(k, tid) if set(c["genre_ids"][:2]) & set(ids)]
            rows["para-ti"].append(similar)
        marks, idx = self.marks(), self.owned_index()
        out = {}
        for row, lists in rows.items():
            cards = self._decorate(_mix(*lists) if lists else [], idx, marks)
            if row == "para-ti":
                cards = [c for c in cards if c["rating"] is None]
                cards.sort(key=lambda c: -self.affinity(c, L))
            out[row] = cards
        return out

    def section(self, name: str, page: int = 1) -> list[dict]:
        if name == "para-ti":
            return self.for_you()
        if name == "por-conseguir":
            return self.wanted()
        if name == "calificadas":
            return self.rated()
        cards = self.news(page) if name == "novedades" else self.classics(page)
        return self._decorate(cards, self.owned_index(), self.marks())


# ánimos de la Portada → géneros de TheMovieDB (películas / series); el título cuenta si su género principal está aquí
MOODS = {
    "reir": {"movie": [35], "tv": [35]}, "accion": {"movie": [28], "tv": [10759]}, "miedo": {"movie": [27], "tv": []},
    "aventura": {"movie": [12], "tv": [10759]}, "futuro": {"movie": [878], "tv": [10765]}, "magia": {"movie": [14], "tv": [10765]},
    "intriga": {"movie": [9648], "tv": [9648]}, "crimen": {"movie": [80], "tv": [80]}, "nervios": {"movie": [53], "tv": [9648, 80]},
    "amor": {"movie": [10749], "tv": []}, "llorar": {"movie": [18, 10749], "tv": [18]},
    "pensar": {"movie": [878, 99, 36], "tv": [99, 10768]}, "dibujos": {"movie": [16], "tv": [16]},
    "familia": {"movie": [10751], "tv": [10751, 10762]}, "historia": {"movie": [36], "tv": [10768]},
    "guerra": {"movie": [10752], "tv": [10768]}, "oeste": {"movie": [37], "tv": [37]}, "musica": {"movie": [10402], "tv": []},
    "real": {"movie": [99], "tv": [99]},
}


def _mix(*lists: list[dict]) -> list[dict]:
    """Intercala listas (películas y series) sin repetir."""
    out, seen = [], set()
    for row in zip(*[l + [None] * (max(map(len, lists)) - len(l)) for l in lists]):
        for c in row:
            if c and (c["kind"], c["tmdb"]) not in seen:
                seen.add((c["kind"], c["tmdb"]))
                out.append(c)
    return out
