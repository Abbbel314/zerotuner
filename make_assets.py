#!/usr/bin/env python3
"""生成应用图标（商店要求 128~512 正方形 PNG）。

图形语言跟机身系统一致：Naive UI 深色底 #101014 + 主色薄荷绿 #63E2B7。
图案是调音器表盘：半圆刻度 + 指针，指针故意偏一点（不是正中），
这样一眼能看出「这是个调音的东西」，而不是一个普通的圆圈。
"""
import math
import os
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "assets")
sys.path.insert(0, HERE)

from tn import theme  # noqa: E402

BG = theme.rgb(theme.TOKENS["dark"]["body"])
PRIMARY = theme.rgb(theme.TOKENS["dark"]["primary"])
CARD = theme.rgb(theme.TOKENS["dark"]["card"])
TEXT = theme.rgb(theme.TOKENS["dark"]["text"])
ERROR = theme.rgb(theme.TOKENS["dark"]["error"])


def app_icon(size=256):
    s = size / 256.0
    im = Image.new("RGBA", (size, size), BG + (255,))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([28 * s, 28 * s, 228 * s, 228 * s],
                        radius=42 * s, fill=CARD + (255,))

    cx, cy = 128 * s, 152 * s
    r = 68 * s
    start, end = 205, 335            # PIL 角度：0 在右，顺时针
    d.arc([cx - r, cy - r, cx + r, cy + r], start, end, fill=PRIMARY + (255,),
          width=max(2, int(9 * s)))

    for i in range(11):
        ang = math.radians(start + (end - start) * i / 10.0)
        inner = r - (16 if i % 5 == 0 else 10) * s
        outer = r - 2 * s
        col = ERROR if i in (0, 10) else TEXT
        d.line([cx + math.cos(ang) * inner, cy + math.sin(ang) * inner,
                cx + math.cos(ang) * outer, cy + math.sin(ang) * outer],
               fill=col + (255,), width=max(1, int((4 if i % 5 == 0 else 2) * s)))

    # 指针偏右约 8 度：看起来像「刚拨完弦、还差一点点」
    ang = math.radians(270 + 8)
    tip = (cx + math.cos(ang) * (r - 22 * s), cy + math.sin(ang) * (r - 22 * s))
    left = math.radians(270 + 8 + 90)
    right = math.radians(270 + 8 - 90)
    w = 7 * s
    d.polygon([tip,
               (cx + math.cos(left) * w, cy + math.sin(left) * w),
               (cx + math.cos(right) * w, cy + math.sin(right) * w)],
              fill=PRIMARY + (255,))
    d.ellipse([cx - 9 * s, cy - 9 * s, cx + 9 * s, cy + 9 * s], fill=PRIMARY + (255,))
    d.ellipse([cx - 4 * s, cy - 4 * s, cx + 4 * s, cy + 4 * s], fill=CARD + (255,))
    return im


def main():
    os.makedirs(OUT, exist_ok=True)
    icon = app_icon(512)
    icon.save(os.path.join(OUT, "icon-512.png"))
    icon.resize((256, 256), Image.LANCZOS).save(os.path.join(OUT, "icon.png"))
    icon.resize((128, 128), Image.LANCZOS).save(os.path.join(OUT, "icon-128.png"))
    print("图标已生成：assets/icon.png (256), icon-128.png, icon-512.png")


if __name__ == "__main__":
    main()
