"""Render the README banner GIF (pure Pillow). Run: python make_banner.py"""
import math
from PIL import Image, ImageDraw, ImageFont

W, H, S = 960, 320, 2            # output size, supersample factor
FRAMES, MS = 36, 70
SKY_TOP, SKY_BOT = (98, 180, 244), (227, 244, 252)
INK, ORANGE = (23, 48, 58), (247, 148, 29)
BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
REG = "/System/Library/Fonts/Helvetica.ttc"


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def hill(d, base, amp, freq, phase, color):
    pts = [(x * S, (base + amp * math.sin(x / freq + phase)) * S) for x in range(0, W + 8, 8)]
    d.polygon(pts + [(W * S, H * S), (0, H * S)], fill=color)


def cloud(d, cx, cy, s=1.0):
    for dx, dy, rx, ry in ((-22, 6, 26, 12), (0, -4, 24, 15), (24, 6, 22, 11)):
        d.ellipse([(cx + (dx - rx) * s) * S, (cy + (dy - ry) * s) * S, (cx + (dx + rx) * s) * S, (cy + (dy + ry) * s) * S], fill=(255, 255, 255))


def frame(t):
    img = Image.new("RGB", (W * S, H * S))
    d = ImageDraw.Draw(img)
    for y in range(H * S):
        d.line([(0, y), (W * S, y)], fill=lerp(SKY_TOP, SKY_BOT, y / (H * S * 0.85) if y < H * S * 0.85 else 1))
    a = 2 * math.pi * t
    # sun with turning rays
    sx, sy = 850, 70
    d.ellipse([(sx - 40) * S, (sy - 40) * S, (sx + 40) * S, (sy + 40) * S], fill=(255, 236, 170))
    for k in range(8):
        ang = math.radians(k * 45 + 45 * t)
        d.line([(sx + 36 * math.cos(ang)) * S, (sy + 36 * math.sin(ang)) * S, (sx + 50 * math.cos(ang)) * S, (sy + 50 * math.sin(ang)) * S], fill=(255, 194, 71), width=5 * S)
    d.ellipse([(sx - 26) * S, (sy - 26) * S, (sx + 26) * S, (sy + 26) * S], fill=(255, 194, 71))
    # clouds drift back and forth (seamless sine loop)
    cloud(d, 470 + 26 * math.sin(a), 70, 1.1)
    cloud(d, 700 - 20 * math.sin(a + 1), 120, 0.9)
    cloud(d, 330 + 18 * math.sin(a + 2), 40, 0.8)
    hill(d, 232, 16, 90, 0.6, (151, 209, 127))
    hill(d, 262, 12, 70, 2.0, (94, 180, 108))
    # barn
    bx, by = 560, 226
    d.rectangle([bx * S, (by - 56) * S, (bx + 92) * S, by * S], fill=(217, 83, 79))
    d.polygon([((bx - 8) * S, (by - 54) * S), ((bx + 46) * S, (by - 98) * S), ((bx + 100) * S, (by - 54) * S)], fill=(155, 47, 51))
    d.rectangle([(bx + 30) * S, (by - 34) * S, (bx + 62) * S, by * S], fill=(255, 247, 234))
    d.line([(bx + 30) * S, (by - 34) * S, (bx + 62) * S, by * S], fill=(217, 83, 79), width=3 * S)
    d.line([(bx + 62) * S, (by - 34) * S, (bx + 30) * S, by * S], fill=(217, 83, 79), width=3 * S)
    # windmill (3 blades, loops every 120 degrees)
    wx, wy = 720, 150
    d.polygon([((wx - 6) * S, 246 * S), (wx * S, wy * S), ((wx + 6) * S, 246 * S)], fill=(245, 248, 244))
    for k in range(3):
        ang = math.radians(90 + k * 120 + 120 * t)
        tip = (wx + 46 * math.cos(ang), wy - 46 * math.sin(ang))
        d.line([wx * S, wy * S, tip[0] * S, tip[1] * S], fill=(255, 255, 255), width=7 * S)
    d.ellipse([(wx - 6) * S, (wy - 6) * S, (wx + 6) * S, (wy + 6) * S], fill=ORANGE)
    hill(d, 276, 8, 60, 4.0, (62, 154, 90))
    # crop rows
    for r in range(3):
        y = (282 + r * 14) * S
        for x in range(0, W, 14):
            d.ellipse([(x + r * 5) * S, y, (x + r * 5 + 7) * S, y + 6 * S], fill=(110, 200, 125) if r % 2 else (88, 184, 108))
    # drone hovering
    dx, dy = 640, 118 - 8 * math.sin(a)
    d.ellipse([(dx - 14) * S, (dy - 8) * S, (dx + 14) * S, (dy + 8) * S], fill=(242, 139, 60))
    d.line([(dx - 12) * S, (dy - 4) * S, (dx - 34) * S, (dy - 14) * S], fill=INK, width=3 * S)
    d.line([(dx + 12) * S, (dy - 4) * S, (dx + 34) * S, (dy - 14) * S], fill=INK, width=3 * S)
    flick = 1 if int(t * FRAMES) % 2 else 0.6
    for sgn in (-1, 1):
        ex = dx + sgn * 34
        d.ellipse([(ex - 13 * flick) * S, (dy - 18) * S, (ex + 13 * flick) * S, (dy - 13) * S], fill=INK)
    # farmer
    fx = 880
    d.polygon([((fx - 22) * S, H * S), ((fx - 14) * S, 248 * S), ((fx + 14) * S, 248 * S), ((fx + 24) * S, H * S)], fill=(233, 107, 75))
    d.ellipse([(fx - 11) * S, 226 * S, (fx + 11) * S, 248 * S], fill=(58, 42, 37))
    d.polygon([((fx - 30) * S, 232 * S), (fx * S, 200 * S), ((fx + 30) * S, 232 * S)], fill=(242, 196, 107))
    img = img.resize((W, H), Image.LANCZOS)
    d = ImageDraw.Draw(img)
    d.text((48, 86), "FieldShift BD", font=ImageFont.truetype(BOLD, 60), fill=INK)
    d.text((50, 160), "NASA farm data, in a farmer's own language.", font=ImageFont.truetype(REG, 22), fill=(40, 70, 80))
    d.rounded_rectangle([50, 204, 262, 242], radius=19, fill=ORANGE)
    d.text((72, 211), "AI Farmer Assistant", font=ImageFont.truetype(BOLD, 18), fill=(255, 255, 255))
    return img


if __name__ == "__main__":
    frames = [frame(i / FRAMES).quantize(colors=128, dither=Image.Dither.NONE) for i in range(FRAMES)]
    frames[0].save("fieldshift-banner.gif", save_all=True, append_images=frames[1:], duration=MS, loop=0, optimize=True)
    print("wrote fieldshift-banner.gif")
