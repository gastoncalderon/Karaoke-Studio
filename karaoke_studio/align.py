"""Construye las líneas del karaoke: letra + palabras con tiempos.

Estructura de una línea: {"s": inicio, "e": fin, "words": [{"t": texto, "s": inicio, "e": fin}]}
"""
import difflib
import re
import unicodedata


def norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", "", t)


def clean_lines(text: str):
    """Texto plano -> líneas; saca [Coro], [Verso 1] y líneas vacías."""
    out = []
    for raw in (text or "").splitlines():
        s = re.sub(r"\[[^\]]*\]", "", raw).strip()
        if s:
            out.append(s)
    return out


def _spread(texts, s, e):
    """Reparte las palabras entre s y e según su largo."""
    w = [len(t) + 1 for t in texts]
    tot = float(sum(w)) or 1.0
    out, t = [], s
    for txt, wt in zip(texts, w):
        d = (e - s) * wt / tot
        out.append({"t": txt, "s": round(t, 3), "e": round(t + d, 3)})
        t += d
    return out


def _line(words):
    return {"s": words[0]["s"], "e": words[-1]["e"], "words": words}


def lines_from_lrc(synced):
    """[(t, texto)] -> líneas con palabras repartidas proporcionalmente."""
    items = [(t, x) for t, x in synced if x.strip()]
    lines = []
    for i, (t, txt) in enumerate(items):
        words = txt.split()
        nxt = items[i + 1][0] if i + 1 < len(items) else t + 5
        e = min(nxt - 0.05, t + max(1.5, 0.45 * len(words)))
        lines.append(_line(_spread(words, t, max(e, t + 0.3))))
    return lines


def lines_from_plain(texts, duration):
    """Sin tiempos: reparte las líneas de forma provisoria a lo largo de la canción."""
    n = max(len(texts), 1)
    step = max(duration, n * 3) / n
    lines = []
    for i, txt in enumerate(texts):
        s = i * step
        lines.append(_line(_spread(txt.split(), s, s + min(step * 0.8, 6))))
    return lines


def lines_from_whisper(ww):
    """Sin letra: arma las líneas a partir de lo que escuchó Whisper."""
    lines, cur = [], []

    def flush():
        if cur:
            lines.append(_line([{"t": w["w"], "s": w["s"], "e": w["e"]} for w in cur]))
            cur.clear()

    for w in ww:
        if not w["w"]:
            continue
        if cur and (w["s"] - cur[-1]["e"] > 1.0 or len(cur) >= 9):
            flush()
        cur.append(w)
        if len(cur) >= 4 and re.search(r"[.!?;]$", w["w"]):
            flush()
    flush()
    return lines


def _assign_gap(times, i, j, toks, left, right, hint):
    texts = [toks[k][1] for k in range(i, j)]
    est = sum(0.35 + 0.06 * len(t) for t in texts)
    if left is not None:
        lo = left
    elif hint is not None:
        lo = hint
    else:
        lo = max(0.0, (right if right is not None else est) - est - 0.2)
    hi = right if right is not None else lo + est
    if hi - lo <= est * 1.6:
        s, e = lo, max(hi, lo + 0.3)
    else:
        if hint is not None and lo <= hint <= hi - est:
            s = hint
        elif left is not None:
            s = lo + 0.1
        else:
            s = hi - est - 0.1
        e = s + est
    for k, w in zip(range(i, j), _spread(texts, s, e)):
        times[k] = (w["s"], w["e"])


def align_lyrics(ww, lyric_lines, hints=None):
    """Pasa los tiempos de Whisper (ww) a las palabras de la letra conocida.

    ww: [{"w","s","e"}]  lyric_lines: [str]  hints: [segundos] por línea (LRCLIB), opcional.
    """
    toks = [(li, w) for li, line in enumerate(lyric_lines) for w in line.split()]
    if not toks:
        return []
    a = [norm(w) for _, w in toks]
    widx = [i for i, x in enumerate(ww) if norm(x["w"])]
    b = [norm(ww[i]["w"]) for i in widx]
    times = [None] * len(toks)

    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                w = ww[widx[j1 + k]]
                times[i1 + k] = (w["s"], w["e"])
        elif tag == "replace":
            s, e = ww[widx[j1]]["s"], ww[widx[j2 - 1]]["e"]
            if i2 - i1 == j2 - j1:  # sustitución palabra por palabra
                for k in range(i2 - i1):
                    w = ww[widx[j1 + k]]
                    times[i1 + k] = (w["s"], w["e"])
            else:
                for k, w in zip(range(i1, i2), _spread([toks[k][1] for k in range(i1, i2)], s, e)):
                    times[k] = (w["s"], w["e"])

    def hint_of(k):
        li = toks[k][0]
        return hints[li] if hints and li < len(hints) else None

    n, i = len(toks), 0
    while i < n:
        if times[i] is None:
            j = i
            while j < n and times[j] is None:
                j += 1
            left = times[i - 1][1] if i > 0 else None
            right = times[j][0] if j < n else None
            _assign_gap(times, i, j, toks, left, right, hint_of(i))
            i = j
        else:
            i += 1

    last = 0.0  # orden creciente y sin solapes
    for k in range(n):
        s, e = times[k]
        s = max(s, last)
        e = min(max(e, s + 0.08), s + 6.0)
        times[k] = (s, e)
        last = s
    for k in range(n - 1):
        s, e = times[k]
        ns = times[k + 1][0]
        if e > ns:
            times[k] = (s, max(s + 0.05, ns))

    lines = []
    for li, _ in enumerate(lyric_lines):
        words = [{"t": toks[k][1], "s": round(times[k][0], 3), "e": round(times[k][1], 3)}
                 for k in range(n) if toks[k][0] == li]
        if words:
            lines.append(_line(words))
    return lines
