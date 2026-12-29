"""Prueba sin internet: crea un video sintetico y recorre todo el flujo."""
import shutil
import threading
import time

import engine as E


def run():
    E.TMP_ROOT.mkdir(parents=True, exist_ok=True)
    work = E.TMP_ROOT / f"selftest_{int(time.time())}"
    work.mkdir()
    failed = []

    def check(name, ok):
        print(("  OK    " if ok else "  FALLA ") + name)
        if not ok:
            failed.append(name)

    def rejects(fn):
        try:
            fn()
        except E.UserError:
            return True
        return False

    try:
        tools = E.diagnostics()
        check("ffmpeg y ffprobe instalados", tools["ffmpeg"] and tools["ffprobe"])
        check("yt-dlp instalado", tools["yt-dlp"])
        if not (tools["ffmpeg"] and tools["ffprobe"]):
            return 1
        runner = E.Runner()
        src = work / "source.mp4"
        # 30 s con un tramo mucho mas fuerte entre el segundo 18 y el 23
        code, tail = runner.run([
            E.need("ffmpeg"), "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=30",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=30",
            "-af", "volume='if(between(t,18,23),1,0.05)':eval=frame",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)])
        check("crear video sintético", code == 0)
        info = E.probe(src)
        check("leer duración y audio", 29 < info["duration"] < 31 and info["has_audio"])

        empty = work / "empty.mp4"
        empty.touch()
        bad = work / "bad.mp4"
        bad.write_bytes(b"no soy un video" * 100)
        check("rechazar archivo vacío", rejects(lambda: E.probe(empty)))
        check("rechazar archivo corrupto", rejects(lambda: E.probe(bad)))
        check("rechazar fin <= inicio", rejects(lambda: E.plan(30, 1, 5, 10, 10)))
        check("avisar conflicto de solape", E.plan(30, 5, 10).get("conflict") is True)
        over = E.plan(30, 5, 10, overlap="allow_overlap")["segments"]
        check("solape uniforme", [s["start"] for s in over] == [0, 5, 10, 15, 20])
        clamp = E.plan(30, 5, 10, overlap="clamp_duration")["segments"]
        check("ajustar duración", len(clamp) == 5 and clamp[0]["end"] == 6)

        levels = E.audio_energy(runner, src, 0, 30, lambda v: None)
        best = E.plan(30, 1, 5, levels=levels)["segments"][0]
        check("encontrar el momento más fuerte", 17 <= best["start"] <= 19)

        cues = E.parse_srt("1\n00:00:00,500 --> 00:00:02,500\nPrueba de subtítulos\n")
        for mode in ("crop", "blur_bg"):
            out = work / f"{mode}.mp4"
            seg = {"start": 0, "end": 3, "pan_x": 0.2}
            E.render_clip(runner, src, seg, mode, True, True, cues, work, out, lambda v: None)
            r = E.probe(out)
            check(f"render {mode} 1080x1920 H.264/AAC",
                  (r["width"], r["height"], r["vcodec"], r["acodec"]) == (1080, 1920, "h264", "aac"))

        killer = E.Runner()
        threading.Timer(1.0, killer.cancel).start()
        began = time.time()
        try:
            killer.run([E.need("ffmpeg"), "-v", "error", "-re", "-f", "lavfi", "-i",
                        "testsrc2=duration=60", "-f", "null", "-"])
            cancelled = False
        except E.Cancelled:
            cancelled = True
        check("cancelar mata el proceso", cancelled and time.time() - began < 10)
    except Exception as exc:
        check(f"error inesperado: {exc}", False)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("\nTodo bien." if not failed else f"\nFallaron {len(failed)} pruebas.")
    return 1 if failed else 0
