"""Buscar en Descubrir: no esperar de más y no decir «no existe» cuando es que TheMovieDB no contestó."""
import sqlite3
import time

import pytest
import requests

from subman import discover, jellyfin
from subman.discover import SCHEMA, Discover


class Lib:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.execute("CREATE TABLE media (path TEXT, kind TEXT, title TEXT, year INT, season INT, episode INT)")


class Api:
    def __init__(self, results=(), fail=0):
        self.results, self.fail, self.langs = results, fail, []

    def _get(self, path, **p):
        if path.startswith("/genre"):
            return {"genres": []}
        if self.fail:
            self.fail -= 1
            raise requests.Timeout()
        self.langs.append(p.get("language"))
        if callable(self.results):
            return {"results": self.results(p.get("language"))}
        return {"results": list(self.results)}


def film(overview=""):
    return {"id": 1, "media_type": "movie", "title": "La constelación del perro", "overview": overview}


def make(api, **cfg):
    Discover._owned.clear(), Discover._jf.clear(), Discover._jf_jobs.clear()
    Discover._genres.clear(), Discover._tr_done.clear(), Discover._tr_busy.clear()
    d = Discover(Lib(), {"tmdb": {"api_key": "x"}, **cfg})
    d.api = api
    return d


def test_sin_respuesta_no_es_no_existe():
    with pytest.raises(ValueError, match="no contestó"):
        make(Api(fail=2)).search("perro")


def test_un_fallo_suelto_se_reintenta():
    assert make(Api([film()], fail=1)).search("perro")[0]["tmdb"] == 1


def test_sin_resultados_se_prueban_otros_idiomas():
    api = Api(lambda lang: [film()] if lang == "en-US" else [])
    assert make(api).search("perro")[0]["tmdb"] == 1
    assert api.langs == [None, "es-ES", "en-US"]


def test_un_jellyfin_lento_no_frena(monkeypatch):
    def slow(*a):
        time.sleep(8)
        return []
    monkeypatch.setattr(jellyfin, "movies", slow)
    monkeypatch.setattr(jellyfin, "series", slow)
    d = make(Api([film()]), jellyfin={"url": "http://x", "api_key": "k"})
    t = time.time()
    assert d.search("perro")
    assert time.time() - t < 5
    assert "idx" not in Discover._owned  # incompleto: no se guarda


def test_traducir_no_frena(monkeypatch):
    english = "The man and his dog live in the ruins of the world when a voice is heard"

    def slow(key, texts):
        time.sleep(1)
        return {t: "El hombre y su perro" for t in texts}
    monkeypatch.setattr(Discover, "_translate", staticmethod(slow))
    d = make(Api([film(english)]), gemini={"api_key": "k"})
    t = time.time()
    assert d.search("perro")[0]["overview"] == english
    assert time.time() - t < 0.5
    time.sleep(1.5)
    assert d.search("perro")[0]["overview"] == "El hombre y su perro"
