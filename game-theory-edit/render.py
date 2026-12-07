"""Game Theory term project: slides synced to the voice recordings.

Recordings are placed back-to-back exactly as recorded (no trims, no silence
removal). Each slide switches at the start of its line, per cues.json.
Any slide image not yet in slides/ gets a plain placeholder card so the
timing can still be reviewed; drop the real image in and re-run.

    python3 render.py               -> out/game_theory_cod_refusal.mp4
    python3 render.py --target 180  -> out/game_theory_cod_refusal_3m00s.mp4
                                       (whole edit sped up evenly, pitch kept, to land on 180 s)
"""
import argparse
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SLIDES = HERE / "slides"
RECS = HERE / "recordings"
OUT = HERE / "out"
BUILD = HERE / "build"
W, H = 1920, 1080
SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"


def probe_duration(path):
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def placeholder(name):
    img = Image.new("RGB", (1376, 768), (236, 232, 223))
    d = ImageDraw.Draw(img)
    num, _, label = name.partition("_")
    big = ImageFont.truetype(SERIF, 120)
    mid = ImageFont.truetype(SERIF, 56)
    small = ImageFont.truetype(MONO, 28)
    d.text((688, 300), f"SLIDE {num}", font=big, fill=(20, 20, 20), anchor="mm")
    d.text((688, 420), label.replace("_", " ").upper(), font=mid, fill=(200, 40, 40), anchor="mm")
    d.text((688, 520), "placeholder: slide image not received yet", font=small,
           fill=(90, 90, 90), anchor="mm")
    d.line((388, 470, 988, 470), fill=(20, 20, 20), width=5)
    return img


def frame_for(name):
    """Return a 1920x1080 PNG path for this slide (real image or placeholder)."""
    BUILD.mkdir(exist_ok=True)
    src = next((p for p in SLIDES.glob(f"{name}.*") if p.suffix.lower() in (".jpg", ".jpeg", ".png")), None)
    img = Image.open(src).convert("RGB") if src else placeholder(name)
    # scale to fill 1920x1080, centre crop (slides are 1376x768, so only ~7px per side is trimmed)
    s = max(W / img.width, H / img.height)
    img = img.resize((round(img.width * s), round(img.height * s)), Image.LANCZOS)
    x, y = (img.width - W) // 2, (img.height - H) // 2
    img = img.crop((x, y, x + W, y + H))
    out = BUILD / f"{name}.png"
    img.save(out)
    return out, src is not None


def main(target=None):
    cfg = json.loads((HERE / "cues.json").read_text())
    fps = cfg["fps"]
    recs = [RECS / r for r in cfg["recordings"]]
    durs = [probe_duration(r) for r in recs]
    offsets = [sum(durs[:i]) for i in range(len(durs))]
    total_audio = sum(durs)

    ty = cfg["thank_you_ends"]
    end = max(total_audio, offsets[ty["rec"] - 1] + ty["t"] + cfg["hold_after_thank_you"])

    # optional even speed-up so the whole edit lands on `target` seconds
    speed = end / target if target else 1.0
    end_orig, end = end, end / speed
    cues = [(c["slide"], (offsets[c["rec"] - 1] + c["t"]) / speed) for c in cfg["cues"]]
    frames = [round(t * fps) for _, t in cues] + [round(end * fps)]

    BUILD.mkdir(exist_ok=True)
    lines, missing, sheet = [], [], []
    for i, (name, t) in enumerate(cues):
        png, real = frame_for(name)
        if not real:
            missing.append(name)
        dur = (frames[i + 1] - frames[i]) / fps
        lines += [f"file '{png}'", f"duration {dur:.6f}"]
        mm, ss = divmod(frames[i] / fps, 60)
        sheet.append(f"{int(mm):02d}:{ss:05.2f}  {name}{'' if real else '   (placeholder)'}")
    lines.append(f"file '{frame_for(cues[-1][0])[0]}'")  # concat demuxer needs the last file repeated
    (BUILD / "slides.txt").write_text("\n".join(lines) + "\n")

    OUT.mkdir(exist_ok=True)
    tag = f"_{int(target // 60)}m{int(round(target % 60)):02d}s" if target else ""
    out = OUT / f"game_theory_cod_refusal{tag}.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "concat", "-safe", "0", "-i", str(BUILD / "slides.txt")]
    for r in recs:
        cmd += ["-i", str(r)]
    n = len(recs)
    afilter = "".join(f"[{i + 1}:a]" for i in range(n)) + f"concat=n={n}:v=0:a=1"
    # pad with silence only if the 2 s hold after "Thank you" runs past the audio
    afilter += f"[a0];[a0]apad=whole_dur={end_orig:.3f}[a1]" if end_orig > total_audio else "[a1]"
    # atempo speeds speech up without changing pitch
    afilter += f";[a1]atempo={speed:.6f}[a]"
    cmd += ["-filter_complex", afilter, "-map", "0:v", "-map", "[a]",
            # fps + tpad: hold the last slide to the very end (concat demuxer alone drops the tail)
            "-vf", f"fps={fps},tpad=stop_mode=clone:stop_duration=10",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-tune", "stillimage", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-t", f"{end:.3f}", "-movflags", "+faststart", str(out)]
    subprocess.run(cmd, check=True)

    (OUT / f"cue_sheet{tag}.txt").write_text(
        "Slide changes (mm:ss from start of video)\n" + "\n".join(sheet) +
        f"\n\nTotal length: {int(end // 60)}:{end % 60:05.2f}\n")
    print("\n".join(sheet))
    print(f"speed {speed:.4f}x  total {end:.2f}s  ->  {out}")
    if missing:
        print("placeholders used for:", ", ".join(missing))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=float, help="final length in seconds (speeds the edit up evenly)")
    main(ap.parse_args().target)
