import multiprocessing
import socket
import threading
import webbrowser


def _free_port(start=8765):
    for port in range(start, start + 30):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return start


def main():
    multiprocessing.freeze_support()
    import sys
    if "--selftest" in sys.argv:  # lo usa GitHub Actions para detectar módulos que faltan en el .exe
        import ctranslate2, faster_whisper, onnxruntime, yt_dlp  # noqa: F401
        from audio_separator.separator import Separator  # noqa: F401
        from . import server  # noqa: F401
        print("selftest OK")
        return
    from . import core
    core.setup_path()
    import uvicorn
    from .server import app
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    print("=" * 56)
    print(" Karaoke Studio")
    print(f" Abrí {url} en tu navegador (se abre solo).")
    print(f" Tus canciones se guardan en: {core.DATA}")
    print(" Dejá esta ventana abierta mientras lo usás. Para salir, cerrala.")
    print("=" * 56)
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
