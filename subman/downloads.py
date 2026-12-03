"""Descargas: lo que está en «Por conseguir» se busca en Phono, se pide al bot y se coloca en la biblioteca.

Cada cosa pasa por estos pasos (``state``):

* ``cola``        esperando su turno (va de una en una, con una pausa entre pedido y pedido);
* ``buscando``    en Phono, por el número de TheMovieDB;
* ``pidiendo``    al bot de Telegram (anuncio incluido);
* ``manual``      el bot no aceptó la pulsación automática: pulsa tú los botones en Telegram;
* ``descargando`` bajando el archivo;
* ``listo``       ya está en su carpeta («Título (Año) [tmdbid-N]/…» o «Serie/Season 01/…»);
* ``no-esta``     ni Phono ni tus canales la tienen (se vuelve a mirar cada día);
* ``error`` / ``cancelado``.

Una serie se pide por temporadas: Phono sólo tiene un botón por temporada (con todos sus capítulos).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from . import audio, discover, phono
from .identify import folder_name, safe_name
from .library import LANG_ALIASES, VIDEO_EXT, episode_numbers
from .series import _season_folder, episode_name
from .tmdb import TMDb

log = logging.getLogger(__name__)
ACTIVE = ("buscando", "pidiendo", "manual", "descargando")
RETRY_MISSING = 4 * 3600  # lo que aún no está se vuelve a buscar solo, varias veces al día

SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,            -- movie | tv
    tmdb INTEGER NOT NULL,
    season INTEGER,                -- series: la temporada (NULL = todavía no se sabe cuáles hay)
    title TEXT NOT NULL,
    year INTEGER,
    state TEXT NOT NULL,
    detail TEXT,                   -- en palabras: qué está haciendo o qué falló
    file TEXT,                     -- el archivo elegido en Phono
    size INTEGER,
    done INTEGER,                  -- bytes bajados
    dest TEXT,                     -- JSON: dónde quedaron los videos
    how TEXT,                      -- auto | manual
    created REAL,
    updated REAL,
    retry REAL,                    -- no-esta / error: cuándo volver a intentarlo
    bot TEXT,                      -- el bot de Telegram en el que hay que pulsar el anuncio
    got TEXT,                      -- JSON: archivos ya recibidos del bot (para no volver a bajarlos)
    source TEXT,                   -- JSON {"channel": "t.me/…", "ids": [mensajes]} si viene de un canal
    seen TEXT,                     -- JSON {"bot": nombre, "ids": [mensajes]}: lo que el bot ya mandó (para retomar)
    swap TEXT                      -- JSON [rutas]: «Reemplazar por mejor calidad», las copias viejas que se quitan al llegar
);
"""


class Downloads:
    def __init__(self, lib, cfg: dict):
        self.db = lib.db
        self.cfg = cfg
        self.db.executescript(SCHEMA)
        self.db.executescript(discover.SCHEMA)  # «Por conseguir» vive ahí
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(downloads)")}
        for col in ("bot", "got", "source", "seen", "swap"):  # bases de antes
            if col not in cols:
                self.db.execute(f"ALTER TABLE downloads ADD COLUMN {col} TEXT")
                self.db.commit()

    # --- la cola ------------------------------------------------------------------------
    def rows(self) -> list[dict]:
        out = []
        for r in self.db.execute("SELECT d.*, x.info AS dinfo FROM downloads d LEFT JOIN discover x ON x.kind=d.kind AND x.tmdb=d.tmdb"
                                 " ORDER BY d.created DESC, d.season"):
            row = dict(r)
            info = json.loads(row.pop("dinfo") or "{}")  # la carátula, si la viste en Descubrir
            row["poster"], row["backdrop"] = info.get("poster"), info.get("backdrop")
            out.append(row)
        return out

    def get(self, row_id: int) -> dict | None:
        r = self.db.execute("SELECT * FROM downloads WHERE id=?", (row_id,)).fetchone()
        return dict(r) if r else None

    def has(self, kind: str, tmdb: int, cancelled: bool = False) -> bool:
        """¿Ya se está pidiendo (o se pidió)? Con ``cancelled`` también cuentan las que cancelaste."""
        q = "SELECT 1 FROM downloads WHERE kind=? AND tmdb=?" + ("" if cancelled else " AND state!='cancelado'")
        return self.db.execute(q, (kind, tmdb)).fetchone() is not None

    def seasons_in(self, tmdb: int) -> set[int]:
        """Temporadas de una serie que ya están en Descargas (sin contar las canceladas)."""
        return {r[0] for r in self.db.execute("SELECT season FROM downloads WHERE kind='tv' AND tmdb=? "
                                              "AND state!='cancelado' AND season IS NOT NULL AND COALESCE(how,'')!='audio-es'", (tmdb,))}

    def add(self, kind: str, tmdb: int, title: str, year: int | None, how: str = "manual",
            season: int | None = None) -> int:
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO downloads (kind, tmdb, season, title, year, state, detail, how, created, updated) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)", (kind, int(tmdb), season, title, year, "cola", "", how, now, now))
        self.db.commit()
        return cur.lastrowid

    def copies(self, tmdb: int, titles: list[str], year: int | None) -> list[str]:
        """Los videos de esa película que ya tienes (por su [tmdbid-N] o por título y año)."""
        names = {discover._norm(t) for t in titles if t} - {""}
        out = []
        for r in self.db.execute("SELECT path, title, year FROM media WHERE kind='movie'"):
            m = discover._TMDBID.search(r["path"])
            if (m and int(m.group(1)) == int(tmdb)) or (not m and discover._norm(r["title"]) in names
                                                         and (not year or not r["year"] or abs(r["year"] - year) <= 1)):
                if os.path.exists(r["path"]):
                    out.append(r["path"])
        return out

    def has_message(self, link: str, mid: int) -> bool:
        """¿Ese mensaje de un canal ya está en Descargas?"""
        for (src,) in self.db.execute("SELECT source FROM downloads WHERE source IS NOT NULL"):
            s = json.loads(src)
            if s.get("channel") == link and mid in s.get("ids", []):
                return True
        return False

    def set(self, row_id: int, **kw) -> None:
        kw["updated"] = time.time()
        cols = ", ".join(f"{k}=?" for k in kw)
        self.db.execute(f"UPDATE downloads SET {cols} WHERE id=?", (*kw.values(), row_id))
        self.db.commit()

    def next(self) -> dict | None:
        r = self.db.execute("SELECT * FROM downloads WHERE state='cola' OR (state IN ('no-esta','error') "
                            "AND retry IS NOT NULL AND retry<?) ORDER BY created, season LIMIT 1",
                            (time.time(),)).fetchone()
        return dict(r) if r else None

    def today(self) -> int:
        """Pedidos al bot en las últimas 24 horas (para no pasarse)."""
        return self.db.execute("SELECT COUNT(*) FROM downloads WHERE file IS NOT NULL AND updated>?",
                               (time.time() - 86400,)).fetchone()[0]

    def wanted(self) -> list[dict]:
        """Lo que pusiste a propósito en tu lista («No la tengo» / «Agregar a mi lista»)."""
        out = []
        for r in self.db.execute("SELECT kind, tmdb, info FROM discover WHERE have=0"):
            info = json.loads(r["info"] or "{}")
            out.append({"kind": r["kind"], "tmdb": r["tmdb"], "title": info.get("title") or "",
                        "original": info.get("original") or "", "year": info.get("year")})
        return out

    # --- un pedido ----------------------------------------------------------------------
    def find(self, row: dict, api: phono.Phono, db: TMDb) -> dict | None:
        """La ficha de Phono, buscando por el título en español, el original y el de TheMovieDB."""
        info = db.tv(row["tmdb"]) if row["kind"] == "tv" else db.movie(row["tmdb"])
        titles = [row["title"], info.get("original"), info.get("name")]
        seen = []
        for t in titles:
            if t and t not in seen:
                seen.append(t)
        return api.find(row["kind"], row["tmdb"], seen, row["year"] or info.get("year"))

    def target(self, row: dict, video: Path, db: TMDb, ep: tuple[int, int] | None = None) -> Path:
        """Dónde va en la biblioteca: la carpeta que entiende Jellyfin. ``ep``: (temporada, capítulo) que dice
        el mensaje del canal, por si el nombre del archivo no lo dice."""
        d = self.cfg["downloads"]
        if row["kind"] == "movie":
            m = db.movie(row["tmdb"])
            title, year = m["name"] or row["title"], m["year"] or row["year"]
            stem = safe_name(title) + (f" ({year})" if year else "")
            root = d.get("es_movies_dir") if m.get("lang") == "es" else ""
            return Path(root or d["movies_dir"]) / folder_name(title, year, str(row["tmdb"]), None) / (stem + video.suffix.lower())
        show = db.tv(row["tmdb"])
        root = ""
        if REALITY in (show.get("genre_ids") or []):
            root = d.get("realitys_dir")
        if not root and show.get("lang") == "es":
            root = d.get("es_series_dir")
        base = Path(root or d["series_dir"]) / folder_name(show["name"] or row["title"], show["year"], str(row["tmdb"]), None)
        found = episode_numbers(video)
        if not found and ep:
            found = (ep[0], ep[1], len(video.stem), len(video.stem))
        ep = found
        season = ep[0] if ep else row["season"] or 1
        folder = base / _season_folder(season)
        if not ep:
            return folder / video.name
        try:
            titles = db.season(row["tmdb"], season)
        except Exception as e:
            log.info("TheMovieDB: títulos de la temporada %s: %s", season, e)
            titles = {}
        last = None
        m = re.match(r"^-?[Ee](\d{1,3})(?!\d)", video.stem[ep[3]:])  # «S01E01E02»: dos capítulos
        if m and ep[1] < int(m.group(1)) <= ep[1] + 3:
            last = int(m.group(1))
        return folder / (episode_name(show, season, ep[1], last, titles) + video.suffix.lower())


    def show_folder(self, row: dict, db: TMDb) -> Path:
        """La carpeta de la serie: la que ya tengas (aunque no lleve [tmdbid]) o una nueva como en ``target``."""
        new = self.target(row, Path("x.mkv"), db).parent.parent
        want = [w for w in (row["title"], db.tv(row["tmdb"]).get("name")) if w]
        for root in {new.parent, *(Path(self.cfg["downloads"].get(k) or "") for k in ("realitys_dir", "series_dir", "es_series_dir"))}:
            if not str(root) or not root.is_dir():
                continue
            for d in root.iterdir():
                name = re.sub(r"\s*[\[(].*$", "", d.name).strip().lower()
                if d.is_dir() and any(name == safe_name(w).lower() for w in want):
                    return d
        return new

    def labeled_target(self, row: dict, video: Path, db: TMDb, season: int, label: str) -> Path | None:
        """Realitys de canal: «Serie - S11E25 - Capitulo 16» con el siguiente número libre de la temporada
        (los debates y el casting también cuentan). None si ese «Capitulo 16» ya está."""
        folder = self.show_folder(row, db) / _season_folder(season)
        prefix, top = None, 0
        for f in folder.iterdir() if folder.is_dir() else []:
            ep = episode_numbers(f) if f.suffix.lower() in VIDEO_EXT else None
            if not ep:
                continue
            if f.stem[ep[3]:].strip(" -").lower().replace("í", "i") == label.lower():
                return None
            top = max(top, ep[1])
            prefix = prefix or f.stem[:ep[2]].rstrip(" -")
        prefix = prefix or safe_name(db.tv(row["tmdb"]).get("name") or row["title"])
        return folder / f"{prefix} - S{season:02d}E{top + 1:02d} - {label}{video.suffix.lower()}"


REALITY = 10764  # género «Reality» de TheMovieDB (Love Island, Gran Hermano…)


def place(src: Path, dest: Path) -> Path:
    """Mueve el video a su sitio sin pisar nada (si ya existe, «- 2», «- 3»…)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    final, n = dest, 2
    while final.exists():
        final = dest.with_name(f"{dest.stem} - {n}{dest.suffix}")
        n += 1
    shutil.move(str(src), str(final))
    return final


def extract_subs(video: Path, langs: list[str]) -> list[Path]:
    """Saca a un .srt los subtítulos de texto que trae el MKV en tus idiomas («Película.spa.srt»);
    luego el trabajo de siempre los comprueba contra el audio y deja el bueno como .es.srt."""
    out = []
    try:
        info = audio.probe(video)
    except Exception as e:
        log.info("%s: no se pudo mirar por dentro: %s", video.name, e)
        return out
    count: dict[str, int] = {}
    for s in info.get("streams", []):
        if s.get("codec_type") != "subtitle" or s.get("codec_name") not in audio.TEXT_SUB_CODECS:
            continue
        tag = (s.get("tags", {}).get("language") or "").lower()
        lang = next((code for code, aliases in LANG_ALIASES.items() if tag in aliases), None)
        if lang not in langs:
            continue
        n = count[lang] = count.get(lang, -1) + 1
        tag = "spa" if lang == "es" else lang  # .spa: para que no se confunda con el .es.srt ya comprobado
        dest = video.with_name(f"{video.stem}.{tag}{'.' + str(n) if n else ''}.srt")
        if dest.exists():
            continue
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-map", f"0:{s['index']}",
                            "-f", "srt", str(dest)], capture_output=True)
        if r.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
            out.append(dest)
            log.info("%s: subtítulo %s sacado del video", video.name, lang)
        elif dest.exists():
            dest.unlink()
    return out


def videos(paths: list[Path]) -> list[Path]:
    return [p for p in paths if p.suffix.lower() in VIDEO_EXT]


def free_gb(path: str) -> float:
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return shutil.disk_usage(p).free / 2**30
    except OSError:
        return float("inf")


def cleanup(folder: Path) -> None:
    """Quita los .part que quedaron a medias (al reiniciar)."""
    if folder.is_dir():
        for p in folder.glob("*.part"):
            try:
                os.unlink(p)
            except OSError:
                pass


# --- Audio en español: añadir la pista de otra versión al archivo que ya tienes ---------------
def _spanish(s: dict) -> bool:
    t = s.get("tags") or {}
    txt = " ".join(str(t.get(k) or "") for k in ("language", "title", "handler_name")).lower()
    return (t.get("language") or "").lower() in LANG_ALIASES["es"] or any(
        w in txt for w in ("spanish", "español", "espanol", "latino", "castellano"))


def has_spanish_audio(path: Path) -> bool:
    try:
        return any(_spanish(s) for s in audio.audio_streams(audio.probe(path)))
    except Exception:
        return False


def add_spanish_audio(orig: Path, donor: Path, tolerance: float = 2.5) -> str:
    """Mete la pista en español de ``donor`` en ``orig`` (sin tocar video ni subtítulos).
    Devuelve "ok" o el motivo por el que no se hizo. Sólo si las duraciones cuadran."""
    try:
        a, b = audio.probe(orig), audio.probe(donor)
    except Exception as e:
        return f"no pude leer los archivos ({e})"
    if any(_spanish(s) for s in audio.audio_streams(a)):
        return "ya tenía audio en español"
    tracks = audio.audio_streams(b)
    es = [n for n, s in enumerate(tracks) if _spanish(s)]
    if not es:
        return "la versión bajada no trae audio en español"
    da, db_ = float(a["format"].get("duration") or 0), float(b["format"].get("duration") or 0)
    if not da or not db_ or abs(da - db_) > tolerance:
        return f"no cuadra la duración ({da / 60:.1f} min frente a {db_ / 60:.1f} min)"
    n_audio = len(audio.audio_streams(a))
    tmp = orig.with_name(orig.stem + ".con-es" + (orig.suffix if orig.suffix.lower() == ".mkv" else ".mkv"))
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(orig), "-i", str(donor), "-map", "0", "-map", f"1:a:{es[0]}",
           "-c", "copy", f"-metadata:s:a:{n_audio}", "language=spa", f"-metadata:s:a:{n_audio}", "title=Español",
           "-disposition:a:" + str(n_audio), "0", str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < orig.stat().st_size:
        tmp.unlink(missing_ok=True)
        return "ffmpeg no pudo juntarlos: " + (r.stderr or "")[-200:]
    final = orig.with_suffix(tmp.suffix)
    os.replace(tmp, final)
    if final != orig:
        orig.unlink(missing_ok=True)
    return "ok"
