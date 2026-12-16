#!/usr/bin/env python3
"""生成应用图标（商店要求 128~512 正方形 PNG）。

图案是调音器表盘：半圆刻度 + 指针，指针故意偏一点（不是正中），
这样一眼能看出「这是个调音的东西」，而不是一个普通的圆圈。

2026-12-16 改版：原来是深色圆角卡片 + 小表盘，在启动器里深色卡片融进背景、
看着比满幅彩色图标小一圈。现在改成满幅圆角彩色底 + 大号白色图形，
占地和 PocketRF 一致；配色跟 ZeroFilmz 统一为媒体蓝 #3B7BF5 + 白色。
"""
import math
import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assets")

TILE = (0x3B, 0x7B, 0xF5)   # 满幅底色：与 ZeroFilmz 一致的媒体蓝
INK = (255, 255, 255)        # 图形：纯白，小尺寸下对比度最高


def app_icon(size=256):
    ss = 4
    S = size * ss
    s = S / 256.0
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)

    # 满幅圆角底：只留约 3% 边距（和 PocketRF 图标 3/90 的边距同比例）
    d.rounded_rectangle([6 * s, 6 * s, 250 * s, 250 * s],
                        radius=54 * s, fill=TILE + (255,))

    cx, cy = 128 * s, 162 * s
    r = 92 * s
    start, end = 200, 340            # PIL 角度：0 在右，顺时针；两端比刻度各宽 5°
    d.arc([cx - r, cy - r, cx + r, cy + r], start, end, fill=INK + (255,),
          width=max(2, int(15 * s)))

    # 刻度画在弧线内侧、留出间隙；两端不放刻度（贴着弧端会像弧下长了脚）
    for i in range(1, 10):
        ang = math.radians(205 + 130 * i / 10.0)
        mk = i == 5
        inner = r - (36 if mk else 25) * s
        outer = r - 17 * s
        d.line([cx + math.cos(ang) * inner, cy + math.sin(ang) * inner,
                cx + math.cos(ang) * outer, cy + math.sin(ang) * outer],
               fill=INK + (255,), width=max(1, int((6 if mk else 3.5) * s)))

    # 指针偏右约 8 度：看起来像「刚拨完弦、还差一点点」
    ang = math.radians(270 + 8)
    tip = (cx + math.cos(ang) * (r - 42 * s), cy + math.sin(ang) * (r - 42 * s))
    left = math.radians(270 + 8 + 90)
    right = math.radians(270 + 8 - 90)
    w = 9 * s
    d.polygon([tip,
               (cx + math.cos(left) * w, cy + math.sin(left) * w),
               (cx + math.cos(right) * w, cy + math.sin(right) * w)],
              fill=INK + (255,))
    d.ellipse([cx - 13 * s, cy - 13 * s, cx + 13 * s, cy + 13 * s], fill=INK + (255,))
    d.ellipse([cx - 5 * s, cy - 5 * s, cx + 5 * s, cy + 5 * s], fill=TILE + (255,))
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
