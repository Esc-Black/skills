#!/usr/bin/env python3
# /// script
# requires-python = ">=3.9"
# dependencies = ["Pillow>=10", "imageio-ffmpeg>=0.5"]
# ///
"""Render a local JSON teaching board, narration and timed subtitles into MP4."""
import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import shutil
import subprocess
import tempfile
import wave
from array import array
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, FPS, RATE = 1600, 900, 25, 24000
INK, MUTED, PAPER, TEAL, ORANGE, LINE = "#142E3B", "#506773", "#FAF9F4", "#006B61", "#BC472C", "#D8E0DF"


@lru_cache(maxsize=96)
def font(size, bold=False):
    mac = "/System/Library/Fonts/Hiragino Sans GB.ttc"
    custom = os.getenv("LESSON_BOLD" if bold else "LESSON_FONT") or os.getenv("LESSON_FONT")
    if custom:
        return ImageFont.truetype(custom, size)
    if Path(mac).exists():
        return ImageFont.truetype(mac, size, index=2 if bold else 0)
    weight = "Bold" if bold else "Regular"
    for f in [f"/usr/share/fonts/opentype/noto/NotoSansCJK-{weight}.ttc", "C:/Windows/Fonts/msyh.ttc"]:
        if Path(f).exists():
            return ImageFont.truetype(f, size, index=2 if "Noto" in f else 0)
    raise ValueError("Set LESSON_FONT to a Chinese font file")


def frame(paper, index, total, scene, cue, progress):
    im = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(im)
    def label(x, y, text, size, width, color=INK, bold=False, align="l"):
        text = str(text)
        if not text.strip() or "\n" in text:
            raise ValueError(f"Expected one nonempty line: {text!r}")
        for n in range(size, min(size, max(23, int(size * .72))) - 1, -1):
            face = font(n, bold)
            left, top, right, bottom = d.textbbox((0, 0), text, font=face)
            if right - left <= width:
                off = {"l": 0, "m": .5, "r": 1}[align] * (right - left)
                d.text((x-off-left, y-(bottom+top)/2), text, font=face, fill=color)
                return
        raise ValueError("Shorten this label or split the scene: " + text)

    d.rectangle((0, 0, W, 9), LINE)
    d.rectangle((0, 0, int(W*progress), 9), TEAL)
    for j in range(3):
        d.rectangle((87+j*12, 49+(2-j)*7, 94+j*12, 77), ORANGE if j==2 else TEAL)
    label(144, 63, paper, 27, 720, TEAL, True)
    label(1396, 63, scene["part"], 26, 470, MUTED, True, "r")
    label(1510, 63, f"{index:02d} / {total:02d}", 23, 102, TEAL, True, "r")
    label(86, 157, scene["title"], 62, 1428, INK, True)
    label(90, 236, scene["lead"], 34, 1420, MUTED)
    d.line((90, 285, 1510, 285), LINE, 2)
    kind, hot = scene["kind"], str(cue.get("hot", ""))
    rows = scene["rows"]
    count = len(rows)
    if not 1 <= count <= 4:
        raise ValueError("Use 1–4 rows")
    valid = {"", *(str(i) for i in range(count))}
    if kind == "table":
        h = min(145, 374/count)
        for i, (name, detail) in enumerate(rows):
            y = 486 + (i-(count-1)/2)*h
            on = hot == str(i)
            if on:
                d.rounded_rectangle((83, y-h*.44, 1517, y+h*.44), 12, "#DCEFE6")
                d.rectangle((83, y-h*.35, 91, y+h*.35), TEAL)
            label(116, y, f"{i+1:02d}", 24, 58, TEAL if on else MUTED, True)
            label(196, y, name, 38, 365, TEAL if on else INK, True)
            label(595, y, detail, 37, 886, INK)
    elif kind == "bars":
        values = [float(row[1]) for row in rows]
        scale = 365 / (max(map(abs, values)) or 1)
        d.line((925, 312, 925, 657), MUTED, 2)
        for i, ((name, _), value) in enumerate(zip(rows, values)):
            y = 486+(i-(count-1)/2)*min(115, 338/count)
            c = TEAL if value >= 0 else ORANGE
            if hot and hot != str(i):
                c = "#79938B" if value >= 0 else "#AF7766"
            x = 925+value*scale
            label(110, y, name, 35, 320, INK, True)
            if value:
                d.rectangle((min(x,925),y-22,max(x,925),y+22),c)
            label(x+(21 if value>=0 else -21), y, format(value, "+g"), 37, 132,
                  c, True, "l" if value >= 0 else "r")
    elif kind == "matrix":
        cols = scene["columns"]
        valid.update(["diag", *("c"+str(c) for c in range(len(cols)))])
        if not 1 <= len(cols) <= 4:
            raise ValueError("Use 1–4 columns")
        w, h = 1060/len(cols), min(122, 292/count)
        for c, name in enumerate(cols):
            label(438+(c+.5)*w, 340, name, 32, w-10, TEAL, True, "m")
        for i, (name, *vals) in enumerate(rows):
            if len(vals) != len(cols):
                raise ValueError("Column count mismatch")
            y = 517+(i-(count-1)/2)*h
            label(122, y, name, 35, 295, INK, True)
            for c, v in enumerate(vals):
                x = 438+(c+.5)*w
                on = hot in {str(i), "c"+str(c)} or (hot=="diag" and c==i)
                d.rounded_rectangle((x-w*.485, y-h*.46, x+w*.485, y+h*.46), 10,
                                    TEAL if on else "#E5ECEA")
                label(x, y, v, min(47,int(h*.57)), w-36, "white" if on else INK, True, "m")
    else:
        raise ValueError("Unknown board kind: "+kind)
    if hot not in valid:
        raise ValueError(f"Invalid focus {hot} for {kind}")
    d.line((90, 692, 1510, 692), LINE, 2)
    label(90, 737, scene["source"], 25, 1420, MUTED)
    d.rectangle((0, 787, W, H), INK)
    label(800, 842, cue["text"], 40, 1450, "white", True, "m")
    return im


def clock(frame_number):
    sec, ms = divmod(frame_number*1000//FPS, 1000)
    minutes, sec = divmod(sec, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{sec:02d},{ms:03d}"


def get_ffmpeg():
    if shutil.which("ffmpeg"):
        return shutil.which("ffmpeg")
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def narrate(ffmpeg, cue, args, work):
    def decode(src):
        pcm = subprocess.check_output([ffmpeg, "-v", "error", "-nostdin", "-i", str(src),
                                       "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], timeout=60)
        if len(pcm) < RATE//3 or max(map(abs, array("h", pcm)), default=0) < 100:
            raise ValueError("Empty or silent audio")
        return pcm

    if cue.get("audio"):
        src = (args.story.parent / cue["audio"]).resolve()
        if not src.is_file():
            raise ValueError(f"Missing audio clip {src}")
        return decode(src)
    if not shutil.which("say"):
        raise ValueError("Supply local cue.audio or run with macOS say")
    words = cue.get("speak", cue["text"])
    cache = args.cache if args.cache else work
    cache.mkdir(parents=True, exist_ok=True)
    key = json.dumps([words, args.voice, args.rate]).encode()
    target = cache/(hashlib.sha256(key).hexdigest()+".aiff")
    if target.is_file():
        try:
            return decode(target)
        except (subprocess.SubprocessError, ValueError):
            pass
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        textfile = Path(tmp)/"text.txt"
        textfile.write_text(words,encoding="utf-8")
        for attempt in range(3):
            src = Path(tmp)/f"line-{attempt}.aiff"
            try:
                subprocess.run(["say", "-v", args.voice, "-r", str(args.rate),
                                "-o", str(src), "-f", str(textfile)],
                               stdin=subprocess.DEVNULL, check=True,
                               timeout=max(15,len(words)*.65))
                pcm = decode(src)
                shutil.copyfile(src,target)
                return pcm
            except (subprocess.SubprocessError, ValueError) as exc:
                if attempt == 2:
                    raise ValueError(f"Speech failed for {words}. Check speech permission or supply cue.audio") from exc


def render(args, work):
    doc = json.loads(args.story.read_text(encoding="utf-8"))
    scenes = doc["scenes"]
    if not scenes or not all(s["cues"] for s in scenes):
        raise ValueError("Need scenes with cues")
    total = sum(len(s["cues"]) for s in scenes)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    frames = []
    for i, s in enumerate(scenes, 1):
        for j, cue in enumerate(s["cues"]):
            k = len(frames)+1
            img = frame(doc["paper"], i, len(scenes), s, cue, k/total)
            name = f"{k:04d}.png"
            img.save(work/name)
            if args.preview:
                img.resize((800,450), Image.Resampling.LANCZOS).save(out/name)
            frames.append((name, cue, j == len(s["cues"])-1))
    if args.preview:
        return
    ffmpeg = get_ffmpeg()
    t, subs, files = 0, [], []
    samples = RATE//FPS
    with wave.open(str(work/"speech.wav"), "wb") as audio:
        audio.setparams((1,2,RATE,0,"NONE",""))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = pool.map(lambda item: narrate(ffmpeg,item[1],args,work), frames)
            for k,((name, cue, last),pcm) in enumerate(zip(frames, results), 1):
                if k % 10 == 0:
                    print(f"Audio {k}/{total}", flush=True)
                steps = math.ceil(len(pcm)/(2*samples)) + (14 if last else 6)
                audio.writeframes(pcm.ljust(steps*samples*2, b"\0"))
                subs.append(f"{k}\n{clock(t)} --> {clock(t+steps)}\n{cue['text']}\n\n")
                files.append(f"file '{name}'\nduration {steps/FPS:.3f}\n")
                t += steps
    (work/"list.txt").write_text("".join(files)+f"file '{name}'\n")
    movie = work/"lesson.mp4"
    subprocess.run([ffmpeg,"-nostdin","-v","error","-f","concat","-safe","1","-i",str(work/"list.txt"),
                    "-i",str(work/"speech.wav"),"-vf",f"fps={FPS},format=yuv420p","-c:v","libx264",
                    "-preset","veryfast","-crf","17","-tune","stillimage","-c:a","aac","-b:a","96k",
                    "-t",str(t/FPS),"-movflags","+faststart",str(movie)], check=True)
    subprocess.run([ffmpeg,"-nostdin","-xerror","-v","error","-i",str(movie),"-map","0:v:0",
                    "-map","0:a:0","-f","null","-"],check=True)
    (out/"lesson.srt").write_text("".join(subs), encoding="utf-8")
    shutil.copyfile(movie, out/"lesson.mp4")
    print(f"{len(scenes)} boards | {len(frames)} cues | {clock(t)} | {out/'lesson.mp4'}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("story", type=Path)
    p.add_argument("out", type=Path, help="dedicated output directory")
    p.add_argument("--preview", action="store_true")
    p.add_argument("--rate", type=int, default=185)
    p.add_argument("--cache", type=Path, help="optional reusable speech directory")
    p.add_argument("--voice", default="Tingting")
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        render(args, Path(tmp))
