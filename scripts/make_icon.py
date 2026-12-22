"""生成 assets/icon.ico（Windows 应用图标），与界面内品牌标识保持一致。"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "icon.ico"
S = 1024


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def make_master() -> Image.Image:
    # 渐变底
    grad = Image.new("RGB", (S, S))
    px = grad.load()
    c0, c1 = (96, 112, 255), (57, 61, 212)
    for y in range(S):
        for x in range(S):
            t = (x / S * 0.55 + y / S * 0.75)
            px[x, y] = lerp(c0, c1, min(1.0, t))
    base = grad.convert("RGBA")

    # 右上柔光
    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gpx = glow.load()
    cx, cy, r = S * 0.86, S * 0.08, S * 0.55
    for y in range(0, int(S * 0.62)):
        for x in range(int(S * 0.35), S):
            d = math.hypot(x - cx, y - cy)
            if d < r:
                a = int(42 * (1 - d / r) ** 2)
                gpx[x, y] = (255, 255, 255, a)
    base = Image.alpha_composite(base, glow)

    # 圆角蒙版
    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.265), fill=255)
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    out.paste(base, (0, 0), mask)

    draw = ImageDraw.Draw(out)
    cx = cy = S / 2
    R = S * 0.21
    w = int(S * 0.078)

    def arc_with_caps(start_deg, end_deg):
        bbox = [cx - R, cy - R, cx + R, cy + R]
        draw.arc(bbox, start=start_deg, end=end_deg, fill=(255, 255, 255, 255), width=w)
        for ang in (start_deg, end_deg):
            ex = cx + R * math.cos(math.radians(ang))
            ey = cy + R * math.sin(math.radians(ang))
            rr = w / 2
            draw.ellipse([ex - rr, ey - rr, ex + rr, ey + rr], fill=(255, 255, 255, 255))

    def arrow(angle_deg, cw=True):
        # angle_deg 为 PIL 角度（顺时针，0 = 3 点钟）；切线方向即顺时针运动方向
        a = math.radians(angle_deg)
        px = cx + R * math.cos(a)
        py = cy + R * math.sin(a)
        tx, ty = -math.sin(a), math.cos(a)
        if not cw:
            tx, ty = -tx, -ty
        L = math.hypot(tx, ty)
        tx, ty = tx / L, ty / L
        nx, ny = -ty, tx
        # 箭头稍微前移，覆盖弧端点
        tip_l = S * 0.085
        half_w = S * 0.050
        back = S * 0.058
        tip = (px + tx * tip_l, py + ty * tip_l)
        left = (px - tx * back + nx * half_w, py - ty * back + ny * half_w)
        right = (px - tx * back - nx * half_w, py - ty * back - ny * half_w)
        notch = (px - tx * (back - S * 0.020), py - ty * (back - S * 0.020))
        draw.polygon([tip, left, notch, right], fill=(255, 255, 255, 255))

    # 上弧：左上 -> 右上（PIL 242° → 330°），箭头在 330° 指向右下
    arc_with_caps(242, 330)
    arrow(330, cw=True)
    # 下弧：右下 -> 左下（PIL 62° → 150°），箭头在 150° 指向左上
    arc_with_caps(62, 150)
    arrow(150, cw=True)

    # 中心圆点
    dr = S * 0.043
    draw.ellipse([cx - dr, cy - dr, cx + dr, cy + dr], fill=(255, 255, 255, 240))
    return out


def main() -> None:
    master = make_master()
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    master.save(OUT, format="ICO", sizes=sizes)
    png = master.resize((256, 256), Image.LANCZOS)
    png.save(OUT.with_name("icon.png"))
    print("saved", OUT)


if __name__ == "__main__":
    main()
