"""«Pedir subtítulos»: lo que pides desde una ficha se busca antes que nada.

Un hilo aparte atiende los pedidos (el más reciente primero). Mientras haya pedidos, la pasada
general no empieza videos nuevos; y lo pedido no se frena aunque alguien esté viendo Jellyfin.
Al terminar se avisa: campanita, notificación al móvil y mensaje en la tele.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
from pathlib import Path

from . import config, freno, friends, jellyfin, jfadmin, manager, providers, verify

log = logging.getLogger(__name__)
QUOTA_RETRY = 3 * 3600  # sin descargas por hoy: volver a probar al rato

SCHEMA = """
CREATE TABLE IF NOT EXISTS subreq (
    id INTEGER PRIMARY KEY, label TEXT, media TEXT NOT NULL, pos INTEGER DEFAULT 0,
    renew INTEGER DEFAULT 0, user_id TEXT, device TEXT, state TEXT, found INTEGER DEFAULT 0,
    review INTEGER DEFAULT 0, missing INTEGER DEFAULT 0, native INTEGER DEFAULT 0, waiting TEXT DEFAULT '[]',
    told_wait INTEGER DEFAULT 0, message TEXT, created REAL, updated REAL, retry REAL
);
"""
# Volver a empezar un pedido: lo que ya quedó bien se salta solo.
RESTART = "pos=0, found=0, review=0, missing=0, native=0, waiting='[]', renew=0"


class Urgent:
    def __init__(self, app):
        self.app = app
        self.wake = threading.Event()
        self.busy = False           # hay un pedido buscándose ahora: la pasada general espera
        self.current: int | None = None
        self._held: set[int] = set()
        self._cond = threading.Condition()

    def library(self, cfg=None):
        lib = self.app.library(cfg)
        lib.db.executescript(SCHEMA)
        return lib

    # --- para que la pasada general no toque a la vez el mismo video ---
    @contextlib.contextmanager
    def hold(self, media_id: int):
        with self._cond:
            while media_id in self._held:
                self._cond.wait(1)
            self._held.add(media_id)
        try:
            yield
        finally:
            with self._cond:
                self._held.discard(media_id)
                self._cond.notify_all()

    def give_way(self) -> None:
        while self.busy:
            time.sleep(1)

    # --- pedir ---
    def ask(self, media_ids: list[int], label: str, user_id: str = "", device: str = "", renew: bool = False) -> dict:
        if not media_ids:
            return {"ok": False, "error": "no encuentro ese video en Videotecario (¿acaba de llegar?)"}
        lib = self.library()
        now = time.time()
        ids = json.dumps(media_ids)
        row = lib.db.execute("SELECT id, state FROM subreq WHERE media=? AND state IN ('cola','buscando','esperando')",
                             (ids,)).fetchone()
        if row:  # ya estaba pedido: pasa otra vez al frente
            if row["state"] == "esperando":
                lib.db.execute(f"UPDATE subreq SET state='cola', {RESTART} WHERE id=?", (row["id"],))
            lib.db.execute("UPDATE subreq SET created=?, retry=NULL WHERE id=?", (now, row["id"]))
            rid = row["id"]
        else:
            rid = lib.db.execute("INSERT INTO subreq (label, media, renew, user_id, device, state, created, updated) "
                                 "VALUES (?,?,?,?,?,'cola',?,?)",
                                 (label, ids, int(renew), user_id, device, now, now)).lastrowid
        lib.db.commit()
        log.info("subtítulos pedidos: %s (%d videos)", label, len(media_ids))
        self.wake.set()
        return {"ok": True, "request": rid, "total": len(media_ids)}

    def status(self, media_ids: list[int]) -> dict | None:
        """El pedido más reciente que incluye alguno de estos videos."""
        lib = self.library()
        want = set(media_ids)
        for r in lib.db.execute("SELECT * FROM subreq ORDER BY created DESC LIMIT 200"):
            ids = json.loads(r["media"])
            if want & set(ids) and (r["state"] != "listo" or want >= set(ids)):
                return self._public(r)
        return None

    def recent(self) -> list[dict]:
        lib = self.library()
        return [self._public(r) for r in lib.db.execute("SELECT * FROM subreq ORDER BY created DESC LIMIT 20")]

    def _public(self, r) -> dict:
        total = len(json.loads(r["media"]))
        return {"id": r["id"], "label": r["label"], "state": r["state"], "total": total,
                "done": total if r["state"] == "listo" else r["pos"], "message": r["message"] or ""}

    # --- el trabajo ---
    def worker(self) -> None:
        freno.urgent()
        while True:
            try:
                if self.step():
                    continue
            except Exception:
                log.exception("pedidos de subtítulos")
                time.sleep(30)
            self.busy = False
            self.wake.wait(60)
            self.wake.clear()

    def step(self) -> bool:
        """Atiende un video del pedido más reciente. False = no hay nada que hacer."""
        cfg = self.app.cfg()
        if config.blocking(cfg):
            return False
        lib = self.library(cfg)
        r = lib.db.execute("SELECT * FROM subreq WHERE state IN ('cola','buscando') OR (state='esperando' AND retry<=?) "
                           "ORDER BY created DESC LIMIT 1", (time.time(),)).fetchone()
        if not r:
            return False
        self.busy = True
        if r["state"] == "esperando":  # ya debería haber descargas otra vez
            lib.db.execute(f"UPDATE subreq SET {RESTART}, retry=NULL WHERE id=?", (r["id"],))
            r = lib.db.execute("SELECT * FROM subreq WHERE id=?", (r["id"],)).fetchone()
        r = dict(r)
        ids = json.loads(r["media"])
        lib.db.execute("UPDATE subreq SET state='buscando', updated=? WHERE id=?", (time.time(), r["id"]))
        lib.db.commit()
        waiting = json.loads(r["waiting"])
        if r["pos"] < len(ids):
            mid = ids[r["pos"]]
            self.current = mid
            try:
                with self.hold(mid):
                    result = self.search(cfg, lib, mid, bool(r["renew"]))
            except Exception:
                log.exception("pedido de subtítulos: video %s", mid)
                result = "missing"
            self.current = None
            if result == "waiting":
                waiting.append(mid)
            else:
                r[result] += 1
            r["pos"] += 1
            lib.db.execute("UPDATE subreq SET pos=?, found=?, review=?, missing=?, native=?, waiting=?, updated=? "
                           "WHERE id=?", (r["pos"], r["found"], r["review"], r["missing"], r["native"],
                                          json.dumps(waiting), time.time(), r["id"]))
            lib.db.commit()
        if r["pos"] >= len(ids):
            self.finish(cfg, lib, r, waiting)
        return True

    def search(self, cfg: dict, lib, media_id: int, renew: bool) -> str:
        """found | review | missing | native | waiting"""
        found = lib.media("id=?", (media_id,))
        if not found or not os.path.exists(found[0].path):
            return "missing"
        media = found[0]
        settings = config.settings(cfg, self.app.config_path)
        kept = {}  # lo que tenía, por si no aparece nada mejor
        for lang in settings.languages:
            row = lib.subtitle_status(media.id, lang)
            if not row or (row["detail"] or "").startswith(manager.NATIVE_DETAIL):
                continue
            path = Path(row["path"]) if row["path"] else None
            if row["status"] == verify.OK and path and path.exists():
                if not renew:
                    continue
                kept[lang] = (path, path.read_bytes(), dict(row))
                manager._move(path, settings.trash_dir, settings, "pediste otro")
                if row["source"] and not row["source"].startswith("local:"):
                    lib.reject(media.id, lang, row["source"])
            lib.reset(media.id, lang)  # sin esperar al próximo reintento
        results = {}
        try:
            results = manager.process(media, lib, providers.load(config.active_providers(cfg)), settings)
        finally:
            lang = settings.languages[0]
            row = lib.subtitle_status(media.id, lang)
            got = bool(row and row["path"] and Path(row["path"]).exists() and row["status"] in (verify.OK, verify.REVIEW))
            for k, (path, data, old) in kept.items():
                now = lib.subtitle_status(media.id, k)
                if not (now and now["path"] and Path(now["path"]).exists()):
                    path.write_bytes(data)
                    lib.set_subtitle(media.id, k, str(path), old["source"], old["status"], old["detail"])
        if lang in kept and not got:
            return "missing"
        if row and (row["detail"] or "").startswith(manager.NATIVE_DETAIL):
            return "native"
        if got:
            return "found" if row["status"] == verify.OK else "review"
        return "waiting" if results.get(lang) == "esperando descargas" else "missing"

    # --- avisar ---
    @staticmethod
    def message(r: dict, total: int, waiting: int) -> str:
        label = r["label"]
        if total == 1 and not waiting:
            if r["found"]:
                return f"Ya están los subtítulos de {label}."
            if r["review"]:
                return f"Ya hay subtítulos de {label}, pero no encajan perfecto: revísalos."
            if r["native"]:
                return f"{label} ya está en español, no necesita subtítulos."
            return f"No encontré subtítulos buenos para {label}. Si ya tenía unos, se quedan."
        parts = [f"{n} {t}" for n, t in ((r["found"], "listos"), (r["review"], "para revisar"),
                                         (r["missing"], "sin encontrar"), (r["native"], "ya en español"),
                                         (waiting, "esperando descargas (seguiré solo)")) if n]
        return f"Subtítulos de {label}: " + ", ".join(parts) + "."

    def finish(self, cfg: dict, lib, r: dict, waiting: list[int]) -> None:
        text = self.message(r, len(json.loads(r["media"])), len(waiting))
        state = "esperando" if waiting else "listo"
        lib.db.execute("UPDATE subreq SET state=?, message=?, retry=?, told_wait=?, updated=? WHERE id=?",
                       (state, text, time.time() + QUOTA_RETRY if waiting else None,
                        1 if waiting else r["told_wait"], time.time(), r["id"]))
        lib.db.commit()
        if waiting and r["told_wait"]:
            return  # ya se le dijo que falta cupo
        self.tell(cfg, r["user_id"], text)

    def tell(self, cfg: dict, user_id: str, text: str) -> None:
        jf = cfg.get("jellyfin", {})
        ready = bool(jf.get("url") and jf.get("api_key"))
        if ready:
            try:
                jellyfin.refresh(jf["url"], jf["api_key"])
            except Exception as e:
                log.warning("Jellyfin: no se pudo avisar: %s", e)
        try:
            n = self.app._notices()
            who = [user_id] if user_id else [u["id"] for u in n.users() if friends.is_admin(cfg, u["id"])]
            n.send(who, "Subtítulos", text, "/everflix")
        except Exception as e:
            log.warning("avisos: %s", e)
            who = [user_id] if user_id else []
        if not ready:
            return
        try:
            api = jfadmin.Jellyfin(cfg)
            mine = {w.replace("-", "") for w in who}
            for s in api.get("/Sessions", ActiveWithinSeconds=600) or []:
                uid = (s.get("UserId") or "").replace("-", "")
                if uid and (uid in mine or (not user_id and friends.is_admin(cfg, s["UserId"]))):
                    api.session_message(s["Id"], text, "Videotecario")
        except Exception as e:
            log.warning("subtítulos: no se pudo avisar en la tele: %s", e)


def match(lib, path: str) -> int | None:
    """El video de Videotecario que corresponde a una ruta de Jellyfin (las carpetas se montan distinto)."""
    parts = path.replace("\\", "/").split("/")
    name = parts[-1]
    best, score = None, 0
    for m in lib.media("path LIKE ?", (f"%{name}",)):
        mine = m.path.replace("\\", "/").split("/")
        n = 0
        while n < min(len(mine), len(parts)) and mine[-1 - n] == parts[-1 - n]:
            n += 1
        if n > score:
            best, score = m.id, n
    return best


def from_jellyfin(cfg: dict, lib, item_id: str) -> tuple[list[int], str]:
    """(videos, nombre) de una película, capítulo, temporada o serie de Jellyfin."""
    jf = cfg.get("jellyfin", {})
    if not (jf.get("url") and jf.get("api_key")):
        raise ValueError("falta Jellyfin en Ajustes")
    base = jf["url"].rstrip("/")
    it = (jellyfin._items(base, jf["api_key"], {"Ids": item_id, "Fields": "Path"}) or [None])[0]
    if not it:
        return [], ""
    kind, name = it.get("Type"), it.get("Name", "")
    if kind in ("Series", "Season"):
        eps = jellyfin._items(base, jf["api_key"], {"ParentId": item_id, "Recursive": "true",
                                                    "IncludeItemTypes": "Episode", "Fields": "Path"})
        eps.sort(key=lambda e: (e.get("ParentIndexNumber") or 0, e.get("IndexNumber") or 0))
        label = f"{it.get('SeriesName')} · {name}" if kind == "Season" else name
    else:
        eps = [it]
        label = (f"{it.get('SeriesName')} T{it.get('ParentIndexNumber')}E{it.get('IndexNumber')}"
                 if kind == "Episode" else name)
    ids = [match(lib, e["Path"]) for e in eps if e.get("Path")]
    return list(dict.fromkeys(i for i in ids if i)), label
