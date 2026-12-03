"""Volver a pedir una temporada que antes no se encontró: vuelve a la cola y se busca de cero."""
import json
import threading
from unittest import mock

from subman import downloads
from subman.library import Library
from subman.web import App


def test_rerequest_missing_season(tmp_path):
    cfg = {"database": str(tmp_path / "db.sqlite"), "downloads": {}, "tmdb": {}}
    app = App.__new__(App)
    app.cfg = lambda: cfg
    app.dl_wake = threading.Event()
    dl = downloads.Downloads(Library(cfg["database"]), cfg)
    rid = dl.add("tv", 42, "Los hombres de Paco", 2005, season=1)
    dl.set(rid, state="no-esta", retry=1e12, seen=json.dumps({"bot": "x", "ids": [1]}),
           source=json.dumps({"choice": {"channel": "t.me/viejo", "quality": "720p"}}))
    r = app.downloads_add({"kind": "tv", "tmdb": 42, "title": "Los hombres de Paco", "year": 2005,
                           "seasons": [1], "update": [1]})
    assert r == {"ok": True, "done": 1}
    row = downloads.Downloads(Library(cfg["database"]), cfg).get(rid)
    assert row["state"] == "cola" and row["retry"] is None
    assert row["seen"] is None and row["source"] is None  # nada del intento anterior
    assert app.dl_wake.is_set()
