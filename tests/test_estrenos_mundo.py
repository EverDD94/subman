"""«Estrenos del mundo»: lo más nuevo primero, temporadas nuevas y películas por estreno en casa."""
from datetime import date, timedelta

from subman.discover import Discover

TODAY = date(2026, 12, 31)


def ago(n):
    return (TODAY - timedelta(days=n)).isoformat()


def item(i, popularity=1.0, genres=()):
    return {"id": i, "title": f"P{i}", "name": f"S{i}", "poster_path": "/x.jpg",
            "popularity": popularity, "genre_ids": list(genres)}


class Api:
    def __init__(self):
        self.calls = []

    def _get(self, path, **p):
        self.calls.append((path, p))
        if path == "/discover/movie":
            newest = p["release_date.lte"] == ago(0)
            # la 1 sale en dos grupos (digital y disco): solo cuenta en el más nuevo
            return {"results": [item(1), item(2)] if newest else [item(1), item(3, 999)]}
        if path == "/discover/tv":
            if "air_date.gte" in p:
                return {"results": [item(20, 50), item(21, 60), item(22, 70, genres=[10767])]}
            return {"results": [item(10)] if p["first_air_date.lte"] == ago(8) else []}
        season = {"/tv/20": ago(2), "/tv/21": ago(400)}[path]
        return {"seasons": [{"season_number": 1, "air_date": ago(900)}, {"season_number": 2, "air_date": season}]}


def test_estrenos_del_mundo():
    d = Discover.__new__(Discover)
    d.api = Api()
    d.genres = lambda: {}
    out = [(c["kind"], c["tmdb"]) for c in d._world_releases(TODAY)]
    # semana 1: película, temporada nueva, película; luego la semana anterior; lo de hace más va al final
    assert out == [("movie", 1), ("tv", 20), ("movie", 2), ("movie", 3), ("tv", 10)]
    movie = next(p for path, p in d.api.calls if path == "/discover/movie")
    assert movie["with_release_type"] == "4|5" and movie["region"] == "US"
    assert not any(path == "/tv/22" for path, _ in d.api.calls)  # los programas de entrevistas no
