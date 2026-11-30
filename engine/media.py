"""Media helpers: assembly (ffmpeg), captions (ASS), thumbnails (Pillow), storyboard, fallback TTS."""
from __future__ import annotations

import json
import math
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parent
CFG = json.loads((ENGINE / "config.json").read_text(encoding="utf-8"))
PRESETS = json.loads((ENGINE / "presets.json").read_text(encoding="utf-8"))
W, H = CFG["output_resolution"]
FPS = CFG["output_fps"]
VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
AUDIO_EXT = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
NAVY = (12, 20, 41)


# ----------------------------------------------------------------------------- small utils
def run(cmd: list[str], cwd: Path | None = None) -> str:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"command failed ({p.returncode}): {' '.join(cmd)}\n{p.stderr[-3000:]}")
    return p.stdout


def probe_duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
    return float(out.strip() or 0)


def has_audio(path: Path) -> bool:
    out = run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
               str(path)])
    return bool(out.strip())


def find_file(folder: Path, stem: str, exts) -> Path | None:
    for ext in exts:
        p = folder / f"{stem}{ext}"
        if p.exists():
            return p
    return None


def load_episode(d: Path) -> dict:
    return json.loads((d / "episode.json").read_text(encoding="utf-8-sig"))


# ----------------------------------------------------------------------------- storyboard
def gen_length_for(dur: float, supported=(5, 10)) -> int:
    for s in supported:
        if dur <= s:
            return s
    return supported[-1]


def storyboard(d: Path) -> str:
    ep = load_episode(d)
    v = ep["video"]
    pre = PRESETS[v["preset_key"]]
    lines = [f"Episode {ep['episode_id']} | preset {v['preset_key']} | runtime {v['runtime_s']}s",
             f"Style prefix: {pre['style_prefix']}", ""]
    for i, s in enumerate(v["scenes"], 1):
        dur = s["end_s"] - s["start_s"]
        g = gen_length_for(dur)
        hold = max(0, dur - g)
        lines.append(f"scene_{i:02d}  {s['beat']:<7} {s['start_s']:>3}-{s['end_s']:<3}s  dur {dur:>2}s  "
                     f"-> generate {g}s clip{f' (+{hold}s held/extended)' if hold else ''}")
        lines.append(f"   save clip : episodes/{ep['episode_id']}/clips/scene_{i:02d}.mp4")
        lines.append(f"   keyframe  : episodes/{ep['episode_id']}/images/scene_{i:02d}.png (optional)")
        lines.append(f"   prompt    : {pre['style_prefix']} {s['visual_prompt']}")
        lines.append(f"   overlay   : {s['overlay_text']}")
        lines.append("")
    lines.append(f"Voiceover  : episodes/{ep['episode_id']}/audio/vo.mp3 (whole track) "
                 f"OR audio/scene_XX.mp3 (one per scene)")
    return "\n".join(lines)


# ----------------------------------------------------------------------------- captions (ASS)
def ass_color(rgb: str, alpha: int = 0) -> str:
    rgb = rgb.lstrip("#")
    r, g, b = rgb[0:2], rgb[2:4], rgb[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def ass_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def ass_text(s: str) -> str:
    return s.replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def chunk_words(text: str, max_words: int, max_chars: int) -> list[str]:
    words = text.split()
    chunks, cur = [], []
    for w in words:
        trial = " ".join(cur + [w])
        if cur and (len(cur) >= max_words or len(trial) > max_chars):
            chunks.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
        # break after sentence-ending punctuation to keep chunks natural
        if re.search(r"[.?!:]['’\"]?$", w) and cur:
            chunks.append(" ".join(cur))
            cur = []
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def safe_zone(preset_key: str) -> tuple[int, int]:
    """(top, bottom) y-range free of captions for a preset."""
    cs = PRESETS[preset_key]["captions"]
    if cs["alignment"] >= 7:  # captions at top
        return cs["margin_v"] + int(cs["size"] * 2.6), H - 200
    return 150, H - cs["margin_v"] - int(cs["size"] * 1.6)


def insert_layout(preset_key: str, n_labels: int, img_w: int, img_h: int) -> tuple[int, int, int]:
    """For a scene with a phone insert: labels stack from top, phone fills the rest. Returns (label_y0, phone_y, phone_w)."""
    top, bottom = safe_zone(preset_key)
    gap = PRESETS[preset_key]["overlay"]["line_gap"]
    label_y0 = top + 40
    phone_y = top + n_labels * gap + 10 if n_labels else top
    avail_h = bottom - phone_y - 100  # mockup adds bezel + shadow padding
    phone_w = int(min(600, max(280, avail_h * img_w / img_h)))
    return label_y0, phone_y, phone_w


def build_ass(ep: dict, spans: list[tuple[float, float]], captions: bool, overlays: bool,
              label_y_override: dict[int, int] | None = None) -> str:
    label_y_override = label_y_override or {}
    v = ep["video"]
    pre = PRESETS[v["preset_key"]]
    cs = pre["captions"]
    ov = pre["overlay"]
    font = CFG["caption_fonts"][v["preset_key"]]
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{cs['size']},{ass_color(cs['color'])},{ass_color(cs['highlight'])},{ass_color(cs['outline_color'])},{ass_color('#000000', 128)},-1,0,0,0,100,100,0,0,1,{cs['outline']},{cs['shadow']},{cs['alignment']},80,80,{cs['margin_v']},1
Style: Trans,{font},{int(cs['size'] * 0.62)},{ass_color(cs['translation_color'])},{ass_color('#FFFFFF')},{ass_color(cs['outline_color'])},{ass_color('#000000', 128)},-1,0,0,0,100,100,0,0,1,{max(2, cs['outline'] - 2)},0,{cs['alignment']},80,80,{cs['margin_v'] - (int(cs['size'] * 1.35) if cs['alignment'] >= 7 else -int(cs['size'] * 1.1))},1
Style: Label,{font},{ov['size']},{ass_color(ov['text_color'])},{ass_color('#FFFFFF')},{ass_color(ov['box_color'])},{ass_color('#000000', 160)},-1,0,0,0,100,100,0,0,3,{ov['box_pad']},0,5,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for si, (s, (a, b)) in enumerate(zip(v["scenes"], spans), 1):
        scene_end = s["end_s"]
        if captions:
            chunks = chunk_words(s["voiceover"], cs["max_words"], cs["max_chars"])
            weights = [max(3, len(c)) for c in chunks]
            total = sum(weights)
            t = a
            for c, wgt in zip(chunks, weights):
                d = (b - a) * wgt / total
                txt = ass_text(c.upper() if cs.get("uppercase") else c)
                ev.append(f"Dialogue: 2,{ass_time(t)},{ass_time(t + d)},Cap,,0,0,0,,{{\\fad(60,0)}}{txt}")
                t += d
            if v.get("caption_mode") == "bilingual" and s.get("caption_translation"):
                ev.append(f"Dialogue: 2,{ass_time(a)},{ass_time(b)},Trans,,0,0,0,,{ass_text(s['caption_translation'])}")
        if overlays and s.get("overlay_text"):
            items = s["overlay_text"]
            dur = scene_end - s["start_s"]
            step = min(1.2, dur / (len(items) + 1))
            y0 = label_y_override.get(si, ov["y_start"])
            for k, item in enumerate(items):
                st = s["start_s"] + 0.25 + k * step
                y = y0 + k * ov["line_gap"]
                ev.append(f"Dialogue: 1,{ass_time(st)},{ass_time(scene_end - 0.05)},Label,,0,0,0,,"
                          f"{{\\pos({W // 2},{y})\\fad(150,0)}}{ass_text(item)}")
    return head + "\n".join(ev) + "\n"


# ----------------------------------------------------------------------------- phone mockup insert
def phone_mockup(screenshot: Path, dest: Path, width: int = 600) -> Path:
    shot = Image.open(screenshot).convert("RGB")
    sw = width
    sh = int(shot.height * sw / shot.width)
    shot = shot.resize((sw, sh), Image.LANCZOS)
    bezel, r_in, r_out = 20, 46, 64
    pw, ph = sw + bezel * 2, sh + bezel * 2
    pad = 40
    canvas = Image.new("RGBA", (pw + pad * 2, ph + pad * 2), (0, 0, 0, 0))
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((pad, pad + 14, pad + pw, pad + ph + 14), r_out, fill=(0, 0, 0, 150))
    canvas = Image.alpha_composite(canvas, shadow.filter(ImageFilter.GaussianBlur(18)))
    body = ImageDraw.Draw(canvas)
    body.rounded_rectangle((pad, pad, pad + pw, pad + ph), r_out, fill=(17, 17, 24, 255), outline=(70, 70, 90, 255),
                           width=3)
    mask = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, sw, sh), r_in, fill=255)
    canvas.paste(shot, (pad + bezel, pad + bezel), mask)
    canvas.save(dest)
    return dest


# ----------------------------------------------------------------------------- assembly
def normalize_segment(src: Path | None, still: Path | None, dur: float, dest: Path, keep_audio: bool) -> None:
    vf_cover = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
    if src is not None:
        vf = (f"{vf_cover},fps={FPS},tpad=stop_mode=clone:stop_duration={dur + 1},"
              f"trim=duration={dur},setpts=PTS-STARTPTS,format=yuv420p")
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src)]
        if keep_audio and has_audio(src):
            # native Higgsfield audio (voice + music): short fades soften the music seam at every cut
            af = (f"aresample=48000,aformat=channel_layouts=stereo,afade=t=in:d=0.04,apad,atrim=0:{dur},"
                  f"afade=t=out:st={max(0.0, dur - 0.10):.3f}:d=0.10,asetpts=PTS-STARTPTS")
            cmd += ["-filter_complex", f"[0:v]{vf}[v];[0:a]{af}[a]", "-map", "[v]", "-map", "[a]"]
        else:
            cmd += ["-f", "lavfi", "-t", str(dur), "-i", "anullsrc=r=48000:cl=stereo",
                    "-filter_complex", f"[0:v]{vf}[v]", "-map", "[v]", "-map", "1:a"]
    else:  # still keyframe -> slow push-in
        frames = int(round(dur * FPS))
        vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
              f"zoompan=z='min(zoom+0.0007,1.10)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
              f"trim=duration={dur},format=yuv420p")
        cmd = ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(still), "-f", "lavfi", "-t", str(dur),
               "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex", f"[0:v]{vf}[v]", "-map", "[v]", "-map", "1:a"]
    cmd += ["-t", str(dur), "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(dest)]
    run(cmd)


def scene_parts(clips: Path, i: int) -> list[Path]:
    """clips/scene_03.mp4, or several parts clips/scene_03a.mp4, scene_03b.mp4 … (one beat, several renders)."""
    single = find_file(clips, f"scene_{i:02d}", VIDEO_EXT)
    parts = sorted(p for p in clips.glob(f"scene_{i:02d}[a-z].*") if p.suffix.lower() in VIDEO_EXT)
    return parts if parts else ([single] if single else [])


def join_parts(parts: list[Path], dest: Path) -> Path:
    """Concatenate several renders of one beat (re-encoded to a common format, audio kept)."""
    if len(parts) == 1:
        return parts[0]
    cmd, filt, labels = ["ffmpeg", "-v", "error", "-y"], [], ""
    for k, p in enumerate(parts):
        cmd += ["-i", str(p)]
    n = len(parts)
    for k, p in enumerate(parts):
        filt.append(f"[{k}:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS},"
                    f"format=yuv420p[v{k}]")
        if has_audio(p):
            filt.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,afade=t=in:d=0.04[a{k}]")
        else:
            filt.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{probe_duration(p):.3f}[a{k}]")
        labels += f"[v{k}][a{k}]"
    filt.append(f"{labels}concat=n={n}:v=1:a=1[v][a]")
    run(cmd + ["-filter_complex", ";".join(filt), "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset",
               "veryfast", "-crf", "16", "-c:a", "aac", "-b:a", "192k", str(dest)])
    return dest


def clip_duration(clips: Path, i: int) -> float | None:
    parts = scene_parts(clips, i)
    return sum(probe_duration(p) for p in parts) if parts else None


def retime_episode(d: Path) -> dict:
    """Native-audio workflow: make each scene exactly as long as its rendered clip(s) (whole seconds, never
    shorter than the clip so speech is not cut). Rewrites episode.json; keeps a backup in build/."""
    ep = load_episode(d)
    v = ep["video"]
    clips = d / "clips"
    (d / "build").mkdir(exist_ok=True)
    (d / "build" / "episode.before_retime.json").write_text(json.dumps(ep, indent=2, ensure_ascii=False),
                                                            encoding="utf-8")
    t, report = 0, []
    for i, s in enumerate(v["scenes"], 1):
        old = s["end_s"] - s["start_s"]
        cd = clip_duration(clips, i)
        new = old if cd is None else max(1, math.ceil(cd - 0.05))
        s["start_s"], s["end_s"] = t, t + new
        t += new
        report.append({"scene": i, "beat": s["beat"], "planned_s": old, "clip_s": None if cd is None else round(cd, 2),
                       "new_s": new})
    v["runtime_s"] = t
    (d / "episode.json").write_text(json.dumps(ep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    lo, hi = CFG["runtime_min_s"], CFG["runtime_max_s"]
    ok = lo <= t <= hi
    return {"runtime_s": t, "runtime_ok": ok, "scenes": report,
            "advice": None if ok else (f"total {t}s is outside {lo}-{hi}s: " +
                                       ("regenerate a beat longer / add a part (scene_XXb)" if t < lo
                                        else "regenerate the longest beat shorter or trim its line"))}


# ----------------------------------------------------------------------------- speech alignment (whisper)
WHISPER_MODEL = ENGINE / "models" / "ggml-base.en.bin"


def transcribe(media: Path, cwd: Path, out_name: str = "transcript.srt") -> list[tuple[float, float, str]]:
    """Transcribe with ffmpeg's built-in whisper.cpp filter. Returns [(start, end, text)]."""
    if not WHISPER_MODEL.exists():
        return []
    rel_model = Path(__import__("os").path.relpath(WHISPER_MODEL, cwd)).as_posix()
    out = cwd / out_name
    out.unlink(missing_ok=True)
    run(["ffmpeg", "-v", "error", "-y", "-i", media.name if media.parent == cwd else str(media), "-vn", "-af",
         f"aresample=16000,aformat=channel_layouts=mono,whisper=model={rel_model}:language=en:"
         f"destination={out_name}:format=srt", "-f", "null", "-"], cwd=cwd)
    if not out.exists():
        return []
    segs = []
    for m in re.finditer(r"(\d+):(\d+):(\d+)[,.](\d+) --> (\d+):(\d+):(\d+)[,.](\d+)\s*\n(.+?)(?:\n\s*\n|\Z)",
                         out.read_text(encoding="utf-8", errors="replace"), re.S):
        g = m.groups()
        st = int(g[0]) * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000
        en = int(g[4]) * 3600 + int(g[5]) * 60 + int(g[6]) + int(g[7]) / 1000
        segs.append((st, en, g[8].strip().replace("\n", " ")))
    return segs


def _norm_words(s: str) -> list[str]:
    import unicodedata
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9']+", s)


def align_spans(scenes: list[dict], segs: list[tuple[float, float, str]]) -> tuple[list, list]:
    """Caption span per scene from real speech timing + a script-vs-speech similarity check."""
    import difflib
    spans, checks = [], []
    for i, s in enumerate(scenes, 1):
        a0, b0 = s["start_s"], s["end_s"]
        inside = [g for g in segs if a0 - 0.2 <= (g[0] + g[1]) / 2 <= b0 + 0.2]
        if inside:
            a = max(a0, min(g[0] for g in inside))
            b = min(b0, max(g[1] for g in inside))
            spans.append((a, max(a + 0.6, b)))
        else:
            spans.append((a0 + 0.1, b0 - 0.2))
        heard = " ".join(g[2] for g in inside)
        sim = difflib.SequenceMatcher(None, _norm_words(s["voiceover"]), _norm_words(heard)).ratio()
        checks.append({"scene": i, "beat": s["beat"], "similarity": round(sim, 2), "heard": heard,
                       "ok": sim >= 0.55})
    return spans, checks


def assemble_episode(d: Path, no_overlays=False, no_captions=False, keep_clip_audio=False, music=None,
                     align: bool | None = None, burn_text_full: bool = False) -> dict:
    ep = load_episode(d)
    v = ep["video"]
    scenes = v["scenes"]
    runtime = float(v["runtime_s"])
    build = d / "build"
    build.mkdir(exist_ok=True)
    clips, imgs, aud = d / "clips", d / "images", d / "audio"
    warnings: list[str] = []

    vo_full = find_file(aud, "vo", AUDIO_EXT)
    scene_audio = [find_file(aud, f"scene_{i:02d}", AUDIO_EXT) for i in range(1, len(scenes) + 1)]
    has_vo = bool(vo_full) or any(scene_audio)
    if not has_vo:  # normal Higgsfield path: voice + music are inside the clips
        keep_clip_audio = True
    if align is None:
        align = not has_vo

    # 1) one normalized segment per scene (or a single full-length render)
    full = find_file(clips, "full", VIDEO_EXT)
    seg_list = build / "segments.txt"
    if full:
        # one-go Higgsfield render: its real length wins (whole seconds, never cutting the ending)
        fd = probe_duration(full)
        runtime = float(max(1, math.ceil(fd - 0.05)))
        if runtime != v["runtime_s"]:
            warnings.append(f"full render is {fd:.2f}s (requested {v['runtime_s']}s) - exported as {runtime:.0f}s")
        if not burn_text_full:  # the preset already burns its captions/labels - don't duplicate them
            no_captions = no_overlays = True
            align = True  # still transcribe for the speech check
        seg = build / "seg_full.mp4"
        normalize_segment(full, None, runtime, seg, keep_clip_audio)
        seg_list.write_text(f"file '{seg.name}'\n", encoding="utf-8")
    else:
        lines = []
        for i, s in enumerate(scenes, 1):
            dur = float(s["end_s"] - s["start_s"])
            parts = scene_parts(clips, i)
            clip = join_parts(parts, build / f"joined_{i:02d}.mp4") if parts else None
            still = find_file(imgs, f"scene_{i:02d}", IMAGE_EXT)
            if not clip and not still:
                raise FileNotFoundError(f"scene {i}: need clips/scene_{i:02d}.mp4 or images/scene_{i:02d}.png")
            if clip:
                cd = probe_duration(clip)
                if cd + 0.05 < dur:
                    warnings.append(f"scene {i}: clip {cd:.1f}s < {dur:.0f}s, last frame held {dur - cd:.1f}s")
                elif cd > dur + 0.3 and keep_clip_audio:
                    warnings.append(f"scene {i}: clip {cd:.1f}s > scene {dur:.0f}s - its audio is cut; "
                                    f"run `bix.py retime` first")
            else:
                warnings.append(f"scene {i}: no clip, using still keyframe with push-in")
            seg = build / f"seg_{i:02d}.mp4"
            normalize_segment(clip, still, dur, seg, keep_clip_audio)
            lines.append(f"file '{seg.name}'")
        seg_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", seg_list.name, "-c", "copy",
         "video_concat.mp4"], cwd=build)

    # 2) voiceover track + caption spans
    spans = []
    if vo_full:
        vo_dur = probe_duration(vo_full)
        if vo_dur > runtime + 0.3:
            warnings.append(f"voiceover {vo_dur:.1f}s longer than runtime {runtime}s - it will be cut; re-time the scenes")
        scale = min(1.0, vo_dur / runtime) if vo_dur else 1.0
        for s in scenes:
            spans.append((s["start_s"] * scale + 0.1, max(s["start_s"] * scale + 0.5, s["end_s"] * scale - 0.15)))
        run(["ffmpeg", "-v", "error", "-y", "-i", str(vo_full), "-af", f"aresample=48000,apad,atrim=0:{runtime}",
             "-ac", "2", "vo_track.wav"], cwd=build)
    elif any(scene_audio):
        inputs, labels, filt = [], [], []
        for i, (s, a) in enumerate(zip(scenes, scene_audio)):
            dur = s["end_s"] - s["start_s"]
            if a is None:
                warnings.append(f"scene {i + 1}: no voiceover audio")
                spans.append((s["start_s"] + 0.1, s["end_s"] - 0.2))
                continue
            ad = probe_duration(a)
            if ad > dur + 0.1:
                warnings.append(f"scene {i + 1}: voiceover {ad:.1f}s > scene {dur}s - overlaps next scene; re-time")
            spans.append((s["start_s"] + 0.05, s["start_s"] + min(ad, dur) - 0.05))
            k = len(inputs) // 2  # ffmpeg input index (each input adds 2 argv items)
            inputs += ["-i", str(a)]
            ms = int(s["start_s"] * 1000)
            filt.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms}[a{k}]")
            labels.append(f"[a{k}]")
        filt.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:dropout_transition=0,"
                    f"apad,atrim=0:{runtime}[out]")
        run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(filt), "-map", "[out]",
             "vo_track.wav"], cwd=build)
    else:
        spans = [(s["start_s"] + 0.1, s["end_s"] - 0.2) for s in scenes]

    # 2b) native audio: time captions to the real speech + check the clip said the scripted line
    speech_check = None
    if align:
        segs = transcribe(build / "video_concat.mp4", build)
        if segs and full:
            # one-go render: scene timings are Higgsfield's, so compare the whole narration at once
            import difflib
            script = " ".join(s["voiceover"] for s in scenes)
            heard = " ".join(g[2] for g in segs)
            sim = difflib.SequenceMatcher(None, _norm_words(script), _norm_words(heard)).ratio()
            speech_check = [{"scene": "all", "beat": "full", "similarity": round(sim, 2), "ok": sim >= 0.45,
                             "heard": heard}]
            (build / "heard.txt").write_text(heard, encoding="utf-8")
            if sim < 0.45:
                warnings.append(f"narration differs a lot from the script (similarity {sim:.2f}) - "
                                f"read build/heard.txt; fine if Higgsfield rewrote the script, check the answer is right")
        elif segs:
            spans, speech_check = align_spans(scenes, segs)
            for c in speech_check:
                if not c["ok"]:
                    warnings.append(f"scene {c['scene']} ({c['beat']}): narration differs from script "
                                    f"(similarity {c['similarity']}) - heard: {c['heard'][:90]!r}")
        else:
            warnings.append("speech alignment skipped (no whisper model or no speech found)")

    # 3) optional inserts (e.g. real app screenshot in a phone mockup) - build/inserts.json
    #    [{"scene": 6, "image": "assets/app/app_screenshot_01.jpg", "mode": "phone"}]  (y/width/start/end optional)
    inserts, label_y = [], {}
    ins_path = build / "inserts.json"
    if ins_path.exists():
        for n, ins in enumerate(json.loads(ins_path.read_text(encoding="utf-8"))):
            sc = scenes[ins["scene"] - 1]
            img = (ROOT / ins["image"]) if not Path(ins["image"]).is_absolute() else Path(ins["image"])
            iw, ih = Image.open(img).size
            n_labels = 0 if no_overlays else len(sc.get("overlay_text", []))
            ly, py, pw = insert_layout(v["preset_key"], n_labels, iw, ih)
            label_y[ins["scene"]] = ly
            if ins.get("mode", "phone") == "phone":
                png = phone_mockup(img, build / f"insert_{n}.png", ins.get("width", pw))
            else:
                png = img
            inserts.append((png, ins.get("start", sc["start_s"]), ins.get("end", sc["end_s"]), ins.get("y", py)))

    # 4) captions + overlay labels
    (build / "captions.ass").write_text(build_ass(ep, spans, not no_captions, not no_overlays, label_y),
                                        encoding="utf-8")

    # 5) final render
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", "video_concat.mp4"]
    n_in = 1
    vo_idx = music_idx = None
    if (build / "vo_track.wav").exists():
        cmd += ["-i", "vo_track.wav"]
        vo_idx = n_in
        n_in += 1
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(Path(music).resolve())]
        music_idx = n_in
        n_in += 1
    ins_idx = []
    for png, *_ in inserts:
        cmd += ["-i", str(png.resolve())]
        ins_idx.append(n_in)
        n_in += 1
    fc, vlabel = [], "[0:v]"
    for k, ((png, a, b, y), idx) in enumerate(zip(inserts, ins_idx)):
        fc.append(f"{vlabel}[{idx}:v]overlay=x=(W-w)/2:y={y}:enable='between(t,{a},{b})'[vi{k}]")
        vlabel = f"[vi{k}]"
    fc.append(f"{vlabel}ass=captions.ass:fontsdir=fonts[vout]")
    amix = []
    if vo_idx is not None:
        amix.append(f"[{vo_idx}:a]volume=1.0[vo]")
    if keep_clip_audio or vo_idx is None:
        amix.append(f"[0:a]volume={0.35 if vo_idx is not None else 1.0}[ca]")
    if music_idx is not None:
        amix.append(f"[{music_idx}:a]volume=0.10,atrim=0:{runtime}[mu]")
    names = "".join(f"[{x.split('[')[-1]}" for x in amix)
    fc += amix
    fc.append(f"{names}amix=inputs={len(amix)}:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11,"
              f"aresample=48000[aout]")
    # libass needs a font folder it can read; copy the two caption fonts locally (avoids drive-letter escaping)
    fonts = build / "fonts"
    fonts.mkdir(exist_ok=True)
    for f in ("seguibl.ttf", "ariblk.ttf", "segoeuib.ttf", "arialbd.ttf"):
        src = Path(CFG["fonts_dir"]) / f
        if src.exists() and not (fonts / f).exists():
            (fonts / f).write_bytes(src.read_bytes())
    final = d / f"{ep['episode_id']}.mp4"
    cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]", "-t", str(runtime),
            "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(final.resolve())]
    run(cmd, cwd=build)

    dur = probe_duration(final)
    lo, hi = CFG["runtime_min_s"], CFG["runtime_max_s"]
    ok = lo <= round(dur) <= hi and abs(dur - runtime) < 0.6
    if not ok:
        warnings.append(f"final duration {dur:.2f}s outside {lo}-{hi}s or != runtime {runtime}s")
    return {"final_video": str(final), "duration_s": round(dur, 2), "duration_ok": ok, "warnings": warnings,
            "speech_check": speech_check}


# ----------------------------------------------------------------------------- local TTS fallback
def local_tts(d: Path, voice: str | None = None, rate: int = 0) -> dict:
    """Placeholder voiceover with Windows SAPI - use only when Higgsfield has no speech model."""
    ep = load_episode(d)
    aud = d / "audio"
    aud.mkdir(exist_ok=True)
    jobs = [{"text": s["voiceover"], "out": str((aud / f"scene_{i:02d}.wav").resolve())}
            for i, s in enumerate(ep["video"]["scenes"], 1)]
    with tempfile.TemporaryDirectory() as td:
        jf = Path(td) / "jobs.json"
        jf.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
        ps = Path(td) / "tts.ps1"
        ps.write_text(
            "Add-Type -AssemblyName System.Speech\n"
            f"$jobs = Get-Content -Raw -Encoding UTF8 '{jf}' | ConvertFrom-Json\n"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
            + (f"$s.SelectVoice('{voice}')\n" if voice else "")
            + f"$s.Rate = {int(rate)}\n"
            "foreach ($j in $jobs) { $s.SetOutputToWaveFile($j.out); $s.Speak($j.text) }\n"
            "$s.Dispose()\n", encoding="utf-8-sig")
        run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps)])
    res = []
    for i, (j, s) in enumerate(zip(jobs, ep["video"]["scenes"]), 1):
        ad = probe_duration(Path(j["out"]))
        res.append({"scene": i, "audio_s": round(ad, 2), "scene_s": s["end_s"] - s["start_s"],
                    "fits": ad <= s["end_s"] - s["start_s"]})
    return {"note": "PLACEHOLDER robotic voice (Windows SAPI). Replace with a Higgsfield/real voice before publishing.",
            "scenes": res}


# ----------------------------------------------------------------------------- thumbnail
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _split_headline(text: str, font_path: str, max_w: int, max_lines=3) -> tuple[list[str], int]:
    words = text.upper().split()
    m = re.search(r"\s(OR|VS\.?|=)\s", text.upper())
    best = None
    for size in range(200, 70, -6):
        f = _font(font_path, size)
        for n in range(1, max_lines + 1):
            if m and n == 3:
                pre, post = text.upper()[:m.start()].strip(), text.upper()[m.end():].strip()
                cand = [pre, m.group(1), post]
            else:
                cand = _balanced(words, n)
            if all(f.getlength(l) <= max_w for l in cand):
                best = (cand, size)
                break
        if best:
            break
    return best or (_balanced(words, max_lines), 70)


def _balanced(words: list[str], n: int) -> list[str]:
    if n <= 1 or len(words) <= 1:
        return [" ".join(words)]
    n = min(n, len(words))
    total = sum(len(w) for w in words) + len(words) - 1
    target = total / n
    lines, cur = [], []
    for w in words:
        if cur and len(" ".join(cur + [w])) > target * 1.15 and len(lines) < n - 1:
            lines.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    lines.append(" ".join(cur))
    return lines


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    s = max(w / img.width, h / img.height)
    img = img.resize((math.ceil(img.width * s), math.ceil(img.height * s)), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def _outlined(draw, xy, text, font, fill, stroke, sw, anchor="mt"):
    draw.text(xy, text, font=font, fill=fill, stroke_width=sw, stroke_fill=stroke, anchor=anchor)


def _pill(base: Image.Image, cx: int, cy: int, text: str, font, fill, text_fill, outline, pad=(34, 16), angle=0):
    tw = font.getlength(text)
    bbox = font.getbbox(text)
    th = bbox[3] - bbox[1]
    pw, ph = int(tw + pad[0] * 2), int(th + pad[1] * 2)
    layer = Image.new("RGBA", (pw + 40, ph + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle((20, 26, 20 + pw, 26 + ph), ph // 2, fill=(0, 0, 0, 110))
    d.rounded_rectangle((20, 20, 20 + pw, 20 + ph), ph // 2, fill=fill, outline=outline, width=5)
    d.text((20 + pw / 2, 20 + ph / 2), text, font=font, fill=text_fill, anchor="mm")
    if angle:
        layer = layer.rotate(angle, resample=Image.BICUBIC, expand=True)
    base.alpha_composite(layer, (int(cx - layer.width / 2), int(cy - layer.height / 2)))
    return cy + ph / 2


def compose_thumbnail(ep: dict, art: Path, dest: Path, raw: bool = False) -> str:
    t = ep["thumbnail"]
    tw, th = 1080, 1920
    img = _cover(Image.open(art).convert("RGB"), tw, th).convert("RGBA")
    if raw:
        img.convert("RGB").save(dest)
        return str(dest)
    fonts = CFG["thumbnail_fonts"]
    # navy gradient at the top so the headline always reads
    grad = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(0, 760):
        a = int(215 * (1 - y / 760) ** 1.4)
        gd.line([(0, y), (tw, y)], fill=(*NAVY, a))
    img.alpha_composite(grad)
    d = ImageDraw.Draw(img)
    # kicker
    _outlined(d, (tw // 2, 54), "BIX LEARN", _font(fonts["kicker"], 62), (255, 244, 220), NAVY, 8)
    # headline
    lines, size = _split_headline(t["headline"], fonts["headline"], 960)
    f = _font(fonts["headline"], size)
    y = 150
    colors = [(255, 200, 61), (255, 244, 220)]
    for i, line in enumerate(lines):
        small = line in ("OR", "VS", "VS.", "=")
        ff = _font(fonts["headline"], int(size * 0.55)) if small else f
        # drop shadow then outlined text
        _outlined(d, (tw // 2 + 6, y + 10), line, ff, (0, 0, 0, 140), (0, 0, 0, 140), 14)
        _outlined(d, (tw // 2, y), line, ff, colors[i % 2], NAVY, 14)
        bb = ff.getbbox(line)
        y += (bb[3] - bb[1]) + 34
    if t.get("subline"):
        y = _pill(img, tw // 2, y + 40, t["subline"].upper(), _font(fonts["pill"], 54), (255, 244, 220, 255), NAVY,
                  (230, 170, 40, 255)) + 20
    sticker = t.get("sticker", "GUESS IT!")
    if sticker:
        _pill(img, tw // 2, th - 170, sticker.upper(), _font(fonts["headline"], 78), (255, 200, 61, 255), NAVY,
              NAVY, pad=(48, 22), angle=-4)
    img.convert("RGB").save(dest, quality=95)
    return str(dest)
