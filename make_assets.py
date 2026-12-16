#!/usr/bin/env python3
"""生成应用图标（商店要求 128~512 正方形 PNG）。

图案是调音器表盘：半圆刻度 + 指针，指针故意偏一点（不是正中），
这样一眼能看出「这是个调音的东西」，而不是一个普通的圆圈。

2026-12-16 改版：原来是深色圆角卡片 + 小表盘，在启动器里深色卡片融进背景、
看着比满幅彩色图标小一圈。现在改成图标区域全透明、只有大号浅蓝色表盘（#8AC7FF），
图形直接占满图标框，配色与 ZeroFilmz 一致。
"""
import math
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assets")

INK = (0x8A, 0xC7, 0xFF)      # 图形：浅蓝色（透明底，启动器深色背景上直接显图形）


def app_icon(size=256):
    ss = 4
    S = size * ss
    s = S / 256.0
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    cx, cy = 128 * s, 168 * s
    r = 104 * s
    start, end = 200, 340            # PIL 角度：0 在右，顺时针；两端比刻度各宽 5°
    d.arc([cx - r, cy - r, cx + r, cy + r], start, end, fill=INK + (255,),
          width=max(2, int(18 * s)))

    # 刻度画在弧线内侧、留出间隙；两端不放刻度（贴着弧端会像弧下长了脚）
    for i in range(1, 10):
        ang = math.radians(205 + 130 * i / 10.0)
        mk = i == 5
        inner = r - (42 if mk else 29) * s
        outer = r - 20 * s
        d.line([cx + math.cos(ang) * inner, cy + math.sin(ang) * inner,
                cx + math.cos(ang) * outer, cy + math.sin(ang) * outer],
               fill=INK + (255,), width=max(1, int((7 if mk else 4) * s)))

    # 指针偏右约 8 度：看起来像「刚拨完弦、还差一点点」
    ang = math.radians(270 + 8)
    tip = (cx + math.cos(ang) * (r - 48 * s), cy + math.sin(ang) * (r - 48 * s))
    left = math.radians(270 + 8 + 90)
    right = math.radians(270 + 8 - 90)
    w = 11 * s
    d.polygon([tip,
               (cx + math.cos(left) * w, cy + math.sin(left) * w),
               (cx + math.cos(right) * w, cy + math.sin(right) * w)],
              fill=INK + (255,))
    d.ellipse([cx - 15 * s, cy - 15 * s, cx + 15 * s, cy + 15 * s], fill=INK + (255,))
    d.ellipse([cx - 6 * s, cy - 6 * s, cx + 6 * s, cy + 6 * s], fill=(0, 0, 0, 0))
    return im.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(OUT, exist_ok=True)
    for size, name in [(512, "icon-512.png"), (256, "icon.png"), (128, "icon-128.png")]:
        app_icon(size).save(os.path.join(OUT, name))
    pkg = os.path.join(HERE, "packaging")
    os.makedirs(pkg, exist_ok=True)
    app_icon(256).save(os.path.join(pkg, "icon.png"))
    print("图标已生成：assets/icon.png (256), icon-128.png, icon-512.png")
    print("商店用：packaging/icon.png (256)")


if __name__ == "__main__":
    main()
