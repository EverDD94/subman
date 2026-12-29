from pathlib import Path

from subman import manager, subtitles
from subman.library import Library, Media, sidecars

CA = ["Podràs passar, però atenció amb la cobdícia i l'ambició.", "Què és això? Jo no tinc res.",
      "Els nens de l'escola no et volen veure més per aquí.", "Doncs molt bé, gràcies per tot el que has fet."]
ES = ["Podrás pasar, pero cuidado con la codicia y la ambición.", "¿Qué es eso? Yo no tengo nada.",
      "Los niños de la escuela no te quieren ver más por aquí.", "Pues muy bien, gracias por todo lo que has hecho."]
GL = ["Non podes pasar, hai que ter moito coidado.", "Vostede tamén é unha boa persoa.",
      "Agora non teño tempo, grazas."]
PT = ["Você não pode passar, tenha muito cuidado.", "Então isso é uma coisa boa.", "Ele não está em casa."]


def _cues(lines):
    text = "".join(f"{i}\n00:00:{i % 60:02d},000 --> 00:00:{i % 60:02d},900\n{lines[i % len(lines)]}\n\n"
                   for i in range(1, 41))
    return subtitles.parse(text)


def test_detect():
    assert subtitles.detect_language(_cues(ES)) == "es"
    assert subtitles.detect_language(_cues(CA)) == "ca"
    assert subtitles.detect_language(_cues(GL)) == "gl"
    assert subtitles.detect_language(_cues(PT)) == "pt"


def test_repair(tmp_path):
    root = tmp_path / "Series"
    root.mkdir()
    video = root / "HP - S01E02.mp4"
    video.write_bytes(b"x")
    cfg = manager.Settings(languages=["es"], roots=[str(root)], trash_dir=str(tmp_path / "papelera"))
    lib = Library(tmp_path / "db.sqlite")
    media = Media(1, str(video), "episode", "HP", None, 1, 2, 1, None)
    target = video.with_name("HP - S01E02.es.srt")
    subtitles.save(_cues(CA), target)
    old = tmp_path / "papelera" / "Series"
    old.mkdir(parents=True)
    subtitles.save(_cues(ES), old / "HP - S01E02.spa.1.srt")
    lib.db.execute("INSERT INTO media (id, path, kind, title, size, mtime, seen) VALUES (1,?,?,?,1,0,0)",
                   (str(video), "episode", "HP"))
    lib.set_subtitle(1, "es", str(target), "local:HP - S01E02.spa.srt", "ok")
    manager._repair(media, lib, cfg)
    assert not target.exists() and lib.subtitle_status(1, "es") is None
    found = [p for _, p in sidecars(video)]
    assert [p.name for p in found] == ["HP - S01E02.spa.srt"]
    assert subtitles.detect_language(subtitles.load(found[0])) == "es"
