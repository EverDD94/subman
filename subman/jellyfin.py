"""Aviso a Jellyfin para que vuelva a mirar la biblioteca y encuentre los subtítulos nuevos."""
from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)


def _headers(api_key: str) -> dict:
    return {"Authorization": f'MediaBrowser Token="{api_key}"', "X-Emby-Token": api_key}


def test(url: str, api_key: str) -> dict:
    r = requests.get(url.rstrip("/") + "/System/Info", headers=_headers(api_key), timeout=10)
    r.raise_for_status()
    info = r.json()
    return {"name": info.get("ServerName", ""), "version": info.get("Version", "")}


def refresh(url: str, api_key: str) -> None:
    r = requests.post(url.rstrip("/") + "/Library/Refresh", headers=_headers(api_key), timeout=30)
    r.raise_for_status()
    log.info("Jellyfin: pedido que vuelva a escanear la biblioteca")


def movies(url: str, api_key: str) -> list[dict]:
    """Todas las películas que conoce Jellyfin, con sus identificadores (TMDb/IMDb) y archivos."""
    base = url.rstrip("/")
    params = {"Recursive": "true", "IncludeItemTypes": "Movie", "Fields": "Path,ProviderIds,MediaSources,OriginalTitle",
              "EnableImages": "false", "EnableUserData": "false"}
    try:
        r = requests.get(base + "/Items", headers=_headers(api_key), params=params, timeout=60)
        r.raise_for_status()
        items = r.json().get("Items", [])
    except requests.RequestException:
        items = []
    if not items:  # versiones antiguas: hace falta pedirlo en nombre de un usuario
        users = requests.get(base + "/Users", headers=_headers(api_key), timeout=30)
        users.raise_for_status()
        admins = [u for u in users.json() if u.get("Policy", {}).get("IsAdministrator")] or users.json()
        if not admins:
            return []
        r = requests.get(f"{base}/Users/{admins[0]['Id']}/Items", headers=_headers(api_key), params=params, timeout=60)
        r.raise_for_status()
        items = r.json().get("Items", [])
    out = []
    for it in items:
        paths = [s["Path"] for s in it.get("MediaSources") or [] if s.get("Path")]
        if not paths and it.get("Path"):
            paths = [it["Path"]]
        ids = {k.lower(): v for k, v in (it.get("ProviderIds") or {}).items() if v}
        out.append({"id": it.get("Id"), "name": it.get("Name", ""), "original": it.get("OriginalTitle", ""),
                    "year": it.get("ProductionYear"),
                    "tmdb": ids.get("tmdb"), "imdb": ids.get("imdb"), "paths": paths})
    return out


def search_movie(url: str, api_key: str, name: str, year: int | None = None, item_id: str | None = None,
                 language: str = "es") -> list[dict]:
    """Busca una película con los proveedores de Jellyfin (TheMovieDB...), como «Identificar»."""
    info = {"Name": name, "MetadataLanguage": language}
    if year:
        info["Year"] = year
    body = {"SearchInfo": info, "IncludeDisabledProviders": True}
    if item_id:
        body["ItemId"] = item_id
    r = requests.post(url.rstrip("/") + "/Items/RemoteSearch/Movie", headers=_headers(api_key), json=body, timeout=60)
    r.raise_for_status()
    out = []
    for it in r.json():
        ids = {k.lower(): v for k, v in (it.get("ProviderIds") or {}).items() if v}
        if not (ids.get("tmdb") or ids.get("imdb")):
            continue
        out.append({"name": it.get("Name", ""), "year": it.get("ProductionYear"), "tmdb": ids.get("tmdb"),
                    "imdb": ids.get("imdb"), "image": it.get("ImageUrl") or "",
                    "overview": (it.get("Overview") or "")[:300]})
    return out


def _items(base: str, api_key: str, params: dict) -> list[dict]:
    """``/Items`` y, en versiones antiguas que lo piden, en nombre del primer administrador."""
    try:
        r = requests.get(base + "/Items", headers=_headers(api_key), params=params, timeout=60)
        r.raise_for_status()
        items = r.json().get("Items", [])
    except requests.RequestException:
        items = []
    if items:
        return items
    users = requests.get(base + "/Users", headers=_headers(api_key), timeout=30)
    users.raise_for_status()
    admins = [u for u in users.json() if u.get("Policy", {}).get("IsAdministrator")] or users.json()
    if not admins:
        return []
    r = requests.get(f"{base}/Users/{admins[0]['Id']}/Items", headers=_headers(api_key), params=params, timeout=60)
    r.raise_for_status()
    return r.json().get("Items", [])


def latest(url: str, api_key: str, limit: int = 300) -> list[dict]:
    """Lo último que se añadió (películas y capítulos), con el número de TheMovieDB de la película o de la serie."""
    base = url.rstrip("/")
    items = _items(base, api_key, {"Recursive": "true", "IncludeItemTypes": "Movie,Episode", "SortBy": "DateCreated",
                                   "SortOrder": "Descending", "Limit": str(limit), "Fields": "ProviderIds",
                                   "EnableImages": "false", "EnableUserData": "false"})
    series_ids = {it["SeriesId"] for it in items if it.get("Type") == "Episode" and it.get("SeriesId")}
    tmdb_of: dict[str, str] = {}
    if series_ids:
        for s in _items(base, api_key, {"Ids": ",".join(series_ids), "Fields": "ProviderIds", "EnableImages": "false"}):
            ids = {k.lower(): v for k, v in (s.get("ProviderIds") or {}).items() if v}
            if ids.get("tmdb"):
                tmdb_of[s["Id"]] = ids["tmdb"]
    out = []
    for it in items:
        ids = {k.lower(): v for k, v in (it.get("ProviderIds") or {}).items() if v}
        out.append({"id": it.get("Id"), "type": it.get("Type"), "name": it.get("Name", ""), "tmdb": ids.get("tmdb"),
                    "series": it.get("SeriesName", ""), "series_tmdb": tmdb_of.get(it.get("SeriesId", "")),
                    "season": it.get("ParentIndexNumber"), "episode": it.get("IndexNumber")})
    return out


def series(url: str, api_key: str) -> list[dict]:
    """Las series de Jellyfin con su número de TheMovieDB y el último capítulo que hay (temporada, capítulo)."""
    base = url.rstrip("/")
    top: dict[str, tuple] = {}  # serie → (temporada, capítulo) más alto que hay
    for it in _items(base, api_key, {"Recursive": "true", "IncludeItemTypes": "Episode", "EnableImages": "false",
                                     "EnableUserData": "false"}):
        se, ep = it.get("ParentIndexNumber"), it.get("IndexNumber")
        if it.get("SeriesId") and isinstance(se, int) and se > 0 and isinstance(ep, int):
            top[it["SeriesId"]] = max(top.get(it["SeriesId"], (0, 0)), (se, ep))
    out = []
    for it in _items(base, api_key, {"Recursive": "true", "IncludeItemTypes": "Series", "Fields": "ProviderIds,OriginalTitle",
                                     "EnableImages": "false", "EnableUserData": "false"}):
        ids = {k.lower(): v for k, v in (it.get("ProviderIds") or {}).items() if v}
        out.append({"name": it.get("Name", ""), "original": it.get("OriginalTitle", ""), "tmdb": ids.get("tmdb"),
                    "season": top.get(it.get("Id"), (0, 0))})
    return out


def watched(url: str, api_key: str) -> list[dict]:
    """Lo que se ha visto (de los administradores): películas terminadas y series con capítulos vistos.

    Devuelve [{"kind": "movie"|"tv", "tmdb": int, "n": capítulos vistos, "last": "fecha ISO"}], lo más reciente primero.
    """
    base = url.rstrip("/")
    users = requests.get(base + "/Users", headers=_headers(api_key), timeout=30)
    users.raise_for_status()
    people = [u for u in users.json() if u.get("Policy", {}).get("IsAdministrator")] or users.json()
    params = {"Recursive": "true", "IncludeItemTypes": "Movie,Episode", "Filters": "IsPlayed",
              "Fields": "ProviderIds", "EnableImages": "false", "EnableUserData": "true",
              "SortBy": "DatePlayed", "SortOrder": "Descending", "Limit": "2000"}
    acc: dict[tuple, dict] = {}
    series: dict[str, dict] = {}
    for u in people[:3]:
        r = requests.get(f"{base}/Users/{u['Id']}/Items", headers=_headers(api_key), params=params, timeout=60)
        r.raise_for_status()
        for it in r.json().get("Items", []):
            last = (it.get("UserData") or {}).get("LastPlayedDate") or ""
            if it.get("Type") == "Episode" and it.get("SeriesId"):
                s = series.setdefault(it["SeriesId"], {"n": 0, "last": ""})
                s["n"] += 1
                s["last"] = max(s["last"], last)
                continue
            ids = {k.lower(): v for k, v in (it.get("ProviderIds") or {}).items() if v}
            if str(ids.get("tmdb", "")).isdigit():
                k = ("movie", int(ids["tmdb"]))
                e = acc.setdefault(k, {"kind": "movie", "tmdb": k[1], "n": 1, "last": ""})
                e["last"] = max(e["last"], last)
    if series:
        sids = list(series)
        for i in range(0, len(sids), 100):
            for s in _items(base, api_key, {"Ids": ",".join(sids[i:i + 100]), "Fields": "ProviderIds", "EnableImages": "false"}):
                ids = {k.lower(): v for k, v in (s.get("ProviderIds") or {}).items() if v}
                if str(ids.get("tmdb", "")).isdigit() and s.get("Id") in series:
                    k = ("tv", int(ids["tmdb"]))
                    e = acc.setdefault(k, {"kind": "tv", "tmdb": k[1], "n": 0, "last": ""})
                    e["n"] += series[s["Id"]]["n"]
                    e["last"] = max(e["last"], series[s["Id"]]["last"])
    return sorted(acc.values(), key=lambda e: e["last"], reverse=True)
