"""Flujo completo de una canción: audio -> letra -> stems -> Whisper -> líneas."""
import gc
import json
import logging
import os
import re
from pathlib import Path

from . import align, core
from . import lyrics as lrclib

SEP_MODELS = {
    "voc_ft": "UVR-MDX-NET-Voc_FT.onnx",        # buena voz aislada (mejor para alinear)
    "inst_hq3": "UVR-MDX-NET-Inst_HQ_3.onnx",   # instrumental más limpio
    "kara2": "UVR_MDXNET_KARA_2.onnx",          # saca la voz principal y deja los coros
}
WHISPER_MODELS = ["tiny", "base", "small", "medium", "large-v3-turbo", "large-v3"]
OVERLAP = {"rapida": 0.1, "normal": 0.25, "alta": 0.5}


# ------------------------------------------------------------- YouTube
def _clean_title(t: str) -> str:
    t = re.sub(r"\s*[\(\[][^\)\]]*(official|video|lyrics?|letra|audio|hd|4k|visuali[sz]er|clip)[^\)\]]*[\)\]]",
               "", t or "", flags=re.I)
    return t.strip(" -–|")


def download_youtube(url: str, d: Path) -> dict:
    import yt_dlp
    opts = {"format": "bestaudio/best", "outtmpl": str(d / "yt_src.%(ext)s"), "noplaylist": True,
            "quiet": True, "no_warnings": True}
    if core.ffmpeg_dir():
        opts["ffmpeg_location"] = str(core.ffmpeg_dir())
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    title = info.get("track") or ""
    artist = info.get("artist") or info.get("creator") or ""
    if not title:
        raw = _clean_title(info.get("title") or "")
        if " - " in raw:
            artist, title = [x.strip() for x in raw.split(" - ", 1)]
        else:
            title = raw
            artist = artist or re.sub(r"\s*-\s*Topic$", "", info.get("uploader") or "")
    return {"title": title, "artist": artist.split(",")[0].strip()}


# ----------------------------------------------------------- separación
def separate(src: Path, d: Path, model_key: str, quality: str):
    from audio_separator.separator import Separator
    tmp = d / "sep_tmp"
    tmp.mkdir(exist_ok=True)
    sep = Separator(
        output_dir=str(tmp), output_format="WAV", log_level=logging.WARNING,
        model_file_dir=str(core.MODELS / "separator"),
        mdx_params={"hop_length": 1024, "segment_size": 256, "overlap": OVERLAP.get(quality, 0.1),
                    "batch_size": 1, "enable_denoise": False})
    sep.load_model(model_filename=SEP_MODELS.get(model_key, SEP_MODELS["voc_ft"]))
    sep.separate(str(src), {"Vocals": "vocals", "Instrumental": "instrumental"})
    del sep
    gc.collect()
    found = {}
    for f in tmp.glob("*.wav"):
        n = f.name.lower()
        if "instrumental" in n:
            found["instrumental"] = f
        elif "vocal" in n:
            found["vocals"] = f
    if "instrumental" not in found or "vocals" not in found:
        raise RuntimeError("El separador no generó los dos stems (voz e instrumental).")
    core.to_flac(found["instrumental"], d / "instrumental.flac")
    core.to_flac(found["vocals"], d / "vocals.flac")
    for f in tmp.glob("*"):
        f.unlink()
    tmp.rmdir()


# -------------------------------------------------------------- Whisper
def _load_whisper(name: str):
    from faster_whisper import WhisperModel
    last = None
    for ct in ("int8", "float32"):  # int8 es lo más liviano; float32 como plan B
        try:
            return WhisperModel(name, device="cpu", compute_type=ct, cpu_threads=os.cpu_count() or 4,
                                download_root=str(core.MODELS / "whisper"))
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def transcribe(pid: str, path: Path, model_name: str, language: str, prompt: str, duration: float):
    core.live(pid, "Cargando Whisper (la primera vez descarga el modelo)", None)
    model = _load_whisper(model_name)
    core.live(pid, "Escuchando la voz con Whisper", 0.0)
    segments, info = model.transcribe(
        str(path), language=language or None, word_timestamps=True, beam_size=5, temperature=0.0,
        condition_on_previous_text=False, initial_prompt=prompt or None, vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 700, "speech_pad_ms": 300, "threshold": 0.3})
    words = []
    for seg in segments:
        for w in seg.words or []:
            txt = w.word.strip()
            if txt:
                words.append({"w": txt, "s": round(w.start, 3), "e": round(w.end, 3)})
        if duration:
            core.live(pid, "Escuchando la voz con Whisper", min(seg.end / duration, 0.99))
    del model
    gc.collect()
    return {"language": info.language, "words": words}


# ---------------------------------------------------------- orquestador
def _ingest(pid, p, d):
    o = p["opts"]
    if o.get("url") and not (d / "original.mp3").exists():
        core.live(pid, "Descargando de YouTube", None)
        meta = download_youtube(o["url"], d)
        upd = {}
        if not p["title"]:
            upd["title"] = meta["title"]
        if not p["artist"]:
            upd["artist"] = meta["artist"]
        if upd:
            p = core.update(pid, **upd)
        src = next(d.glob("yt_src.*"))
        core.to_mp3(src, d / "original.mp3")
        src.unlink()
    for kind, out, conv in (("audio", "original.mp3", core.to_mp3),
                            ("instrumental", "instrumental.flac", core.to_flac),
                            ("vocals", "vocals.flac", core.to_flac)):
        up = next(d.glob(f"up_{kind}.*"), None)
        if up:
            core.live(pid, "Preparando el audio", None)
            conv(up, d / out)
            up.unlink()
    has = {"original": (d / "original.mp3").exists(), "instrumental": (d / "instrumental.flac").exists(),
           "vocals": (d / "vocals.flac").exists()}
    if not any(has.values()):
        raise RuntimeError("No hay ningún audio para procesar.")
    first = next(f for f in ("original.mp3", "instrumental.flac", "vocals.flac") if (d / f).exists())
    return core.update(pid, has=has, duration=core.probe_duration(d / first))


def _lyrics(p):
    """Devuelve el dict de letra a usar (o None)."""
    o = p["opts"]
    if p.get("lyrics"):
        return p["lyrics"]
    if o.get("lyrics_text", "").strip():
        txt = o["lyrics_text"]
        return {"source": "manual", "plain": txt, "synced": lrclib.parse_lrc(txt) or None, "meta": None}
    try:
        c = lrclib.best(p["title"], p["artist"], p["duration"])
    except Exception:  # sin internet o LRCLIB caído
        c = None
    if c:
        return {"source": "lrclib", "plain": c["plain"], "synced": lrclib.parse_lrc(c["synced"]) or None,
                "meta": {"id": c["id"], "title": c["title"], "artist": c["artist"], "duration": c["duration"]}}
    return None


def build_lines(p, ww):
    L = p.get("lyrics")
    if L:
        synced = L.get("synced")
        if synced:
            pairs = [(t, x) for t, x in synced if x.strip()]
            texts, hints = [x for _, x in pairs], [t for t, _ in pairs]
        else:
            texts, hints = align.clean_lines(L["plain"]), None
        if ww:
            return align.align_lyrics(ww, texts, hints)
        return align.lines_from_lrc(synced) if synced else align.lines_from_plain(texts, p["duration"])
    return align.lines_from_whisper(ww) if ww else []


def process(pid: str):
    d = core.pdir(pid)
    p = core.update(pid, status="processing", error="", warning="")
    o = p["opts"]
    warnings = []
    core.LIVE.pop(pid, None)

    p = _ingest(pid, p, d)

    core.live(pid, "Buscando la letra", None)
    L = _lyrics(p)
    p = core.update(pid, lyrics=L, lyrics_source=(L or {}).get("source", "ninguna"))

    if not p["has"]["instrumental"]:
        if not p["has"]["original"]:
            raise RuntimeError("Para separar la voz hace falta el audio original.")
        core.live(pid, "Separando voz e instrumental (puede tardar varios minutos)", None)
        separate(d / "original.mp3", d, o.get("sep_model", "voc_ft"), o.get("sep_quality", "rapida"))
        has = dict(p["has"], instrumental=True, vocals=True)
        p = core.update(pid, has=has)

    ww = None
    wfile = d / "whisper.json"
    asr_src = d / "vocals.flac" if p["has"]["vocals"] else (d / "original.mp3" if p["has"]["original"] else None)
    if o.get("transcribe", True) and asr_src:
        try:
            if wfile.exists():
                ww = json.loads(wfile.read_text("utf-8"))["words"]
            else:
                texts = align.clean_lines(L["plain"]) if L else []
                prompt = " ".join(texts)[:400]
                res = transcribe(pid, asr_src, o.get("whisper_model", "large-v3-turbo"),
                                 o.get("language", ""), prompt, p["duration"])
                wfile.write_text(json.dumps(res, ensure_ascii=False), "utf-8")
                ww = res["words"]
        except Exception as e:  # noqa: BLE001
            warnings.append(f"No se pudo usar Whisper ({e}). Se dejaron los tiempos de la letra tal cual.")
    elif not asr_src and o.get("transcribe", True):
        warnings.append("Sin voz ni audio original no se puede alinear automáticamente: marcá los tiempos a mano.")

    core.live(pid, "Armando las líneas", None)
    lines = build_lines(p, ww)
    core.update(pid, lines=lines, status="ready", warning=" ".join(warnings))
    core.LIVE.pop(pid, None)
