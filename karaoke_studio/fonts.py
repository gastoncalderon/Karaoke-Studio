"""Fuentes disponibles para el video: las instaladas en la PC + las que el usuario agregue.

Se lee el nombre real de cada fuente (.ttf / .otf) desde el propio archivo, así la lista
incluye todo lo que tengas instalado en Windows, sin depender de una lista fija.
"""
import os
import re
import shutil
import struct
import threading
from pathlib import Path

from . import core

EXTS = {".ttf", ".otf"}
# Fuentes de iconos/símbolos: no sirven para escribir letras
SKIP = re.compile(r"wingdings|webdings|marlett|mdl2|fluent icons|^symbol$|mt extra|bookshelf|emoji", re.I)

USER_DIR = core.DATA / "fonts"
_LOCK = threading.Lock()
_CACHE = None   # {familia: [Path, ...]}
_CUSTOM = set()  # familias que vienen de la carpeta del usuario


def family_of(path):
    """Nombre de familia (el que usa ffmpeg/libass) leído de la tabla 'name' de la fuente."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or head[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                return None
            n = struct.unpack(">H", head[4:6])[0]
            table = f.read(16 * n)
            off = length = None
            for i in range(n):
                rec = table[i * 16:(i + 1) * 16]
                if len(rec) < 16:
                    break
                tag, _chk, o, ln = struct.unpack(">4sIII", rec)
                if tag == b"name":
                    off, length = o, ln
                    break
            if off is None:
                return None
            f.seek(off)
            data = f.read(min(length, 262144))
    except (OSError, struct.error):
        return None
    try:
        _fmt, count, str_off = struct.unpack(">HHH", data[:6])
        best = None
        for i in range(count):
            pid, eid, lid, nid, ln, o = struct.unpack(">HHHHHH", data[6 + 12 * i:18 + 12 * i])
            if nid != 1:
                continue
            raw = data[str_off + o:str_off + o + ln]
            if pid == 3 and eid in (0, 1, 10):
                s, score = raw.decode("utf-16-be", "ignore"), (2 if lid == 0x409 else 1)
            elif pid == 1 and eid == 0:
                s, score = raw.decode("mac_roman", "ignore"), 0
            else:
                continue
            s = s.strip()
            if s and (best is None or score > best[0]):
                best = (score, s)
        return best[1] if best else None
    except struct.error:
        return None


def _dirs():
    d = []
    if os.name == "nt":
        d.append(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts")
        la = os.environ.get("LOCALAPPDATA")
        if la:
            d.append(Path(la) / "Microsoft" / "Windows" / "Fonts")  # fuentes instaladas solo para tu usuario
    else:
        d += [Path("/usr/share/fonts"), Path.home() / ".fonts"]
    d.append(USER_DIR)
    return d


def _scan():
    cat, custom = {}, set()
    for d in _dirs():
        if not d.exists():
            continue
        for f in d.rglob("*"):
            if f.suffix.lower() not in EXTS or not f.is_file():
                continue
            fam = family_of(f)
            if not fam or SKIP.search(fam):
                continue
            cat.setdefault(fam, []).append(f)
            if d == USER_DIR:
                custom.add(fam)
    return cat, custom


def catalog():
    global _CACHE, _CUSTOM
    with _LOCK:
        if _CACHE is None:
            _CACHE, _CUSTOM = _scan()
        return _CACHE


def refresh():
    global _CACHE
    with _LOCK:
        _CACHE = None


def names():
    return sorted(catalog(), key=str.lower)


def custom_names():
    catalog()
    return sorted(_CUSTOM, key=str.lower)


def files_for(family):
    cat = catalog()
    if family in cat:
        return list(cat[family])
    low = (family or "").lower()
    for k, v in cat.items():
        if k.lower() == low:
            return list(v)
    return []


def regular_file(family):
    """El archivo más probable de la variante normal (el de nombre más corto)."""
    fs = files_for(family)
    return min(fs, key=lambda p: len(p.name)) if fs else None


def add_user_font(filename, fileobj):
    """Guarda una fuente que subió el usuario y devuelve su nombre de familia."""
    ext = Path(filename or "").suffix.lower()
    if ext not in EXTS:
        raise ValueError("Subí un archivo de fuente .ttf o .otf.")
    USER_DIR.mkdir(parents=True, exist_ok=True)
    dst = USER_DIR / (core.safe_name(Path(filename).stem) + ext)
    with open(dst, "wb") as f:
        shutil.copyfileobj(fileobj, f)
    fam = family_of(dst)
    if not fam:
        dst.unlink(missing_ok=True)
        raise ValueError("Ese archivo no parece ser una fuente válida (.ttf / .otf).")
    refresh()
    return fam
