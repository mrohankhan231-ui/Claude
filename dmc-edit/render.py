"""DMC Dragon / Dellson 9550 reel compositor.

Reads the tone-mapped 1080x1920 segments, applies the reference-style edit
(push-ins, flash cut, zoom-blur, title, captions, brand bug, end card) and
writes the final mp4 with the reference music.

usage: python3 render.py SEG_DIR FONT_DIR LOGO MUSIC OUT [--preview FRAMES]
"""
import subprocess, sys, math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageChops

SEG, FONTS, LOGO, MUSIC, OUT = sys.argv[1:6]
PREVIEW = [int(x) for x in sys.argv[7].split(",")] if "--preview" in sys.argv else None
W, H, FPS = 1080, 1920, 30
TOTAL = 500                       # music goes silent ~16s
RED = (228, 30, 36)

ANTON = f"{FONTS}/fontsource-anton-5.3.0/files/anton-latin-400-normal.woff"
OSW5 = f"{FONTS}/fontsource-oswald-5.3.0/files/oswald-latin-500-normal.woff"
OSW4 = f"{FONTS}/fontsource-oswald-5.3.0/files/oswald-latin-400-normal.woff"
font = lambda p, s: ImageFont.truetype(p, s)

# ---------- timeline: (segment, first output frame, frames, push-in end scale)
SEGS = [("s01", 0, 54, 1.10), ("s02", 54, 18, 1.03), ("s03", 72, 18, 1.03),
        ("s04", 90, 18, 1.03), ("s05", 108, 18, 1.03), ("s07", 126, 72, 1.05),
        ("s08", 198, 72, 1.05), ("s09", 270, 36, 1.04), ("s10", 306, 34, 1.04),
        ("s11", 340, 56, 1.08)]
CAPTIONS = [  # (start, end, text, subline)
    (56, 125, "PLUG & PLAY · NO WIRE CUTTING", None),
    (130, 197, "2.5D IPS TOUCHSCREEN", None),
    (202, 269, "32-BAND EQ + BASS BOOST", None),
    (272, 305, "REVERSE CAMERA SUPPORT", None),
    (308, 339, "APPLE CARPLAY & ANDROID AUTO", None),
    (343, 395, "FITS IN ALL CARS · 2GB + 32GB", "Rs 20,500  |  4% OFF ON DIRECT BANK PAYMENT"),
]

def ease_out(t): t = min(max(t, 0), 1); return 1 - (1 - t) ** 3
def pop(t):  # 0..1 -> scale with overshoot
    t = min(max(t, 0), 1); return 0.6 + 0.4 * (1 + 2.2 * (t - 1) ** 3 + 1.2 * (t - 1) ** 2) if t < 1 else 1.0

# ---------- graphics builders
def shear(img, k=0.2):
    w, h = img.size; extra = int(k * h) + 2
    return img.transform((w + extra, h), Image.AFFINE, (1, k, -k * h, 0, 1, 0), Image.BICUBIC)

def text_img(txt, fnt, fill=(255, 255, 255), italic=0.0, spacing=0):
    bb = fnt.getbbox(txt); w = bb[2] - bb[0] + spacing * len(txt) + 8; h = bb[3] - bb[1] + 8
    im = Image.new("RGBA", (w, h)); d = ImageDraw.Draw(im)
    if spacing:
        x = 4 - bb[0]
        for ch in txt:
            d.text((x, 4 - bb[1]), ch, font=fnt, fill=fill); x += fnt.getlength(ch) + spacing
    else:
        d.text((4 - bb[0], 4 - bb[1]), txt, font=fnt, fill=fill)
    return shear(im, italic) if italic else im

def with_shadow(im, blur=7, off=(4, 6), op=150):
    pad = blur * 3; out = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0)); sh.putalpha(im.getchannel("A").point(lambda a: a * op // 255))
    out.alpha_composite(sh, (pad + off[0], pad + off[1])); out = out.filter(ImageFilter.GaussianBlur(blur))
    out.alpha_composite(im, (pad, pad)); return out

def key_logo(path):
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.float32)
    alpha = np.clip((a.max(axis=2) - 18) / (200 - 18), 0, 1)
    rgb = np.clip(a / np.maximum(alpha[..., None], 1e-3), 0, 255)
    im = Image.fromarray(np.dstack([rgb, alpha * 255]).astype(np.uint8), "RGBA")
    return im.crop(im.getbbox())

def build_title():
    f = font(ANTON, 86)
    l1 = text_img("DELLSON 9550", f, italic=0.2); l2 = text_img("QLED ANDROID PANEL", f, italic=0.2)
    w = max(l1.width, l2.width); im = Image.new("RGBA", (w, l1.height + l2.height - 6))
    im.alpha_composite(l1, ((w - l1.width) // 2, 0)); im.alpha_composite(l2, ((w - l2.width) // 2, l1.height - 6))
    return with_shadow(im)

def build_caption(txt, sub):
    t = text_img(txt, font(ANTON, 62), italic=0.2)
    pw, ph = t.width + 70, t.height + 30; k = 0.2
    box = Image.new("RGBA", (pw + int(k * ph), ph)); d = ImageDraw.Draw(box)
    d.polygon([(k * ph, 0), (pw + k * ph, 0), (pw, ph), (0, ph)], fill=RED + (240,))
    box.alpha_composite(t, ((box.width - t.width) // 2, (ph - t.height) // 2))
    sub_im = with_shadow(text_img(sub, font(OSW5, 40))) if sub else None
    return with_shadow(box), sub_im

def gradient():
    g = np.zeros((H, W, 4), np.uint8); y = np.arange(H)
    bot = np.clip((y - (H - 640)) / 640, 0, 1) ** 1.3 * 190
    top = np.clip(1 - y / 380, 0, 1) ** 1.5 * 90
    g[..., 3] = np.maximum(bot, top)[:, None].astype(np.uint8)
    return Image.fromarray(g, "RGBA")

LOGO_IM = key_logo(LOGO)
BUG = LOGO_IM.resize((300, int(300 * LOGO_IM.height / LOGO_IM.width)), Image.LANCZOS)
TITLE = build_title(); GRAD = gradient()
CAPS = [(s, e, *build_caption(t, sub)) for s, e, t, sub in CAPTIONS]

def place(canvas, im, cx, cy, scale=1.0, alpha=1.0, blur=0):
    if alpha <= 0.01: return
    if scale != 1.0:
        im = im.resize((max(1, int(im.width * scale)), max(1, int(im.height * scale))), Image.BICUBIC)
    if blur > 0.5: im = im.filter(ImageFilter.GaussianBlur(blur))
    if alpha < 1: im = im.copy(); im.putalpha(im.getchannel("A").point(lambda a: int(a * alpha)))
    canvas.alpha_composite(im, (int(cx - im.width / 2), int(cy - im.height / 2)))

# ---------- footage reading
def read_frames(name, n):
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", f"{SEG}/{name}.mp4", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         stdout=subprocess.PIPE)
    for _ in range(n):
        yield np.frombuffer(p.stdout.read(W * H * 3), np.uint8).reshape(H, W, 3)
    p.stdout.close(); p.wait()

def zoom(img, s):
    if s <= 1.0005: return img
    cw, ch = W / s, H / s
    return img.resize((W, H), Image.BICUBIC, box=((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2))

def zoom_blur(img, strength):
    acc = np.zeros((H, W, 3), np.float32); n = 8
    for i in range(n):
        acc += np.asarray(zoom(img, 1 + 0.06 * strength + 0.22 * strength * i / (n - 1)), np.float32)
    return Image.fromarray((acc / n).astype(np.uint8))

ZB = {195: 0.15, 196: 0.35, 197: 0.7, 198: 0.7, 199: 0.35, 200: 0.15}

def footage():
    for name, start, n, endscale in SEGS:
        for i, fr in enumerate(read_frames(name, n)):
            f = start + i; img = Image.fromarray(fr)
            img = zoom(img, 1 + (endscale - 1) * ease_out(i / max(n - 1, 1)))
            if f in ZB: img = zoom_blur(img, ZB[f])
            if f == 125:  # flash frame: overexposed outgoing shot
                img = Image.blend(img, Image.new("RGB", (W, H), "white"), 0.82)
            elif f in (126, 127):
                img = Image.blend(img, Image.new("RGB", (W, H), "white"), 0.35 if f == 126 else 0.12)
            yield f, img

# ---------- end card
def end_card(f):
    c = Image.new("RGBA", (W, H), (0, 0, 0, 255)); t0 = 396
    glow = Image.new("RGBA", (W, H)); ImageDraw.Draw(glow).ellipse((140, 420, 940, 1100), fill=RED + (70,))
    place(c, glow.filter(ImageFilter.GaussianBlur(120)), W / 2, H / 2, alpha=ease_out((f - t0) / 12))
    lw = 760; logo = LOGO_IM.resize((lw, int(lw * LOGO_IM.height / LOGO_IM.width)), Image.LANCZOS)
    t = (f - t0) / 14; sc = 1.15 - 0.15 * ease_out(t)
    if f - t0 < 8:  # glitch: rgb split + flicker
        rng = np.random.default_rng(f); a = np.asarray(logo).copy(); off = int(26 * (1 - (f - t0) / 8))
        a[..., 0] = np.roll(a[..., 0], rng.integers(-off - 1, off + 2), axis=1)
        a[..., 2] = np.roll(a[..., 2], rng.integers(-off - 1, off + 2), axis=1)
        logo = Image.fromarray(a, "RGBA"); al = 0.35 + 0.65 * rng.random()
    else:
        al = 1.0
    if 404 <= f <= 422:  # light sweep across the logo
        p = (f - 404) / 18; sweep = Image.new("L", logo.size, 0); d = ImageDraw.Draw(sweep)
        x = -200 + p * (logo.width + 400)
        d.polygon([(x, 0), (x + 90, 0), (x - 60, logo.height), (x - 150, logo.height)], fill=210)
        sweep = ImageChops.multiply(sweep.filter(ImageFilter.GaussianBlur(18)), logo.getchannel("A"))
        logo = logo.copy(); rgb = Image.composite(Image.new("RGB", logo.size, "white"), logo.convert("RGB"), sweep)
        rgb.putalpha(logo.getchannel("A")); logo = rgb
    place(c, logo, W / 2, 760, scale=sc, alpha=al * min(1, (f - t0 + 1) / 3))
    cn = text_img("CALL NOW", font(OSW5, 46), fill=RED, spacing=10)
    place(c, cn, W / 2, 1090, alpha=ease_out((f - 418) / 6))
    ph = with_shadow(text_img("0347 755 5556", font(ANTON, 140), italic=0.12))
    s = pop((f - 420) / 7)
    if 454 <= f <= 464: s *= 1 + 0.06 * math.sin(math.pi * (f - 454) / 10)
    if f >= 420: place(c, ph, W / 2, 1215, scale=s, alpha=ease_out((f - 420) / 3))
    ad = text_img("Shop #129 Kashmir Road, Saddar, Rawalpindi", font(OSW4, 40), fill=(205, 205, 205))
    place(c, ad, W / 2, 1345, alpha=ease_out((f - 428) / 8))
    web = text_img("dmcdragon.com", font(OSW5, 42))
    place(c, web, W / 2, 1405, alpha=ease_out((f - 432) / 8))
    if f >= TOTAL - 12: c = Image.blend(c, Image.new("RGBA", (W, H), (0, 0, 0, 255)), (f - (TOTAL - 12)) / 11)
    return c.convert("RGB")

# ---------- overlay for footage frames
def overlay(f, img):
    c = img.convert("RGBA"); c.alpha_composite(GRAD)
    place(c, BUG, W / 2, 1775)
    if f >= 10:  # title: blur + fade + settle in, frames 10-17
        t = ease_out((f - 10) / 7)
        place(c, TITLE, W / 2, 225, scale=1.12 - 0.12 * t, alpha=t, blur=14 * (1 - t))
    for s, e, box, sub in CAPS:
        if s <= f <= e:
            t = (f - s) / 6; place(c, box, W / 2, 1510, scale=pop(t), alpha=ease_out((f - s) / 3))
            if sub: place(c, sub, W / 2, 1605, alpha=ease_out((f - s - 6) / 6))
    return c.convert("RGB")

def frames():
    for f, img in footage():
        yield f, overlay(f, img)
    for f in range(396, TOTAL):
        yield f, end_card(f)

if PREVIEW:
    want = set(PREVIEW)
    for f, im in frames():
        if f in want: im.save(f"{OUT}_{f:03d}.jpg", quality=88)
        if f >= max(want): break
    sys.exit()

enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                        "-r", str(FPS), "-i", "-", "-i", MUSIC, "-filter_complex",
                        f"[1:a]atrim=0:{TOTAL / FPS},afade=t=out:st={TOTAL / FPS - 0.5}:d=0.5[a]",
                        "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-preset", "slow", "-crf", "17",
                        "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", OUT], stdin=subprocess.PIPE)
for f, im in frames():
    enc.stdin.write(im.tobytes())
    if f % 50 == 0: print("frame", f, flush=True)
enc.stdin.close(); enc.wait(); print("done", OUT)
