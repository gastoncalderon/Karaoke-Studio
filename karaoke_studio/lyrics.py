"""Cliente mínimo de LRCLIB (letras sincronizadas gratuitas) y lector de .lrc."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

UA = "KaraokeStudio/1.0 (uso personal)"
BASE = "https://lrclib.net/api"
_TS = re.compile(r"\[(\d+):(\d+(?:[.,]\d+)?)\]")
_ENH = re.compile(r"<\d+:\d+(?:[.,]\d+)?>")


def _get(path, params=None, timeout=15):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def parse_lrc(text: str):
    """[(segundos, texto)] ordenado. Ignora etiquetas [ar:], [ti:], etc."""
    out = []
    for raw in (text or "").splitlines():
        stamps = _TS.findall(raw)
        if not stamps:
            continue
        body = _ENH.sub("", _TS.sub("", raw)).strip()
        for m, s in stamps:
            out.append((int(m) * 60 + float(s.replace(",", ".")), body))
    out.sort(key=lambda x: x[0])
    return out


def _norm(r):
    return {"id": r.get("id"), "title": r.get("trackName") or r.get("name") or "",
            "artist": r.get("artistName") or "", "album": r.get("albumName") or "",
            "duration": r.get("duration") or 0, "instrumental": bool(r.get("instrumental")),
            "synced": r.get("syncedLyrics") or "", "plain": r.get("plainLyrics") or ""}


def search(title: str, artist: str = ""):
    params = {"track_name": title}
    if artist:
        params["artist_name"] = artist
    res = _get("/search", params) or []
    if not res:
        res = _get("/search", {"q": f"{artist} {title}".strip()}) or []
    return [_norm(r) for r in res][:15]


def get(lrclib_id):
    r = _get(f"/get/{int(lrclib_id)}")
    return _norm(r) if r else None


def best(title: str, artist: str, duration: float):
    """Mejor candidata automática (prefiere sincronizada y duración parecida)."""
    if not title:
        return None
    cands = [c for c in search(title, artist) if not c["instrumental"]]

    def ok(c):
        return not duration or not c["duration"] or abs(c["duration"] - duration) <= 6

    for want_synced in (True, False):
        pool = [c for c in cands if ok(c) and (c["synced"] if want_synced else c["plain"])]
        if pool:
            pool.sort(key=lambda c: abs((c["duration"] or duration) - duration))
            return pool[0]
    return None
