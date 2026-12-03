"""Canales de Telegram con nombres «Serie_1x01_Titulo» (Los hombres de Paco)."""
from pathlib import Path

from subman import channels, downloads
from subman.library import episode_numbers
from subman.web import App


class FakeDB:
    def tv(self, tmdb):
        return {"name": "Los hombres de Paco", "year": 2005, "lang": "es", "genre_ids": []}

    def season(self, tmdb, n):
        return {1: "La suerte", 2: "La paranoia"}


def _dl(tmp):
    d = downloads.Downloads.__new__(downloads.Downloads)
    d.cfg = {"downloads": {"series_dir": str(tmp)}}
    return d


def test_underscore_episode():
    assert episode_numbers(Path("Los_Hombres_de_Paco_1x01_La_Suerte.avi"))[:2] == (1, 1)
    assert episode_numbers(Path("Los_Hombres_de_Paco_10x12_Algo.avi"))[:2] == (10, 12)
    assert episode_numbers(Path("Serie 1920x1080 S01E02.mkv"))[:2] == (1, 2)
    assert episode_numbers(Path("Serie x264 720p.mkv")) is None


def test_channel_picks_all_seasons():
    msgs = [{"id": i, "name": f"Los_Hombres_de_Paco_{s}x{e:02d}_T.avi", "text": "", "size": 1}
            for i, (s, e) in enumerate([(1, 1), (1, 2), (3, 5), (4, 1)])]
    assert len(channels.pick(msgs, ["Los hombres de Paco"], 2005, "tv", 1)) == 2
    assert len(channels.pick(msgs, ["Los hombres de Paco"], 2005, "tv", 3)) == 1


def test_renamed_for_jellyfin(tmp_path):
    row = {"kind": "tv", "tmdb": 1, "title": "Los hombres de Paco", "season": 1}
    to = _dl(tmp_path).target(row, Path("Los_Hombres_de_Paco_1x02_La_Paranoia.avi"), FakeDB())
    assert to.parent.name == "Season 01"
    assert to.name == "Los hombres de Paco - S01E02 - La paranoia.avi"


def test_episode_from_message_text(tmp_path):
    row = {"kind": "tv", "tmdb": 1, "title": "Los hombres de Paco", "season": 1}
    to = _dl(tmp_path).target(row, Path("video_123.avi"), FakeDB(), ep=(1, 1))
    assert to.name == "Los hombres de Paco - S01E01 - La suerte.avi"
    eps = App._ch_eps([{"id": 7, "name": "video_123.avi", "text": "Los hombres de Paco 1x01"}])
    assert eps == {"7": [1, 1]}


def test_without_article():
    assert channels.no_article("Los hombres de Paco") == "hombres de Paco"
    assert channels.no_article("Friends") == ""
    n = "7x01 Hombres de Paco @cinepalomitas.avi"
    assert episode_numbers(Path(n))[:2] == (7, 1)
    assert channels.score({"name": n, "text": ""}, ["Los hombres de Paco"], 2005, "tv", 7) > 0
