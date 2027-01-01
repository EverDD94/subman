from unittest import mock

from subman import config, manager, subsya, subtitles
from subman.library import Library


class App:
    config_path = "x"

    def __init__(self, tmp):
        self.tmp = tmp
        self.told = []

    def cfg(self):
        return {"languages": ["es"]}

    def library(self, cfg=None):
        return Library(self.tmp / "db.sqlite")


def _setup(tmp_path, n=2):
    app = App(tmp_path)
    lib = app.library()
    for i in range(1, n + 1):
        video = tmp_path / f"S01E0{i}.mkv"
        video.write_bytes(b"x")
        lib.db.execute("INSERT INTO media (id, path, kind, title, size, mtime, seen) VALUES (?,?,?,?,1,0,0)",
                       (i, str(video), "episode", "HP"))
    lib.db.commit()
    urgent = subsya.Urgent(app)
    urgent.tell = lambda cfg, user, text: app.told.append((user, text))
    return app, urgent


def _run(urgent, process):
    settings = manager.Settings(languages=["es"], trash_dir="/nonexistent")
    with mock.patch.object(config, "blocking", return_value=[]), mock.patch.object(config, "settings", return_value=settings), \
            mock.patch.object(config, "active_providers", return_value={}), mock.patch.object(manager, "process", process):
        while urgent.step():
            pass


def _saver(order):
    def process(media, lib, provs, cfg):
        order.append(media.id)
        target = manager._target(media, "es")
        target.write_text("nuevo")
        lib.set_subtitle(media.id, "es", str(target), "opensubtitles:r", "ok")
        return {"es": "ok"}
    return process


def test_newest_first_and_notice(tmp_path):
    app, urgent = _setup(tmp_path)
    urgent.ask([1], "HP E1", "u1")
    urgent.ask([2], "HP E2", "u2")
    order = []
    _run(urgent, _saver(order))
    assert order == [2, 1]
    assert app.told == [("u2", "Ya están los subtítulos de HP E2."), ("u1", "Ya están los subtítulos de HP E1.")]
    assert urgent.status([1])["state"] == "listo"


def test_renew_keeps_old_if_nothing_new(tmp_path):
    app, urgent = _setup(tmp_path, 1)
    target = tmp_path / "S01E01.es.srt"
    target.write_text("viejo")
    lib = urgent.library()
    lib.set_subtitle(1, "es", str(target), "opensubtitles:old", "ok")
    urgent.ask([1], "HP E1", renew=True)

    def nothing(media, lib, provs, cfg):
        assert not target.exists()
        return {"es": "sin candidatos"}

    with mock.patch.object(manager, "_move", lambda p, *a: p.unlink()):
        _run(urgent, nothing)
    assert target.read_text() == "viejo"
    assert lib.subtitle_status(1, "es")["status"] == "ok"
    assert "No encontré" in app.told[0][1]


def test_quota_waits(tmp_path):
    app, urgent = _setup(tmp_path, 1)
    urgent.ask([1], "HP E1")
    _run(urgent, lambda *a: {"es": "esperando descargas"})
    assert urgent.status([1])["state"] == "esperando"
    urgent.ask([1], "HP E1")  # volver a pedir lo pone otra vez en marcha
    order = []
    _run(urgent, _saver(order))
    assert order == [1] and urgent.status([1])["state"] == "listo"


def test_match_by_folder(tmp_path):
    lib = Library(tmp_path / "db.sqlite")
    for i, p in ((1, "/media/Series/A/S01E01.mkv"), (2, "/media/Series/B/S01E01.mkv")):
        lib.db.execute("INSERT INTO media (id, path, kind, title, size, mtime, seen) VALUES (?,?,'episode','x',1,0,0)", (i, p))
    assert subsya.match(lib, "/jellyfin/tv/B/S01E01.mkv") == 2
    assert subsya.match(lib, "/jellyfin/tv/B/S01E09.mkv") is None

def test_ficha_says_which_subtitles_it_has(tmp_path):
    from subman.web import App as Web
    app, urgent = _setup(tmp_path, 1)
    target = tmp_path / "S01E01.es.srt"
    target.write_text("x")
    urgent.library().set_subtitle(1, "es", str(target), "opensubtitles:r", "ok")
    app.urgent = urgent
    with mock.patch.object(subsya, "from_jellyfin", return_value=([1], "HP E1")):
        assert Web.tv_subs(app, {"admin": True}, "abc")["langs"] == ["es"]
        target.unlink()
        assert Web.tv_subs(app, {"admin": True}, "abc")["langs"] == []
