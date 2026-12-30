"""Lo descargado sale en Biblioteca al momento, sin esperar a la pasada."""
from __future__ import annotations

import tempfile
from pathlib import Path

from subman.web import App


def test_descarga_sale_en_biblioteca(tmp_path: Path):
    movies, outside = tmp_path / "Peliculas", tmp_path / "Otra"
    for d in (movies / "Amanecer (2026)", movies / "Vieja (2000)", outside):
        d.mkdir(parents=True)
    (tmp_path / "subman.toml").write_text(f'database = "{tmp_path}/s.db"\nlibrary = ["{movies}"]\n', encoding="utf-8")
    app = App(str(tmp_path / "subman.toml"))
    cfg = app.cfg()
    old = movies / "Vieja (2000)" / "Vieja (2000).mkv"
    old.write_bytes(b"x" * 200_000)
    app._dl_register(cfg, old)
    new = movies / "Amanecer (2026)" / "Amanecer (2026).mkv"
    new.write_bytes(b"y" * 200_000)
    app._dl_register(cfg, new)
    far = outside / "Fuera (2020).mkv"
    far.write_bytes(b"z" * 200_000)
    app._dl_register(cfg, far)
    paths = {i["path"] for i in app.library_list()["items"]}
    assert paths == {str(old), str(new)}, paths  # lo nuevo entra, lo anterior sigue, lo de fuera no

