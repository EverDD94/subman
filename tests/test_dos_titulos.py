"""Películas con dos títulos en el nombre: «Fight or Flight (Sicarios en el aire)»."""
from subman.library import Media
from subman.providers.base import titles
from subman.providers.opensubtitles import OpenSubtitles


def _item(fid, title, year, hash_match=False):
    return {"attributes": {"language": "es", "release": f"{title} {fid}", "moviehash_match": hash_match,
                           "files": [{"file_id": fid}], "feature_details": {"title": title, "year": year}}}


def test_titles():
    assert titles("Fight or Flight (Sicarios en el aire)") == ["Fight or Flight", "Sicarios en el aire"]
    assert titles("Shameless (US)") == ["Shameless (US)"]
    assert titles("(500) Days of Summer") == ["(500) Days of Summer"]
    assert titles("Dune (2021)") == ["Dune (2021)"]


def test_search_uses_each_title_and_wrong_hash_goes_last(monkeypatch):
    queries = []

    def fake(self, method, path, params=None, **kw):
        queries.append(params.get("query"))
        data = []
        if "moviehash" in params:  # alguien subió los de otra película con el hash de este archivo
            data = [_item(1, "Little Amélie", 2025, True)]
        elif params.get("query") == "Fight or Flight":
            data = [_item(2, "Fight or Flight", 2024)]
        return {"data": data}
    monkeypatch.setattr(OpenSubtitles, "_request", fake)
    monkeypatch.setattr(OpenSubtitles, "_tmdb_id", lambda self, media: None)
    media = Media(**_media_args())
    got = OpenSubtitles("k").search(media, ["es"])
    assert [c.id for c in got] == ["2", "1"]
    assert "Fight or Flight (Sicarios en el aire)" not in queries


def _media_args():
    import dataclasses
    values = {"id": 1, "path": "/x.mkv", "kind": "movie", "title": "Fight or Flight (Sicarios en el aire)",
              "year": 2025, "season": None, "episode": None, "size": 1, "oshash": "abc"}
    return {f.name: values.get(f.name) for f in dataclasses.fields(Media)}
