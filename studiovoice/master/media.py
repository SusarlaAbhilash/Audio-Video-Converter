"""FFmpeg helpers: probing, shot mezzanines, timeline segments, muxing and quality control."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from ..config import ROOT

FONTS = ROOT / "assets" / "fonts"


class MediaError(RuntimeError):
    pass


def run(cmd: list, timeout=6 * 3600, cancelled=None) -> str:
    p = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
    waited = 0
    while True:
        try:
            out, err = p.communicate(timeout=2); break
        except subprocess.TimeoutExpired:
            waited += 2
            if waited > timeout or (cancelled and cancelled()):
                p.kill(); p.communicate()
                raise MediaError("Cancelled" if waited <= timeout else "Encoding timed out") from None
    if p.returncode:
        raise MediaError(f"{Path(str(cmd[0])).name} failed: " + err.strip()[-1200:])
    return out if "ffprobe" in str(cmd[0]) else out + err


FF = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y"]


def probe(path) -> dict:
    return json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))


def frames_to_mezzanine(folder: Path, fps: int, out: Path, count: int):
    """Visually lossless 10-bit intermediate, so grading and scaling start from clean pixels."""
    run([*FF, "-framerate", str(fps), "-i", folder / "f%06d.png", "-frames:v", str(count), "-c:v", "libx264", "-preset", "veryfast", "-crf", "8", "-pix_fmt", "yuv420p10le", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p10le", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", out])


def conform(width, height, fps, fit, native_fps=None) -> list[str]:
    size = (f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,crop={width}:{height}" if fit == "fill" else f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black")
    rate = [] if native_fps and abs(native_fps - fps) < .01 else ["minterpolate=fps=%d:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1" % fps] if native_fps and fps > native_fps * 1.5 else [f"fps={fps}"]
    return rate + [size, "setsar=1"]


# Letter-spacing must stay 0: any other value makes libass place glyphs one by one, which breaks
# conjuncts and vowel signs in Telugu and every other Indic script.
def ass(cues, width, height, style="Default", size=None) -> str:
    fs = size or max(18, int(min(width, height * 1.9) * .030)); t = lambda s: f"{int(s // 3600)}:{int(s // 60 % 60):02d}:{s % 60:05.2f}"
    head = f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
    head += f"Style: Default,Noto Sans Telugu,{fs},&H00F4F4F4,&H000000FF,&H00101010,&H80000000,0,0,0,0,100,100,0,0,1,{max(1, fs // 16)},1,2,{width // 12},{width // 12},{int(height * .065)},1\nStyle: Title,Noto Serif Telugu,{int(height * .085)},&H00E8EDF2,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,60,60,20,1\nStyle: Credit,Noto Sans Telugu,{int(height * .034)},&H00B8C0C8,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,60,60,20,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    esc = lambda s: s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", "\\N")
    return head + "".join(f"Dialogue: 0,{t(a)},{t(b)},{c[0] if c else style},,0,0,0,,{c[1] if len(c) > 1 else ''}{esc(x)}\n" for a, b, x, *c in cues)


def card(texts, seconds, w, h, fps, enc, out, work: Path):
    """Title or credit card on black. texts: [(style, override, text)]."""
    f = work / (out.stem + ".ass"); n = int(round(seconds * fps))
    f.write_text(ass([(0, seconds, t, s, "{\\fad(700,700)}" + o) for s, o, t in texts], w, h), encoding="utf-8")
    run([*FF, "-f", "lavfi", "-i", f"color=black:s={w}x{h}:r={fps}", "-frames:v", str(n), "-vf", f"ass={f}:fontsdir={FONTS},format=yuv420p", *enc, out]); return n


def segment(src, start_frame, frames, w, h, fps, fit, native_fps, looks, enc, out, fade_in=0, fade_out=0, subs=None, cancelled=None):
    """One timeline clip: trimmed to exact frames, conformed, graded and encoded with the final settings."""
    vf = [f"trim=start={start_frame / native_fps:.6f}", "setpts=PTS-STARTPTS", *conform(w, h, fps, fit, native_fps), "tpad=stop_mode=clone:stop_duration=2", f"trim=end_frame={frames}", *looks]
    if fade_in:
        vf.append(f"fade=t=in:s=0:n={fade_in}")
    if fade_out:
        vf.append(f"fade=t=out:s={frames - fade_out}:n={fade_out}")
    if subs:
        vf.append(f"ass={subs}:fontsdir={FONTS}")
    run([*FF, "-i", src, "-vf", ",".join(vf) + ",format=yuv420p", "-r", str(fps), "-frames:v", str(frames), "-an", *enc, out], cancelled=cancelled)


def dissolve(a, a_start, b, b_start, frames, w, h, fps, fit, nfa, nfb, looks_a, looks_b, enc, out, subs=None):
    side = lambda i, s, nf, lk: f"[{i}:v]" + ",".join([f"trim=start={s / nf:.6f}", "setpts=PTS-STARTPTS", *conform(w, h, fps, fit, nf), "tpad=stop_mode=clone:stop_duration=2", f"trim=end_frame={frames + 1}", *lk, f"fps={fps}", "settb=AVTB", "format=yuv420p"])
    tail = f",ass={subs}:fontsdir={FONTS}" if subs else ""
    run([*FF, "-i", a, "-i", b, "-filter_complex", side(0, a_start, nfa, looks_a) + "[a];" + side(1, b_start, nfb, looks_b) + f"[b];[a][b]xfade=transition=fade:duration={frames / fps:.6f}:offset=0{tail},format=yuv420p[v]", "-map", "[v]", "-r", str(fps), "-frames:v", str(frames), *enc, out])


def concat(parts: list[Path], out: Path):
    l = out.with_suffix(".txt"); l.write_text("".join(f"file '{p.resolve()}'\n" for p in parts)); run([*FF, "-f", "concat", "-safe", "0", "-i", l, "-c", "copy", out])


def mux(video, audio: list[tuple], subs: list[tuple], meta: dict, out: Path):
    """audio: [(wav, codec, channels, bitrate, title, dialnorm)], subs: [(srt, iso, title)]."""
    cmd = [*FF, "-i", video]
    for a in audio:
        cmd += ["-i", a[0]]
    for s in subs:
        cmd += ["-i", s[0]]
    cmd += ["-map", "0:v:0", "-c:v", "copy"]
    for i, (_, codec, ch, br, title, dn) in enumerate(audio):
        cmd += ["-map", f"{i + 1}:a:0", f"-c:a:{i}", codec, f"-b:a:{i}", str(br), f"-ar:a:{i}", "48000", f"-ac:a:{i}", str(ch), f"-metadata:s:a:{i}", f"title={title}", f"-disposition:a:{i}", "default" if i == 0 else "0"]
        if codec == "ac3":
            cmd += [f"-dialnorm:a:{i}", str(dn)]
    for i, (_, iso, title) in enumerate(subs):
        cmd += ["-map", f"{len(audio) + 1 + i}:s:0", f"-c:s:{i}", "mov_text", f"-metadata:s:s:{i}", f"language={iso}", f"-metadata:s:s:{i}", f"title={title}", f"-metadata:s:s:{i}", f"handler_name={title}", f"-disposition:s:{i}", "0"]
    for k, v in meta.items():
        cmd += ["-metadata", f"{k}={v}"]
    run([*cmd, "-movflags", "+faststart", out])


def qc(path: Path, want: dict) -> dict:
    """Independent verification of the finished file. Every check states expected and actual."""
    p = probe(path); v = next((s for s in p["streams"] if s["codec_type"] == "video"), None); au = [s for s in p["streams"] if s["codec_type"] == "audio"]; su = [s for s in p["streams"] if s["codec_type"] == "subtitle"]; checks = []

    def check(name, expected, actual, ok=None):
        checks.append({"name": name, "expected": str(expected), "actual": str(actual), "ok": bool(expected == actual if ok is None else ok)})
    if not v:
        raise MediaError("The master has no video stream.")
    n, d = map(int, v["avg_frame_rate"].split("/"))
    check("Picture size", f"{want['width']}×{want['height']}", f"{v['width']}×{v['height']}"); check("Video codec", want["codec"], v["codec_name"]); check("Frame rate", want["fps"], round(n / max(1, d), 3), abs(n / max(1, d) - want["fps"]) < .02)
    check("Pixel format", "yuv420p", v["pix_fmt"]); check("Audio tracks", len(want["tracks"]), len(au))
    for t, s in zip(want["tracks"], au):
        check(f"Track {t['codec'].upper()}", f"{t['codec']} {t['channels']}ch 48000 Hz", f"{s['codec_name']} {s['channels']}ch {s['sample_rate']} Hz"); check("Bit rate", f"{t['bitrate'] // 1000} kb/s", f"{int(s.get('bit_rate', 0)) // 1000} kb/s", t["codec"] != "ac3" or int(s.get("bit_rate", 0)) == t["bitrate"])
    check("Subtitle tracks", len(want["subtitles"]), len(su)); check("Subtitle languages", ", ".join(want["subtitles"]) or "none", ", ".join(s.get("tags", {}).get("language", "?") for s in su) or "none")
    dur = float(p["format"]["duration"]); check("Running time", f"{want['seconds']:.2f}s", f"{dur:.2f}s", abs(dur - want["seconds"]) < .25)
    if au:
        check("Picture and sound length", "within 0.1s", f"{abs(float(v.get('duration', dur)) - float(au[0].get('duration', dur))):.3f}s apart", abs(float(v.get("duration", dur)) - float(au[0].get("duration", dur))) < .1)
    log = run(["ffmpeg", "-hide_banner", "-nostdin", "-i", path, "-map", "0:v:0", "-vf", "scale=320:-2,blackdetect=d=1.5:pic_th=.99:pix_th=.04,freezedetect=n=.0003:d=3", "-map", "0:a:0", "-af", "ebur128=peak=true", "-f", "null", "-"])
    errs = re.findall(r"(?:Error|error while|corrupt|Invalid data)[^\n]*", log); check("Full decode", "no errors", errs[0] if errs else "no errors")
    black = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)]; bad = [x for x in black if not any(a - .6 <= x[0] and x[1] <= b + .6 for a, b in want.get("black_ok", []))]
    check("Unexpected black", "none", ", ".join(f"{a:.1f}–{b:.1f}s" for a, b in bad) or "none")
    fr = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", log)]; fr = [x for x in fr if not any(a - .6 <= x <= b + .6 for a, b in want.get("black_ok", []))]; check("Frozen picture", "none", ", ".join(f"{x:.1f}s" for x in fr) or "none")
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", log); tp = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", log); lufs = float(i[-1]) if i else None
    if want.get("loudness_mode") == "programme" and lufs is not None:
        check("Loudness (EBU R128 meter)", f"{want['loudness']} LUFS ±1", f"{lufs} LUFS", abs(lufs - want["loudness"]) <= 1.0)
    elif want.get("dialogue_lufs") is not None:
        check("Dialogue loudness", f"{want['loudness']} LKFS ±2", f"{want['dialogue_lufs']:.1f} LKFS", abs(want["dialogue_lufs"] - want["loudness"]) <= 2)
    if tp and tp[-1] != "-inf":
        check("True peak", f"≤ {want['peak'] + .8:.1f} dBTP after encoding", f"{tp[-1]} dBTP", float(tp[-1]) <= want["peak"] + .8)
    return {"passed": all(c["ok"] for c in checks), "checks": checks, "programme_lufs": lufs, "size_bytes": path.stat().st_size, "seconds": round(dur, 3)}
