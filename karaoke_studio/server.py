"""Servidor local (FastAPI) + cola de trabajos."""
import os
import queue
import urllib.parse
import shutil
import threading
import time
import traceback
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import align, core, exporter, fonts, pipeline
from . import lyrics as lrclib

app = FastAPI(title="Karaoke Studio")
JOBS: "queue.Queue" = queue.Queue()
EXPORTS: dict = {}


def _worker():
    while True:
        kind, pid, arg = JOBS.get()
        try:
            if kind == "process":
                pipeline.process(pid)
            elif kind == "export":
                try:
                    out = exporter.export(pid, arg, lambda f: EXPORTS[pid].update(progress=f))
                    EXPORTS[pid].update(state="done", progress=1.0, file=out.name)
                except Exception as e:  # noqa: BLE001
                    traceback.print_exc()
                    EXPORTS[pid].update(state="error", error=str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            if kind == "process":
                try:
                    core.update(pid, status="error", error=str(e))
                except Exception:
                    pass
                core.LIVE.pop(pid, None)
        finally:
            JOBS.task_done()


threading.Thread(target=_worker, daemon=True).start()


def _view(p: dict) -> dict:
    p = dict(p)
    p.pop("opts", None)
    lv = core.LIVE.get(p["id"])
    if lv and p.get("status") in ("queued", "processing"):
        p["live"] = dict(lv, elapsed=int(time.time() - lv["since"]))
    p["queued"] = p.get("status") == "queued"
    p["has_bg"] = any(core.pdir(p["id"]).glob("background.*"))
    return p


def _cd(name: str) -> dict:
    """Content-Disposition con nombre UTF-8 (tildes, ñ)."""
    return {"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name)}


def _get(pid: str) -> dict:
    try:
        return core.load(pid)
    except (FileNotFoundError, ValueError):
        raise HTTPException(404, "Canción no encontrada")


def _save_upload(up: Optional[UploadFile], d: Path, kind: str):
    if up is None or not up.filename:
        return False
    ext = Path(up.filename).suffix.lower() or ".bin"
    with open(d / f"up_{kind}{ext}", "wb") as f:
        shutil.copyfileobj(up.file, f)
    return True


@app.get("/api/system")
def system():
    return {"ffmpeg": core.ffmpeg_exe(), "data": str(core.DATA), "fonts": fonts.names() or ["Arial"],
            "custom_fonts": fonts.custom_names(),
            "whisper_models": pipeline.WHISPER_MODELS, "sep_models": list(pipeline.SEP_MODELS)}


@app.post("/api/fonts")
def add_font(file: UploadFile = File(...)):
    try:
        return {"family": fonts.add_user_font(file.filename, file.file)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/fontfile")
def font_file(family: str):
    f = fonts.regular_file(family)
    if not f:
        raise HTTPException(404, "No existe esa fuente")
    return FileResponse(f, media_type="font/ttf" if f.suffix.lower() == ".ttf" else "font/otf")


@app.get("/api/projects")
def projects():
    return [_view(p) for p in core.list_projects()]


@app.post("/api/projects")
def create(title: str = Form(""), artist: str = Form(""), url: str = Form(""), language: str = Form(""),
           lyrics_text: str = Form(""), whisper_model: str = Form("large-v3-turbo"),
           sep_model: str = Form("voc_ft"), sep_quality: str = Form("rapida"), transcribe: str = Form("1"),
           audio: Optional[UploadFile] = File(None), instrumental: Optional[UploadFile] = File(None),
           vocals: Optional[UploadFile] = File(None)):
    pid = core.new_id()
    d = core.pdir(pid)
    d.mkdir(parents=True)
    got = [_save_upload(audio, d, "audio"), _save_upload(instrumental, d, "instrumental"),
           _save_upload(vocals, d, "vocals")]
    if not any(got) and not url.strip():
        shutil.rmtree(d, ignore_errors=True)
        raise HTTPException(400, "Subí un audio, los stems o pegá un link de YouTube.")
    if not title.strip():
        first = audio or instrumental or vocals
        title = Path(first.filename).stem if first and first.filename else ""
        if " - " in title and not artist.strip():
            artist, title = [x.strip() for x in title.split(" - ", 1)]
    opts = {"url": url.strip(), "language": language, "lyrics_text": lyrics_text,
            "whisper_model": whisper_model if whisper_model in pipeline.WHISPER_MODELS else "large-v3-turbo",
            "sep_model": sep_model if sep_model in pipeline.SEP_MODELS else "voc_ft",
            "sep_quality": sep_quality if sep_quality in pipeline.OVERLAP else "rapida",
            "transcribe": transcribe == "1"}
    p = {"id": pid, "title": title.strip(), "artist": artist.strip(), "created": time.time(), "duration": 0,
         "status": "queued", "error": "", "warning": "", "has": {"original": False, "instrumental": False,
                                                                  "vocals": False},
         "lyrics": None, "lyrics_source": "ninguna", "lines": [], "opts": opts}
    core.save(p)
    JOBS.put(("process", pid, None))
    return _view(p)


@app.get("/api/projects/{pid}")
def project(pid: str):
    return _view(_get(pid))


class Edit(BaseModel):
    title: Optional[str] = None
    artist: Optional[str] = None
    lines: Optional[list] = None
    ex: Optional[dict] = None  # opciones de exportación (fuente, fondo, colores) guardadas por canción


@app.put("/api/projects/{pid}")
def edit(pid: str, body: Edit):
    p = _get(pid)
    if p["status"] != "ready":
        raise HTTPException(409, "La canción todavía se está procesando.")
    upd = {k: v for k, v in body.model_dump().items() if v is not None}
    return _view(core.update(pid, **upd))


@app.delete("/api/projects/{pid}")
def delete(pid: str):
    _get(pid)
    shutil.rmtree(core.pdir(pid), ignore_errors=True)
    return {"ok": True}


class Retry(BaseModel):
    whisper_model: Optional[str] = None
    language: Optional[str] = None
    redo_whisper: bool = False


@app.post("/api/projects/{pid}/retry")
def retry(pid: str, body: Retry = Retry()):
    p = _get(pid)
    if p["status"] in ("queued", "processing"):
        raise HTTPException(409, "Ya se está procesando.")
    o = p["opts"]
    if body.whisper_model in pipeline.WHISPER_MODELS:
        o["whisper_model"] = body.whisper_model
    if body.language is not None:
        o["language"] = body.language
    if body.redo_whisper:
        o["transcribe"] = True
        (core.pdir(pid) / "whisper.json").unlink(missing_ok=True)
    p = core.update(pid, opts=o, status="queued", error="")
    JOBS.put(("process", pid, None))
    return _view(p)


@app.get("/api/projects/{pid}/audio/{kind}")
def audio(pid: str, kind: str):
    name = {"original": "original.mp3", "instrumental": "instrumental.flac", "vocals": "vocals.flac"}.get(kind)
    f = core.pdir(pid) / (name or "x")
    if not name or not f.exists():
        raise HTTPException(404, "No existe ese audio")
    return FileResponse(f, headers={"Cache-Control": "no-store"})


class LyricsQuery(BaseModel):
    title: str = ""
    artist: str = ""


@app.post("/api/lyrics/search")
def lyrics_search(q: LyricsQuery):
    try:
        res = lrclib.search(q.title, q.artist)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"No se pudo consultar LRCLIB (¿hay internet?): {e}")
    for r in res:
        r["has_synced"] = bool(r["synced"])
        r["preview"] = " / ".join(align.clean_lines(r["plain"])[:2])
        r.pop("synced"), r.pop("plain")
    return res


class LyricsApply(BaseModel):
    lrclib_id: Optional[int] = None
    text: Optional[str] = None


@app.post("/api/projects/{pid}/lyrics")
def lyrics_apply(pid: str, body: LyricsApply):
    p = _get(pid)
    if p["status"] != "ready":
        raise HTTPException(409, "La canción todavía se está procesando.")
    if body.lrclib_id:
        try:
            c = lrclib.get(body.lrclib_id)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"No se pudo consultar LRCLIB: {e}")
        if not c:
            raise HTTPException(404, "LRCLIB no tiene esa letra")
        L = {"source": "lrclib", "plain": c["plain"], "synced": lrclib.parse_lrc(c["synced"]) or None,
             "meta": {"id": c["id"], "title": c["title"], "artist": c["artist"], "duration": c["duration"]}}
    elif body.text and body.text.strip():
        L = {"source": "manual", "plain": body.text, "synced": lrclib.parse_lrc(body.text) or None, "meta": None}
    else:
        raise HTTPException(400, "Falta la letra")
    p["lyrics"] = L
    ww = None
    wf = core.pdir(pid) / "whisper.json"
    if wf.exists():
        import json
        ww = json.loads(wf.read_text("utf-8"))["words"]
    p["lines"] = pipeline.build_lines(p, ww)
    p["lyrics_source"] = L["source"]
    core.save(p)
    return {**_view(p), "realigned": bool(ww)}


@app.post("/api/projects/{pid}/background")
def background(pid: str, file: UploadFile = File(...)):
    d = core.pdir(pid)
    _get(pid)
    for old in d.glob("background.*"):
        old.unlink()
    with open(d / f"background{Path(file.filename).suffix.lower() or '.png'}", "wb") as f:
        shutil.copyfileobj(file.file, f)
    return {"ok": True}


@app.get("/api/projects/{pid}/bg")
def bg(pid: str):
    f = next(core.pdir(pid).glob("background.*"), None)
    if not f:
        raise HTTPException(404, "Sin imagen de fondo")
    return FileResponse(f, headers={"Cache-Control": "no-store"})


@app.post("/api/projects/{pid}/export")
def export_start(pid: str, opt: dict):
    p = _get(pid)
    if p["status"] != "ready":
        raise HTTPException(409, "La canción todavía se está procesando.")
    if EXPORTS.get(pid, {}).get("state") == "running":
        raise HTTPException(409, "Ya se está exportando.")
    EXPORTS[pid] = {"state": "running", "progress": 0.0, "file": "", "error": ""}
    JOBS.put(("export", pid, opt))
    return EXPORTS[pid]


@app.get("/api/projects/{pid}/export")
def export_status(pid: str):
    st = EXPORTS.get(pid)
    if st is None:
        f = next((core.pdir(pid) / "export").glob("*.mp4"), None) if (core.pdir(pid) / "export").exists() else None
        return {"state": "done" if f else "none", "progress": 1.0 if f else 0, "file": f.name if f else "",
                "error": ""}
    return st


@app.get("/api/projects/{pid}/export/file")
def export_file(pid: str):
    f = next((core.pdir(pid) / "export").glob("*.mp4"), None)
    if not f:
        raise HTTPException(404, "Todavía no exportaste el video")
    return FileResponse(f, filename=f.name, media_type="video/mp4")


@app.get("/api/projects/{pid}/lrc")
def lrc(pid: str):
    p = _get(pid)
    return PlainTextResponse(exporter.make_lrc(p), headers=_cd(core.safe_name(p["title"]) + ".lrc"))


@app.post("/api/projects/{pid}/ass")
def ass(pid: str, opt: dict):
    p = _get(pid)
    return PlainTextResponse(exporter.make_ass(p, opt), headers=_cd(core.safe_name(p["title"]) + ".ass"))


@app.get("/api/projects/{pid}/stem/{kind}")
def stem(pid: str, kind: str):
    p = _get(pid)
    f = core.pdir(pid) / {"instrumental": "instrumental.flac", "vocals": "vocals.flac"}.get(kind, "x")
    if not f.exists():
        raise HTTPException(404, "No existe ese stem")
    return FileResponse(f, filename=f"{core.safe_name(p['title'])} - {kind}.flac")


@app.post("/api/projects/{pid}/open-folder")
def open_folder(pid: str):
    _get(pid)
    d = core.pdir(pid)
    if os.name == "nt":
        os.startfile(str(d))  # noqa: S606
    return {"path": str(d)}


STATIC = core.resource_dir() / "karaoke_studio" / "static"
if not STATIC.exists():
    STATIC = Path(__file__).parent / "static"
app.mount("/", StaticFiles(directory=str(STATIC), html=True), name="static")
