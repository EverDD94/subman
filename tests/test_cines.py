"""«Lo nuevo en cines» y que las películas recién estrenadas no bajen copias grabadas en el cine."""
from datetime import date, timedelta

from subman import phono
from subman.discover import Discover


def ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


def film(i, released, poster="/p.jpg", popularity=1):
    return {"id": i, "title": f"Peli {i}", "release_date": released, "poster_path": poster,
            "popularity": popularity, "genre_ids": []}


class Api:
    def _get(self, path, **params):
        assert path == "/movie/now_playing" and params["region"] == "US"
        return {"total_pages": 1, "results": [
            film(1, ago(30)), film(2, ago(3)), film(3, ago(4000)),  # reestreno viejo
            film(4, ago(-5)), film(5, ago(3), popularity=9), film(6, ago(1), poster=None)]}


def test_in_cinemas_newest_first_without_rereleases():
    d = Discover.__new__(Discover)
    d.api, d.genres = Api(), lambda: {}
    assert [c["tmdb"] for c in d._in_cinemas(date.today())] == [5, 2, 1]


def test_fresh_movies_skip_cam_copies():
    assert phono.is_fresh(ago(10)) and phono.is_fresh(ago(-10))
    assert not phono.is_fresh(ago(400)) and not phono.is_fresh("") and not phono.is_fresh(None)
    cam = {"download_url": "x", "file_name": "Peli.2026.HDTS.1080p.mkv", "languages": ["English"]}
    assert phono.pick([cam], no_cam=True) is None
    assert phono.pick([cam]) is cam
