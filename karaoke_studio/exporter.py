"""Exporta el karaoke: subtítulos .ass con relleno palabra por palabra + video con ffmpeg."""
import shutil
import subprocess
from collections import deque
from pathlib import Path

from . import core, fonts

RESOLUTIONS = {"1920x1080": (1920, 1080), "1280x720": (1280, 720), "1080x1920": (1080, 1920),
               "1080x1080": (1080, 1080)}
DEFAULTS = {"resolution": "1920x1080", "bg_mode": "color", "bg_color": "#1b1e2e", "bg_dim": 0.35,
            "font": "Arial", "size": 1.0, "color_unsung": "#ffffff", "color_sung": "#ffc233",
            "color_outline": "#000000", "audio_mode": "instrumental", "guide_volume": 0.35,
            "show_title": True, "lead_in": 4.0,
            "swap_rows": False, "bg_fit": "cover", "bg_zoom": 1.0, "bg_x": 0.0, "bg_y": 0.0, "bg_blur": 0.0}


def _bgr(hex_color: str) -> str:
    h = (hex_color or "#ffffff").lstrip("#")
    h = (h + "ffffff")[:6] if len(h) < 6 else h[:6]
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper().replace("&H", "&H")


def _ts(t: float) -> str:
    c = max(0, int(round(t * 100)))
    return f"{c // 360000}:{c // 6000 % 60:02d}:{c // 100 % 60:02d}.{c % 100:02d}"


def _cs(t: float) -> int:
    return max(0, int(round(t * 100)))


def _esc(s: str) -> str:
    return s.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def schedule(lines, lead_in=4.0):
    """Cuándo aparece/desaparece cada línea. Las líneas alternan entre dos posiciones."""
    n = len(lines)
    appear = []
    for i, l in enumerate(lines):
        free = lines[i - 2]["e"] + 0.15 if i >= 2 else 0.0
        appear.append(max(0.0, min(max(free, l["s"] - lead_in), l["s"] - 0.05)))
    gone = []
    for i, l in enumerate(lines):
        g = l["e"] + 0.15
        if i + 2 < n:
            g = min(g, max(appear[i + 2], l["e"]))
        gone.append(max(g, l["e"]))
    return appear, gone


def make_ass(project: dict, opt: dict) -> str:
    o = {**DEFAULTS, **(opt or {})}
    W, H = RESOLUTIONS.get(o["resolution"], RESOLUTIONS["1920x1080"])
    lines = [l for l in project.get("lines", []) if l.get("words")]
    font = str(o["font"]).replace(",", " ").strip() or "Arial"
    size = max(20, int(H * 0.085 * float(o["size"])))
    outline = max(2, round(size * 0.07, 1))
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Karaoke,{font},{size},{_bgr(o['color_sung'])},{_bgr(o['color_unsung'])},{_bgr(o['color_outline'])},&H80000000,-1,0,0,0,100,100,0,0,1,{outline},1,5,{int(W * .05)},{int(W * .05)},20,1
Style: Title,{font},{size},{_bgr(o['color_unsung'])},{_bgr(o['color_unsung'])},{_bgr(o['color_outline'])},&H80000000,-1,0,0,0,100,100,0,0,1,{outline},1,5,{int(W * .05)},{int(W * .05)},20,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    appear, gone = schedule(lines, float(o["lead_in"]))
    if o["show_title"] and lines and appear[0] >= 2.5 and project.get("title"):
        t = _esc(project["title"])
        a = _esc(project.get("artist") or "")
        sub = f"\\N{{\\fs{int(size * .6)}}}{a}" if a else ""
        ev.append(f"Dialogue: 0,{_ts(0.3)},{_ts(appear[0] - 0.2)},Title,,0,0,0,,"
                  f"{{\\an5\\pos({W // 2},{H // 2})\\fad(300,300)}}{t}{sub}")
    for i, l in enumerate(lines):
        text_len = sum(len(w["t"]) + 1 for w in l["words"])
        fs = size
        maxw = W * 0.9
        if text_len * size * 0.55 > maxw:
            fs = max(int(size * 0.55), int(maxw / (text_len * 0.55)))
        y = int(H * (0.40 if (i + (1 if o.get("swap_rows") else 0)) % 2 == 0 else 0.62))
        tags = [f"{{\\an5\\pos({W // 2},{y})\\fs{fs}\\fad(150,100)}}"]
        cursor = _cs(appear[i])
        first = _cs(l["words"][0]["s"])
        if first > cursor:
            tags.append(f"{{\\k{first - cursor}}}")
            cursor = first
        for j, w in enumerate(l["words"]):
            s, e = _cs(w["s"]), _cs(w["e"])
            if s > cursor:
                tags.append(f"{{\\k{s - cursor}}}")
                cursor = s
            dur = max(1, e - s)
            sp = " " if j < len(l["words"]) - 1 else ""
            chars = list(w["t"])
            hold = int(w.get("hold") or 0)
            hs = w.get("hs")
            if hold and 0 < hold < len(chars) and hs is not None and e - s >= 2:
                # letras sostenidas: el relleno avanza normal hasta "hs" y de ahí al ritmo del final de la palabra
                h = max(s + 1, min(e - 1, _cs(float(hs))))
                tags.append(f"{{\\kf{h - s}}}{_esc(''.join(chars[:-hold]))}"
                            f"{{\\kf{e - h}}}{_esc(''.join(chars[-hold:]))}{sp}")
                dur = e - s
            else:
                tags.append(f"{{\\kf{dur}}}{_esc(w['t'])}{sp}")
            cursor += dur
        ev.append(f"Dialogue: 0,{_ts(appear[i])},{_ts(gone[i])},Karaoke,,0,0,0,,{''.join(tags)}")
    return head + "\n".join(ev) + "\n"


def make_lrc(project: dict) -> str:
    out = []
    if project.get("title"):
        out.append(f"[ti:{project['title']}]")
    if project.get("artist"):
        out.append(f"[ar:{project['artist']}]")
    for l in project.get("lines", []):
        t = max(0.0, l["s"])
        out.append(f"[{int(t // 60):02d}:{t % 60:05.2f}] " + " ".join(w["t"] for w in l["words"]))
    return "\n".join(out) + "\n"


def _prepare_fonts(wd: Path, font: str):
    """Copia a la carpeta de trabajo los archivos de la fuente elegida (todas sus variantes)."""
    fd = wd / "fonts"
    shutil.rmtree(fd, ignore_errors=True)
    fd.mkdir(exist_ok=True)
    for f in fonts.files_for(font):
        try:
            shutil.copy(f, fd / f.name)
        except OSError:
            pass


def bg_geometry(iw, ih, W, H, o):
    """Tamaño y posición de la imagen de fondo dentro del video (misma cuenta que la vista previa)."""
    fit = o.get("bg_fit", "cover")
    z = max(0.1, min(8.0, float(o.get("bg_zoom", 1) or 1)))
    if fit == "stretch":
        w, h = W * z, H * z
    else:
        sc = min(W / iw, H / ih) if fit == "contain" else max(W / iw, H / ih)
        w, h = iw * sc * z, ih * sc * z
    w, h = max(1, int(round(w))), max(1, int(round(h)))
    x = int(round((W - w) / 2 + float(o.get("bg_x", 0) or 0) / 100 * W))
    y = int(round((H - h) / 2 + float(o.get("bg_y", 0) or 0) / 100 * H))
    return w, h, x, y


def _render_background(d: Path, wd: Path, o: dict, W: int, H: int) -> Path:
    """Arma UNA imagen del tamaño del video con el ajuste elegido (así el video sale rápido)."""
    src = next(d.glob("background.*"), None)
    if not src:
        raise RuntimeError("No hay imagen de fondo.")
    base = wd / "bg_src.png"
    base.unlink(missing_ok=True)
    r = core.run([core.ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                  "-frames:v", "1", str(base)])  # ffmpeg ya corrige la rotación de las fotos de celular
    if r.returncode != 0 or not base.exists():
        raise RuntimeError("No pude leer la imagen de fondo: " + (r.stderr or "")[-300:])
    iw, ih = core.probe_size(base)
    if not iw or not ih:
        raise RuntimeError("No pude leer el tamaño de la imagen de fondo.")
    w, h, x, y = bg_geometry(iw, ih, W, H, o)
    chain = f"[1:v]scale={w}:{h}:flags=bicubic,setsar=1"
    blur = max(0.0, float(o.get("bg_blur", 0) or 0))
    if blur > 0:
        chain += f",gblur=sigma={blur * H / 1080:.2f}"
    dim = max(0.0, min(0.95, float(o.get("bg_dim", 0) or 0)))
    if dim > 0:
        k = 1 - dim
        chain += f",colorchannelmixer=rr={k:.3f}:gg={k:.3f}:bb={k:.3f}"
    graph = f"{chain}[im];[0:v][im]overlay=x={x}:y={y}:format=auto"
    color = "0x" + ((o.get("bg_color") or "#1b1e2e").lstrip("#") + "000000")[:6]
    out = wd / "bg_render.png"
    out.unlink(missing_ok=True)
    r = core.run([core.ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
                  "-f", "lavfi", "-i", f"color=c={color}:s={W}x{H}", "-i", str(base),
                  "-filter_complex", graph, "-frames:v", "1", str(out)])
    if r.returncode != 0 or not out.exists():
        raise RuntimeError("No pude preparar el fondo: " + (r.stderr or "")[-300:])
    return out


def export(pid: str, opt: dict, set_progress):
    """Genera el .mp4. set_progress(fracción 0..1)."""
    p = core.load(pid)
    d = core.pdir(pid)
    o = {**DEFAULTS, **(opt or {})}
    W, H = RESOLUTIONS.get(o["resolution"], RESOLUTIONS["1920x1080"])
    wd = d / "export"
    wd.mkdir(exist_ok=True)
    (wd / "karaoke.ass").write_text(make_ass(p, o), "utf-8")
    _prepare_fonts(wd, o["font"])

    has = p["has"]
    main = d / "instrumental.flac" if has["instrumental"] else d / "original.mp3"
    mode = o["audio_mode"]
    guide = d / "vocals.flac" if (mode == "guide" and has["vocals"] and has["instrumental"]) else None
    if mode == "original" and has["original"]:
        main = d / "original.mp3"
    dur = p.get("duration") or core.probe_duration(main)
    fps = 25

    cmd = [core.ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats"]
    bg_img = next(d.glob("background.*"), None)
    if o["bg_mode"] == "image" and bg_img:
        set_progress(0.0)
        bg_png = _render_background(d, wd, o, W, H)
        cmd += ["-loop", "1", "-framerate", str(fps), "-i", str(bg_png)]
        vf = "[0:v]null"
    else:
        color = "0x" + (o["bg_color"].lstrip("#") + "000000")[:6]
        cmd += ["-f", "lavfi", "-i", f"color=c={color}:s={W}x{H}:r={fps}"]
        vf = "[0:v]null"
    vf += ",format=yuv420p,subtitles=karaoke.ass:fontsdir=fonts[v]"
    cmd += ["-i", str(main)]
    if guide:
        cmd += ["-i", str(guide)]
        af = (f"[1:a]volume=1[a1];[2:a]volume={float(o['guide_volume']):.2f}[a2];"
              "[a1][a2]amix=inputs=2:duration=longest,volume=2,alimiter=limit=0.97[a]")
    else:
        af = "[1:a]anull[a]"
    name = core.safe_name(f"{p.get('artist', '')} - {p.get('title', '')}".strip(" -")) + " (karaoke).mp4"
    out = wd / name
    for old in wd.glob("*.mp4"):
        old.unlink()
    cmd += ["-filter_complex", f"{vf};{af}", "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-r", str(fps),
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    proc = subprocess.Popen(cmd, cwd=str(wd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", creationflags=core.NOWIN)
    tail = deque(maxlen=25)
    for line in proc.stdout:
        line = line.strip()
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                set_progress(min(0.99, int(line.split("=")[1]) / 1e6 / max(dur, 1)))
            except ValueError:
                pass
        elif "=" not in line[:20] and line:
            tail.append(line)
    proc.wait()
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError("ffmpeg falló: " + " | ".join(tail)[-500:])
    set_progress(1.0)
    return out
