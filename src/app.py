"""Reels Clip Studio - ventana de escritorio y servidor local (solo 127.0.0.1)."""
import ctypes
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import engine as E

HERE = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
APP_NAME = "Reels Clip Studio"
TOKEN = secrets.token_urlsafe(24)
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv", ".ts", ".wmv"}
JOBS = {}
LOCK = threading.Lock()


class Job:
    def __init__(self):
        self.id = uuid.uuid4().hex
        self.dir = E.TMP_ROOT / self.id
        self.dir.mkdir(parents=True)
        self.state, self.progress, self.message, self.error = "QUEUED", 0.0, "", ""
        self.title, self.source, self.preview, self.info = "video", None, None, None
        self.clips, self.out_dir, self.busy = [], None, False
        self.runner = E.Runner()

    def public(self):
        return {"id": self.id, "state": self.state, "progress": self.progress, "message": self.message,
                "error": self.error, "title": self.title, "info": self.info, "clips": self.clips,
                "out_dir": str(self.out_dir) if self.out_dir else None, "busy": self.busy}

    def set(self, state, message="", progress=0.0):
        self.state, self.message, self.progress = state, message, progress

    def tick(self, value):
        if value is not None:
            self.progress = value

    def drop_temp(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def start_task(job, fn, keep_on_cancel):
    """Un solo trabajo a la vez por job (bloquea el doble clic)."""
    with LOCK:
        if job.busy:
            raise E.UserError("Ya hay un proceso en marcha. Espera o cancélalo.")
        job.busy, job.error = True, ""
        job.runner = E.Runner()

    def work():
        try:
            fn()
        except E.Cancelled:
            job.set("CANCELLED", "Cancelado.")
            for c in job.clips:
                if c["status"] != "DONE":
                    c["status"] = "CANCELLED"
            if not keep_on_cancel:
                job.drop_temp()
        except E.UserError as exc:
            job.error = str(exc)
            job.set("FAILED", "Algo falló.")
            if not keep_on_cancel:
                job.drop_temp()
        except Exception as exc:  # disco lleno, permisos, etc.
            job.error = f"Error inesperado: {type(exc).__name__}: {exc}"
            job.set("FAILED", "Algo falló.")
            if not keep_on_cancel:
                job.drop_temp()
        finally:
            job.busy = False

    threading.Thread(target=work, daemon=True).start()


def ingest(job, url=None, start=None, end=None):
    if url:
        job.set("DOWNLOADING", "Descargando video…")
        job.source, job.title = E.download(job.runner, url, job.dir, job.tick, start, end)
    job.set("INDEXING", "Revisando el video…")
    info = E.probe(job.source)
    job.preview = job.source
    if not E.browser_can_play(job.source, info):
        job.message = "Preparando vista previa…"
        job.preview = job.dir / "preview.mp4"
        E.make_preview(job.runner, job.source, job.preview, info["duration"], job.tick)
    job.info = info
    job.set("QUEUED", "Listo para planificar.", 1.0)


def make_plan(job, body):
    info = job.info
    args = (info["duration"], body.get("clip_count", 3), body.get("clip_duration_sec", 30),
            body.get("window_start_sec"), body.get("window_end_sec"), body.get("overlap"))
    result = E.plan(*args)
    if "conflict" in result:
        return result
    if body.get("strategy") == "audio" and info["has_audio"]:
        def analyse():
            job.set("PLANNING", "Buscando los momentos con más ruido…")
            ws, we = E.validate_window(info["duration"], args[3], args[4])
            levels = E.audio_energy(job.runner, job.source, ws, we, job.tick)
            job.plan_result = E.plan(*args, levels=levels)
            job.set("QUEUED", "Plan listo.", 1.0)
        job.plan_result = None
        start_task(job, analyse, keep_on_cancel=True)
        return {"pending": True}
    return result


def render(job, body):
    if not job.info:
        raise E.UserError("Primero carga un video.")
    segments = E.validate_segments(body.get("segments"), job.info["duration"])
    mode = body.get("mode")
    if mode not in ("crop", "blur_bg"):
        raise E.UserError("Elige Crop o Fondo Blur.")
    aspect = body.get("aspect", "9:16")
    if aspect not in ("9:16", "16:9"):
        raise E.UserError("Elige 9:16 o 16:9.")
    cues = E.parse_srt(body["srt"]) if body.get("srt") else None
    normalize = bool(body.get("normalize"))

    def work():
        stamp = time.strftime("%Y%m%d_%H%M%S")
        job.out_dir = E.OUTPUT_ROOT / f"{E.safe_name(job.title, 'video')}_{stamp}"
        job.out_dir.mkdir(parents=True, exist_ok=True)
        job.clips = [dict(s, status="QUEUED", progress=0.0, file=None) for s in segments]
        job.set("RENDERING", "Creando clips…")
        total = len(job.clips)
        for i, clip in enumerate(job.clips):
            job.runner.check()
            clip["status"] = "RENDERING"
            out = job.out_dir / f"{i + 1:02d}_{E.safe_name(clip['label'])}.mp4"

            def tick(v, clip=clip, i=i):
                clip["progress"] = v
                job.progress = (i + v) / total

            E.render_clip(job.runner, job.source, clip, mode, normalize, job.info["has_audio"],
                          cues, job.dir, out, tick, aspect=aspect)
            clip.update(status="DONE", progress=1.0, file=out.name)
        job.set("DONE", f"{total} clip(s) listos.", 1.0)
        save_history(job)

    start_task(job, work, keep_on_cancel=True)


# ---------------------------------------------------------------- persistencia
def load_json(name, default):
    try:
        return json.loads((E.DATA_DIR / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(name, data):
    try:
        E.DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = E.DATA_DIR / (name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(E.DATA_DIR / name)
    except OSError:
        pass  # guardar preferencias nunca debe romper el programa


def save_history(job):
    items = load_json("history.json", [])
    items.append({"title": job.title, "folder": str(job.out_dir), "clips": len(job.clips),
                  "date": time.strftime("%Y-%m-%d %H:%M")})
    save_json("history.json", items[-50:])


# ---------------------------------------------------------------- instalacion
INSTALL = {"running": False, "log": ""}


def install_missing():
    with LOCK:
        if INSTALL["running"]:
            return
        INSTALL.update(running=True, log="")

    def work():
        try:
            cmds = []
            d = E.diagnostics()
            if E.FROZEN:
                if not all(d.values()):
                    INSTALL["log"] = "Faltan archivos de la app. Vuelve a ejecutar el instalador."
                return
            if not d["yt-dlp"]:
                cmds.append([sys.executable, "-m", "pip", "install", "-U",
                             "yt-dlp[default,curl-cffi]", "deno"])
            if not (d["ffmpeg"] and d["ffprobe"]):
                if not (E.WIN and shutil.which("winget")):
                    INSTALL["log"] += "Instala FFmpeg desde https://ffmpeg.org/download.html\n"
                else:
                    cmds.append(["winget", "install", "--id", "Gyan.FFmpeg", "-e",
                                 "--accept-source-agreements", "--accept-package-agreements"])
            for cmd in cmds:
                code, tail = E.Runner().run(cmd)
                INSTALL["log"] += tail[-1500:] + f"\n(código {code})\n"
        except Exception as exc:
            INSTALL["log"] += f"No se pudo instalar: {exc}\n"
        finally:
            INSTALL["running"] = False

    threading.Thread(target=work, daemon=True).start()


def update_downloader():
    """Los sitios cambian seguido: pone al dia yt-dlp sin reinstalar la app."""
    if any(j.busy for j in JOBS.values()):
        raise E.UserError("Espera a que termine el proceso actual.")
    if E.FROZEN:
        cmd = (E.ytdlp_cmd() or [E.need("yt-dlp")]) + ["--ignore-config", "-U"]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default,curl-cffi]", "deno"]
    with LOCK:
        if INSTALL["running"]:
            raise E.UserError("Ya se está actualizando.")
        INSTALL.update(running=True, log="")
    try:
        code, tail = E.Runner().run(cmd)
    finally:
        INSTALL["running"] = False
    if code:
        raise E.UserError("No se pudo actualizar. Revisa tu conexión y prueba otra vez.\n" + tail[-300:])
    return {"ok": True}


def open_folder(path):
    Path(path).mkdir(parents=True, exist_ok=True)
    if E.WIN:
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def local_only(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost")  # evita DNS rebinding

    def reply(self, data, status=200, ctype="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def job(self, job_id):
        job = JOBS.get(job_id)
        if not job:
            raise E.UserError("Ese video ya no está cargado. Vuelve al paso 1.")
        return job

    def send_video(self, path):
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2) or end), size - 1)
            else:
                start = max(0, size - int(m.group(2)))
            status = 206
        if start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return
        self.send_response(status)
        self.send_header("Content-Type", mimetypes.guess_type(str(path))[0] or "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left:
                chunk = fh.read(min(262144, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def do_GET(self):
        if not self.local_only():
            return self.reply({"error": "Acceso no permitido"}, 403)
        parts = urlparse(self.path).path.strip("/").split("/")
        try:
            if parts == [""]:
                html = (HERE / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
                return self.reply(html.encode(), ctype="text/html; charset=utf-8")
            if parts == ["api", "diag"]:
                return self.reply({"tools": E.diagnostics(), "install": INSTALL, "frozen": E.FROZEN,
                                   "presets": load_json("presets.json", {})})
            if len(parts) == 3 and parts[:2] == ["api", "job"]:
                job = self.job(parts[2])
                data = job.public()
                data["plan"] = getattr(job, "plan_result", None)
                return self.reply(data)
            if len(parts) == 2 and parts[0] == "media":
                job = self.job(parts[1])
                if not job.preview or not Path(job.preview).is_file():
                    return self.reply({"error": "Sin vista previa"}, 404)
                return self.send_video(Path(job.preview))
            self.reply({"error": "No existe"}, 404)
        except E.UserError as exc:
            self.reply({"error": str(exc)}, 400)
        except (BrokenPipeError, ConnectionError):
            pass

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 5_000_000:
            raise E.UserError("Datos demasiado grandes (¿el .srt es correcto?).")
        return json.loads(self.rfile.read(length) or b"{}")

    def upload(self, query):
        name = unquote(query.get("name", ["video.mp4"])[0])
        ext = Path(name).suffix.lower()
        length = int(self.headers.get("Content-Length") or 0)
        if ext not in VIDEO_EXT:
            raise E.UserError("Ese archivo no parece un video (usa mp4, mov, mkv, webm…).")
        if length <= 0:
            raise E.UserError("El archivo está vacío.")
        E.TMP_ROOT.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(E.TMP_ROOT).free < length * 1.2:
            raise E.UserError("No hay espacio suficiente en disco.")
        job = Job()
        job.title, job.source = Path(name).stem, job.dir / ("source" + ext)
        try:
            with open(job.source, "wb") as fh:
                left = length
                while left:
                    chunk = self.rfile.read(min(1048576, left))
                    if not chunk:
                        raise E.UserError("La carga se interrumpió.")
                    fh.write(chunk)
                    left -= len(chunk)
        except BaseException:
            job.drop_temp()
            raise
        JOBS[job.id] = job
        start_task(job, lambda: ingest(job), keep_on_cancel=False)
        return {"id": job.id}

    def do_POST(self):
        url = urlparse(self.path)
        if not self.local_only() or self.headers.get("X-Token") != TOKEN:
            self.close_connection = True
            return self.reply({"error": "Recarga la página."}, 403)
        parts = url.path.strip("/").split("/")[1:]
        try:
            if parts == ["upload"]:
                return self.reply(self.upload(parse_qs(url.query)))
            body = self.read_json()
            if parts == ["url"]:
                link = str(body.get("url", "")).strip()
                if not re.match(r"^https?://\S+$", link):
                    raise E.UserError("Pega un link completo que empiece con http:// o https://")
                job = Job()
                JOBS[job.id] = job
                start_task(job, lambda: ingest(job, link, body.get("start"), body.get("end")), False)
                return self.reply({"id": job.id})
            if parts == ["presets"]:
                save_json("presets.json", body)
                return self.reply({"ok": True})
            if parts == ["install"]:
                install_missing()
                return self.reply({"ok": True})
            if parts == ["update"]:
                return self.reply(update_downloader())
            if parts == ["open"]:
                job = JOBS.get(body.get("id"))
                open_folder(job.out_dir if job and job.out_dir else E.OUTPUT_ROOT)
                return self.reply({"ok": True})
            if len(parts) == 2:
                job = self.job(parts[0])
                if parts[1] == "plan":
                    if not job.info or job.busy:
                        raise E.UserError("Espera a que termine el proceso actual.")
                    return self.reply(make_plan(job, body))
                if parts[1] == "render":
                    render(job, body)
                    return self.reply({"ok": True})
                if parts[1] == "cancel":
                    job.runner.cancel()
                    return self.reply({"ok": True})
                if parts[1] == "close":
                    job.runner.cancel()
                    for _ in range(50):
                        if not job.busy:
                            break
                        time.sleep(0.1)
                    job.drop_temp()
                    JOBS.pop(job.id, None)
                    return self.reply({"ok": True})
            self.reply({"error": "No existe"}, 404)
        except E.UserError as exc:
            self.close_connection = True
            self.reply({"error": str(exc)}, 400)
        except (ValueError, TypeError, KeyError):
            self.reply({"error": "Revisa los valores ingresados."}, 400)
        except OSError as exc:
            self.reply({"error": f"Problema con un archivo o carpeta: {exc}"}, 500)


def cleanup():
    for job in list(JOBS.values()):
        job.runner.cancel()
    time.sleep(0.3)
    for job in list(JOBS.values()):
        job.drop_temp()


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # en Windows permitiria dos apps en el mismo puerto
    daemon_threads = True


def start_server():
    for port in [*range(8765, 8785), 0]:
        try:
            return Server(("127.0.0.1", port), Handler)
        except OSError:
            continue
    raise OSError("No hay puertos libres")


def message(text, flags=0x40):
    return ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, flags | 0x10000)


def already_open():
    """Una sola ventana: si ya esta abierta, la trae al frente."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    already_open.mutex = kernel.CreateMutexW(None, False, "ReelsClipStudioApp")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    user = ctypes.windll.user32
    user.FindWindowW.restype = ctypes.c_void_p
    hwnd = ctypes.c_void_p(user.FindWindowW(None, APP_NAME))
    if hwnd:
        if user.IsIconic(hwnd):
            user.ShowWindow(hwnd, 9)
        user.SetForegroundWindow(hwnd)
    return True


def desktop():
    import webview
    if already_open():
        return
    E.sweep_temp()
    server = start_server()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    window = webview.create_window(
        APP_NAME, f"http://127.0.0.1:{server.server_address[1]}",
        width=1360, height=860, min_size=(480, 640), background_color="#121214")

    def closing():
        if any(j.busy for j in JOBS.values()):
            # Si / No, con aviso
            return message("Hay un video en proceso. ¿Cerrar y cancelarlo?", 0x04 | 0x30) == 6
        return True

    window.events.closing += closing
    try:
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(E.DATA_DIR / "ventana"))
    finally:
        cleanup()


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if E.FROZEN:
        try:
            return desktop()
        except Exception as exc:
            message(f"No se pudo abrir la app.\n{type(exc).__name__}: {exc}\n\n"
                    "Si falta Microsoft Edge WebView2, instálalo desde el sitio de Microsoft.", 0x10)
            return None
    if "--diag" in sys.argv:
        print(json.dumps(E.diagnostics()))
        return None
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.run())
    E.sweep_temp()
    server = start_server()
    address = f"http://127.0.0.1:{server.server_address[1]}"
    print(f"Reels Clip Studio abierto en {address}\nDeja esta ventana abierta. Ctrl+C para salir.", flush=True)
    if "--no-browser" not in sys.argv:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        cleanup()


if __name__ == "__main__":
    main()
