"""Subtítulos creados con IA: para los videos que no tienen subtítulo en ningún sitio.

Escucha el audio con Whisper (faster-whisper, en el procesador del NAS) y, si el audio no está en el
idioma pedido, traduce el texto con Gemini. Es lento (aprox. una película por hora), así que:

- sólo trabaja en el horario de Ajustes (por defecto de 0:00 a 8:00);
- mientras alguien ve algo en Jellyfin se congela (freno) y sigue cuando termina;
- cada video se intenta una vez (tabla ``ia_tried``); «Volver a procesar» lo vuelve a poner en cola.

Whisper corre en un proceso aparte (``python -m subman.iasubs video salida.json``) para que el freno
pueda congelarlo como a los ffmpeg y para que su memoria se libere al acabar.
"""
from __future__ import annotations

import json
import logging
import subprocess
import sys
import tempfile
import time
from pathlib import Path

log = logging.getLogger("subman.ia")

SCHEMA = """CREATE TABLE IF NOT EXISTS ia_tried (
    media_id INTEGER NOT NULL, lang TEXT NOT NULL, at REAL NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY (media_id, lang))"""

SOURCE = "ia:whisper"
NOTE = "creado con IA (escuchando el audio)"


def next_item(lib, langs: list[str]):
    """El video más reciente sin subtítulo (ya se buscó y no hay ninguno que cuadre) y sin probar con IA."""
    from .manager import NATIVE_DETAIL
    lib.db.executescript(SCHEMA)
    marks = ",".join("?" * len(langs))
    row = lib.db.execute(
        f"""SELECT s.media_id, s.lang FROM subtitle s JOIN media m ON m.id = s.media_id
            WHERE s.lang IN ({marks}) AND s.status IN ('pendiente', 'falla') AND COALESCE(s.attempts, 0) >= 1
              AND COALESCE(s.detail, '') NOT LIKE ? AND COALESCE(s.path, '') = ''
              AND NOT EXISTS (SELECT 1 FROM ia_tried t WHERE t.media_id = s.media_id AND t.lang = s.lang)
            ORDER BY m.mtime DESC LIMIT 1""",
        (*langs, f"%{NATIVE_DETAIL}%")).fetchone()
    if not row:
        return None
    found = lib.media("id = ?", (row[0],))
    return (found[0], row[1]) if found else None


def mark(lib, media_id: int, lang: str, result: str) -> None:
    lib.db.execute("INSERT OR REPLACE INTO ia_tried (media_id, lang, at, result) VALUES (?,?,?,?)",
                   (media_id, lang, time.time(), result))
    lib.db.commit()


def forget(lib, media_id: int) -> None:
    """«Volver a procesar»: que la IA lo pueda intentar otra vez."""
    lib.db.executescript(SCHEMA)
    lib.db.execute("DELETE FROM ia_tried WHERE media_id = ?", (media_id,))
    lib.db.commit()


def transcribe(video: str, model: str, models_dir: str) -> tuple[str, list]:
    """(idioma del audio, cues) escuchando el video. En un proceso aparte, congelable por el freno."""
    from . import freno
    from .subtitles import Cue
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.json"
        proc = subprocess.Popen(["nice", "-n", "19", sys.executable, "-m", "subman.iasubs", video, str(out),
                                 model, models_dir], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        freno.child(proc)
        try:
            _, err = proc.communicate()
        finally:
            freno.done(proc)
        if proc.returncode != 0 or not out.exists():
            tail = (err or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or ["sin detalle"]
            raise RuntimeError(f"Whisper no pudo con el video: {tail[0][:200]}")
        data = json.loads(out.read_text(encoding="utf-8"))
    return data["lang"], [Cue(c[0], c[1], c[2]) for c in data["cues"]]


def make(media, lang: str, cfg: dict, translator) -> str:
    """Crea el subtítulo. Devuelve la ruta guardada; lanza RuntimeError con el motivo si no se puede."""
    import dataclasses

    from . import subtitles
    from .manager import _target
    ia = cfg.get("ai_subs", {})
    heard, cues = transcribe(media.path, ia.get("model", "small"), ia.get("models_dir", "/config/modelos"))
    if len(cues) < 5:
        raise RuntimeError("no se oye casi nada que transcribir")
    if heard != lang:
        if not translator:
            raise RuntimeError(f"el audio está en «{heard}» y falta la clave de Gemini para traducirlo")
        texts = translator([c.text for c in cues], lang)
        cues = [dataclasses.replace(c, text=t) for c, t in zip(cues, texts)]
    target = _target(media, lang)
    subtitles.save(cues, target)
    return str(target)


def _main(video: str, out: str, model: str, models_dir: str) -> None:
    from faster_whisper import WhisperModel
    m = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=2, download_root=models_dir)
    segments, info = m.transcribe(video, vad_filter=True, beam_size=1)
    cues = [(round(s.start, 3), round(s.end, 3), s.text.strip()) for s in segments if s.text.strip()]
    Path(out).write_text(json.dumps({"lang": info.language, "cues": cues}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    _main(*sys.argv[1:5])
