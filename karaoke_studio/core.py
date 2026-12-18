"""Rutas, proyectos en disco y utilidades de ffmpeg."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path


def resource_dir() -> Path:
    """Carpeta con los recursos empaquetados (PyInstaller) o la raíz del repo."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


def _data_dir() -> Path:
    env = os.environ.get("KARAOKE_DATA")
    if env:
        p = Path(env)
    elif os.name == "nt":
        p = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "KaraokeStudio"
    else:
        p = Path.home() / ".karaoke_studio"
    p.mkdir(parents=True, exist_ok=True)
    return p


DATA = _data_dir()
PROJECTS = DATA / "projects"
MODELS = DATA / "models"
PROJECTS.mkdir(parents=True, exist_ok=True)
MODELS.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("HF_HOME", str(MODELS / "hf"))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXE = ".exe" if os.name == "nt" else ""

# Progreso "en vivo" de cada proyecto (no se guarda en disco)
LIVE: dict = {}


def live(pid, stage=None, progress=None, message=""):
    LIVE[pid] = {"stage": stage, "progress": progress, "message": message,
                 "since": LIVE.get(pid, {}).get("since") or time.time()}


# ---------------------------------------------------------------- ffmpeg
def ffmpeg_dir():
    d = resource_dir() / "ffmpeg"
    return d if (d / f"ffmpeg{EXE}").exists() else None


def ffmpeg_exe() -> str:
    d = ffmpeg_dir()
    return str(d / f"ffmpeg{EXE}") if d else (shutil.which("ffmpeg") or "ffmpeg")


def ffprobe_exe() -> str:
    d = ffmpeg_dir()
    return str(d / f"ffprobe{EXE}") if d else (shutil.which("ffprobe") or "ffprobe")


def setup_path():
    d = ffmpeg_dir()
    if d:
        os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=NOWIN, **kw)


def _convert(src, dst, args):
    r = run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
             "-vn", "-ar", "44100", "-ac", "2", *args, str(dst)])
    if r.returncode != 0 or not Path(dst).exists():
        raise RuntimeError("ffmpeg no pudo convertir el audio: " + (r.stderr or "")[-400:])


def to_flac(src, dst):
    _convert(src, dst, ["-c:a", "flac"])


def to_mp3(src, dst):
    _convert(src, dst, ["-c:a", "libmp3lame", "-q:a", "2"])


def probe_duration(path) -> float:
    r = run([ffprobe_exe(), "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)])
    try:
        return round(float(r.stdout.strip()), 3)
    except ValueError:
        return 0.0


def probe_size(path):
    """(ancho, alto) de una imagen o video; (0, 0) si no se pudo leer."""
    r = run([ffprobe_exe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height", "-of", "csv=p=0:s=x", str(path)])
    try:
        w, h = r.stdout.strip().splitlines()[0].split("x")[:2]
        return int(w), int(h)
    except (ValueError, IndexError):
        return 0, 0


# ------------------------------------------------------------- proyectos
_LOCK = threading.RLock()
_ID = re.compile(r"^[0-9a-f]{12}$")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def pdir(pid: str) -> Path:
    if not _ID.match(pid or ""):
        raise ValueError("id inválido")
    return PROJECTS / pid


def load(pid: str) -> dict:
    with _LOCK:
        return json.loads((pdir(pid) / "project.json").read_text("utf-8"))


def save(p: dict):
    with _LOCK:
        f = pdir(p["id"]) / "project.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(p, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, f)


def update(pid: str, **kw) -> dict:
    with _LOCK:
        p = load(pid)
        p.update(kw)
        save(p)
        return p


def list_projects() -> list:
    out = []
    for d in sorted(PROJECTS.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            if d.is_dir() and (d / "project.json").exists():
                out.append(load(d.name))
        except Exception:
            pass
    return out


def safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", s or "").strip().strip(".")
    return s[:80] or "karaoke"
