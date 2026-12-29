"""Motor: herramientas externas, descarga, analisis, planificacion y render."""
import array
import glob
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

WIN = os.name == "nt"
TMP_ROOT = Path(tempfile.gettempdir()) / "reels_clip_studio"
DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "ReelsClipStudio"
OUTPUT_ROOT = Path.home() / "Videos" / "ReelsClipStudio"
MIN_DUR, MAX_DUR, MAX_CLIPS = 3.0, 180.0, 30          # [ASUMIDO]
FROZEN = bool(getattr(sys, "frozen", False))
TOOLS_DIR = Path(sys.executable).parent / "tools"    # herramientas que trae el instalador
if FROZEN:  # asi yt-dlp tambien encuentra deno
    os.environ["PATH"] = str(TOOLS_DIR) + os.pathsep + os.environ.get("PATH", "")
NOWIN = {"creationflags": 0x08000000} if WIN else {}  # sin ventanas negras en Windows


class UserError(Exception):
    """Error con mensaje listo para mostrar a la persona."""


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- herramientas
def find_tool(name):
    exe = name + (".exe" if WIN else "")
    if FROZEN and (TOOLS_DIR / exe).is_file():
        return str(TOOLS_DIR / exe)
    found = shutil.which(name)
    if found:
        return found
    base_dir = Path(sys.executable).parent
    candidates = [base_dir / exe, base_dir / ".venv" / "Scripts" / exe]
    local = os.environ.get("LOCALAPPDATA")
    if local:  # winget no actualiza el PATH del programa que ya esta abierto
        candidates.append(Path(local) / "Microsoft/WinGet/Links" / exe)
        pattern = str(Path(local) / "Microsoft/WinGet/Packages/*FFmpeg*/**" / exe)
        candidates += [Path(p) for p in glob.glob(pattern, recursive=True)]
    return next((str(c) for c in candidates if c.is_file()), None)


def ytdlp_cmd():
    if FROZEN:  # sys.executable es la propia app, no Python
        exe = find_tool("yt-dlp")
        return [exe] if exe else None
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp"]
    except Exception:
        exe = find_tool("yt-dlp")
        return [exe] if exe else None


def diagnostics():
    return {"ffmpeg": bool(find_tool("ffmpeg")), "ffprobe": bool(find_tool("ffprobe")),
            "yt-dlp": bool(ytdlp_cmd())}


def need(name):
    path = find_tool(name)
    if not path:
        raise UserError(f"Falta {name}. Abre la pantalla de diagnóstico para instalarlo.")
    return path


# ---------------------------------------------------------------- procesos
def kill_tree(proc):
    if proc.poll() is not None:
        return
    try:
        if WIN:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           capture_output=True, **NOWIN)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        proc.kill()


class Runner:
    """Ejecuta subprocesos que se pueden cancelar desde otro hilo."""

    def __init__(self):
        self.cancel_event = threading.Event()
        self._procs = set()
        self._lock = threading.Lock()

    def check(self):
        if self.cancel_event.is_set():
            raise Cancelled()

    def cancel(self):
        self.cancel_event.set()
        with self._lock:
            for p in list(self._procs):
                kill_tree(p)

    def run(self, cmd, on_line=None, cwd=None):
        """Devuelve (codigo, ultimas lineas de la salida)."""
        self.check()
        kw = dict(NOWIN) if WIN else {"start_new_session": True}
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
                   PYINSTALLER_RESET_ENVIRONMENT="1")
        with self._lock:
            self.check()
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, cwd=cwd, env=env, text=True,
                                    encoding="utf-8", errors="replace", **kw)
            self._procs.add(proc)
        tail = []
        try:
            for line in proc.stdout:
                line = line.rstrip()
                tail = (tail + [line])[-40:]
                if on_line:
                    on_line(line)
            proc.wait()
        finally:
            kill_tree(proc)
            proc.wait()
            with self._lock:
                self._procs.discard(proc)
        self.check()
        return proc.returncode, "\n".join(tail)


# ---------------------------------------------------------------- inspeccion
def probe(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise UserError("El archivo está vacío o no existe.")
    r = subprocess.run([need("ffprobe"), "-v", "error", "-print_format", "json",
                        "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", **NOWIN)
    try:
        data = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        data = {}
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float(data.get("format", {}).get("duration") or 0)
    except ValueError:
        duration = 0
    if r.returncode or not video or not math.isfinite(duration) or duration < 1:
        raise UserError("No pude leer el video: está dañado, no es un video o dura menos de 1 segundo.")
    return {"duration": duration, "width": video.get("width"), "height": video.get("height"),
            "vcodec": video.get("codec_name"), "acodec": audio.get("codec_name") if audio else None,
            "has_audio": bool(audio)}


def browser_can_play(path, info):
    ext = Path(path).suffix.lower()
    if ext in (".mp4", ".m4v", ".mov"):
        return info["vcodec"] == "h264" and info["acodec"] in (None, "aac", "mp3")
    return ext == ".webm"


def make_preview(runner, source, out, duration, progress):
    """Copia ligera para ver en el navegador (el render final usa el original)."""
    code, tail = runner.run(
        [need("ffmpeg"), "-y", "-v", "error", "-progress", "pipe:1", "-nostats", "-i", str(source),
         "-map", "0:v:0", "-map", "0:a:0?", "-vf", "scale=-2:'min(480,ih)',format=yuv420p",
         "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-c:a", "aac", "-b:a", "96k",
         "-movflags", "+faststart", str(out)],
        on_line=lambda l: _ff_progress(l, duration, progress))
    if code:
        raise UserError("No pude preparar la vista previa (códec no compatible).\n" + tail[-300:])


def _ff_progress(line, duration, progress):
    m = re.match(r"out_time_(?:us|ms)=(\d+)", line)
    if m and duration:
        progress(min(0.99, int(m.group(1)) / 1e6 / duration))


# ---------------------------------------------------------------- descarga
def friendly_download_error(text):
    low = text.lower()
    rules = [
        (("drm",), "El video tiene protección DRM y no se puede descargar."),
        (("login", "log in", "sign in", "cookies", "private", "rate-limit", "authentication",
          "subscriber", "members-only"),
         "El sitio pide iniciar sesión (video privado, restringido o límite del sitio)."),
        (("geo", "not available in your country", "your location"), "El video está bloqueado en tu país."),
        (("403", "impersonat", "cloudflare"), "El sitio rechazó la descarga (bloqueo anti-bots)."),
        (("unsupported url",), "Ese link no es de un video que se pueda leer."),
        (("404", "not found", "unavailable", "does not exist", "removed"), "El video no existe o fue borrado."),
        (("getaddrinfo", "timed out", "connection", "resolve", "network", "proxy"),
         "No hay conexión o el sitio no responde."),
    ]
    msg = next((m for keys, m in rules if any(k in low for k in keys)), "No se pudo descargar el video.")
    detail = next((l for l in reversed(text.splitlines()) if "ERROR" in l), text.strip()[-300:])
    return f"{msg}\nQué hacer: descárgalo por tu cuenta y arrástralo aquí como archivo.\nDetalle: {detail[:400]}"


def download(runner, url, workdir, progress, start=None, end=None):
    """YouTube: con deno suele ofrecer solo 360p, asi que primero va sin el."""
    if not re.search(r"youtu\.?be", url or ""):
        return _download(runner, url, workdir, progress, start, end)
    first = None
    for extra in (["--no-js-runtimes"], ["--no-js-runtimes"], []):  # YouTube corta conexiones a ratos
        try:
            return _download(runner, url, workdir, progress, start, end, extra)
        except UserError as exc:
            first = first or exc
            for item in Path(workdir).glob("source.*"):
                item.unlink(missing_ok=True)
            if runner.cancel_event.wait(2):
                raise Cancelled() from None
    raise first


def _download(runner, url, workdir, progress, start, end, extra=()):
    if not re.match(r"^https?://\S+$", url or ""):
        raise UserError("Pega un link completo que empiece con http:// o https://")
    base = ytdlp_cmd()
    if not base:
        raise UserError("Falta yt-dlp. Abre la pantalla de diagnóstico para instalarlo.")
    common = base + ["--ignore-config", "--no-playlist", "--no-warnings", "--encoding", "utf-8", *extra,
                     "--ffmpeg-location", str(Path(need("ffmpeg")).parent)]
    meta = {}

    def grab(line):
        if line.startswith("{"):
            try:
                meta.update(json.loads(line))
            except json.JSONDecodeError:
                pass

    code, tail = runner.run(common + ["-J", "--", url], on_line=grab)
    if code:
        raise UserError(friendly_download_error(tail))
    if meta.get("is_live"):
        raise UserError("Ese directo todavía está en vivo. Espera a que termine o usa el VOD o un clip.")

    args = common + [
        "--newline", "--progress-template", "download:PCT %(progress._percent_str)s",
        "-f", "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b", "-S", "vcodec:h264,acodec:aac",
        "--merge-output-format", "mp4", "-o", str(Path(workdir) / "source.%(ext)s")]
    if start is not None or end is not None:
        if start is not None and end is not None and end <= start:
            raise UserError("En el tramo a descargar, el final debe ser mayor que el inicio.")
        args += ["--download-sections", f"*{start or 0}-{'inf' if end is None else end}"]

    def pct(line):
        m = re.match(r"PCT\s+([\d.]+)%", line)
        progress(float(m.group(1)) / 100 if m else None)

    code, tail = runner.run(args + ["--", url], on_line=pct)
    files = [f for f in Path(workdir).glob("source.*")
             if f.suffix.lower() not in (".part", ".ytdl", ".json")]
    if code or not files:
        raise UserError(friendly_download_error(tail))
    return max(files, key=lambda f: f.stat().st_size), meta.get("title") or "video"


# ---------------------------------------------------------------- planificacion
def validate_window(duration, ws, we):
    ws = 0.0 if ws is None else float(ws)
    we = duration if we is None else float(we)
    if not (math.isfinite(ws) and math.isfinite(we)):
        raise UserError("La ventana de tiempo no es válida.")
    if we <= ws:
        raise UserError("El final de la ventana debe ser mayor que el inicio.")
    if ws < 0 or ws >= duration:
        raise UserError("El inicio de la ventana está fuera del video.")
    return ws, min(we, duration)


def audio_energy(runner, source, ws, we, progress):
    """Volumen (RMS) por segundo dentro de la ventana."""
    rate = 4000
    raw = TMP_ROOT / f"pcm_{uuid.uuid4().hex}.raw"
    try:
        code, _ = runner.run(
            [need("ffmpeg"), "-y", "-v", "error", "-progress", "pipe:1", "-nostats",
             "-ss", str(ws), "-t", str(we - ws), "-i", str(source), "-vn", "-ac", "1",
             "-ar", str(rate), "-f", "s16le", str(raw)],
            on_line=lambda l: _ff_progress(l, we - ws, progress))
        if code:
            raise UserError("No pude analizar el audio de este video.")
        levels = []
        with open(raw, "rb") as fh:
            while True:
                chunk = fh.read(rate * 2)
                if len(chunk) < 2:
                    break
                runner.check()
                samples = array.array("h", chunk[: len(chunk) // 2 * 2])
                if sys.byteorder == "big":
                    samples.byteswap()
                levels.append(math.sqrt(sum(s * s for s in samples) / len(samples)))
        return levels
    finally:
        raw.unlink(missing_ok=True)


def peak_starts(levels, ws, we, count, dur):
    size = max(1, int(round(dur)))
    prefix = [0.0]
    for v in levels:
        prefix.append(prefix[-1] + v)
    last = max(0, len(levels) - size)
    ranked = sorted(range(last + 1), key=lambda i: prefix[min(i + size, len(levels))] - prefix[i],
                    reverse=True)
    chosen = []
    for i in ranked:
        t = min(ws + i, we - dur)
        if all(abs(t - c) >= dur for c in chosen):
            chosen.append(t)
            if len(chosen) == count:
                break
    return sorted(chosen)


def plan(duration, count, dur, ws=None, we=None, overlap=None, levels=None):
    """overlap: None (preguntar), 'allow_overlap' o 'clamp_duration'."""
    ws, we = validate_window(duration, ws, we)
    avail = we - ws
    count, dur = int(count), float(dur)
    if not 1 <= count <= MAX_CLIPS:
        raise UserError(f"La cantidad de clips debe estar entre 1 y {MAX_CLIPS}.")
    if not MIN_DUR <= dur <= MAX_DUR:
        raise UserError(f"La duración debe estar entre {MIN_DUR:.0f} y {MAX_DUR:.0f} segundos.")
    if count * dur > avail + 0.05:
        if overlap == "clamp_duration":
            dur = avail / count
            if dur < MIN_DUR:  # tambien hay que bajar la cantidad
                count = max(1, int(avail // MIN_DUR))
                dur = avail / count
        elif overlap == "allow_overlap" and dur <= avail:
            pass
        else:
            return {"conflict": True, "needed": count * dur, "available": avail,
                    "can_overlap": dur <= avail}
    fits = count * dur <= avail + 0.05
    starts = []
    if levels and fits:
        starts = peak_starts(levels, ws, we, count, dur)
    elif levels:
        starts = sorted(peak_starts(levels, ws, we, count, dur))
    if len(starts) < count:  # reparto uniforme (tambien con solape uniforme)
        if count == 1:
            starts = [ws]
        else:
            step = (avail - dur) / (count - 1)
            starts = [ws + i * step for i in range(count)]
    return {"segments": [{"start": round(s, 2), "end": round(min(s + dur, we), 2),
                          "pan_x": 0.5, "label": f"Clip {i + 1}"} for i, s in enumerate(starts)]}


def validate_segments(segments, duration):
    if not isinstance(segments, list) or not 1 <= len(segments) <= MAX_CLIPS:
        raise UserError("No hay clips que renderizar.")
    out = []
    for i, s in enumerate(segments, 1):
        try:
            a, b, pan = float(s["start"]), float(s["end"]), float(s.get("pan_x", 0.5))
        except (KeyError, TypeError, ValueError):
            raise UserError(f"Clip {i}: revisa los tiempos.")
        if not all(map(math.isfinite, (a, b, pan))) or b <= a:
            raise UserError(f"Clip {i}: el final debe ser mayor que el inicio.")
        if a < 0 or b > duration + 0.05:
            raise UserError(f"Clip {i}: se sale del video.")
        if b - a < 1 or b - a > MAX_DUR:
            raise UserError(f"Clip {i}: debe durar entre 1 y {MAX_DUR:.0f} segundos.")
        out.append({"start": a, "end": min(b, duration), "pan_x": min(1.0, max(0.0, pan)),
                    "label": str(s.get("label") or f"Clip {i}")[:60]})
    return out


# ---------------------------------------------------------------- subtitulos
def parse_srt(text):
    cues = []
    stamp = r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})"
    for block in re.split(r"\n\s*\n", text.replace("\r", "").lstrip("\ufeff")):
        lines = block.strip().split("\n")
        for n, line in enumerate(lines):
            m = re.search(stamp + r"\s*-->\s*" + stamp, line)
            if m:
                g = m.groups()
                t = [int(g[k]) * 3600 + int(g[k + 1]) * 60 + int(g[k + 2])
                     + int(g[k + 3].ljust(3, "0")) / 1000 for k in (0, 4)]
                body = "\n".join(lines[n + 1:]).strip()
                if body and t[1] > t[0]:
                    cues.append((t[0], t[1], body))
                break
    if not cues:
        raise UserError("El archivo .srt no tiene subtítulos válidos.")
    return cues


def write_clip_srt(cues, start, end, path):
    def fmt(t):
        ms = int(round(t * 1000))
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    rows = [(max(a, start) - start, min(b, end) - start, body)
            for a, b, body in cues if b > start and a < end]
    Path(path).write_text("".join(f"{i}\n{fmt(a)} --> {fmt(b)}\n{body}\n\n"
                                  for i, (a, b, body) in enumerate(rows, 1)), encoding="utf-8")
    return bool(rows)


# ---------------------------------------------------------------- render
def safe_name(text, fallback="clip"):
    name = re.sub(r"[^\w \-]", "", text or "").strip()[:50].strip()
    reserved = re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", name)
    return fallback if not name or reserved else name


def render_clip(runner, source, seg, mode, normalize, has_audio, cues, workdir, out, progress, aspect="9:16"):
    dur = seg["end"] - seg["start"]
    W, H, BW, BH = (1920, 1080, 480, 270) if aspect == "16:9" else (1080, 1920, 270, 480)
    if mode == "blur_bg":
        chain = (f"[0:v]split[a][b];"
                 f"[a]scale={BW}:{BH}:force_original_aspect_ratio=increase,crop={BW}:{BH},"
                 f"gblur=sigma=8,scale={W}:{H}[bg];"
                 f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];"
                 f"[bg][fg]overlay=(W-w)/2:(H-h)/2")
    else:
        chain = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase:force_divisible_by=2,"
                 f"crop={W}:{H}:(iw-{W})*{seg['pan_x']:.4f}:(ih-{H})/2")
    srt = Path(workdir) / "sub.srt"
    if cues and write_clip_srt(cues, seg["start"], seg["end"], srt):
        # ruta relativa (cwd=workdir): evita los problemas de "C:\" en el filtro
        chain += (",subtitles=sub.srt:force_style='FontName=Arial,FontSize=13,Bold=1,"
                  "Outline=2,MarginV=70,MarginL=30,MarginR=60'")
    chain += ",fps=30,setsar=1,format=yuv420p[v]"
    cmd = [need("ffmpeg"), "-y", "-v", "error", "-progress", "pipe:1", "-nostats",
           "-ss", f"{seg['start']:.3f}", "-t", f"{dur:.3f}", "-i", str(source)]
    if not has_audio:  # Reels se porta mejor con pista de audio
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    cmd += ["-filter_complex", chain, "-map", "[v]", "-map", "0:a:0" if has_audio else "1:a:0"]
    if normalize and has_audio:
        cmd += ["-af", "loudnorm=I=-14:TP=-1.5:LRA=11"]
    part = Path(workdir) / "render.mp4"
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            "-t", f"{dur:.3f}", "-movflags", "+faststart", str(part)]
    try:
        code, tail = runner.run(cmd, cwd=str(workdir),
                                on_line=lambda l: _ff_progress(l, dur, progress))
        if code:
            raise UserError("FFmpeg no pudo crear el clip.\n" + tail[-400:])
        shutil.move(str(part), str(out))
    finally:
        part.unlink(missing_ok=True)
        srt.unlink(missing_ok=True)


def sweep_temp(max_age_hours=12):
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    for item in TMP_ROOT.iterdir():
        try:
            if time.time() - item.stat().st_mtime > max_age_hours * 3600:
                shutil.rmtree(item) if item.is_dir() else item.unlink()
        except OSError:
            pass
