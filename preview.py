#!/usr/bin/env python3
"""电脑端出图：把调音器的各种状态渲染成 320×170 PNG。

用法：python preview.py
输出：preview/*.png 与原尺寸 2 倍图 preview/2x/*.png
"""
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tn import app as appmod
from tn import config as cfgmod, display, keys, render  # noqa: E402
from main import FakeMic  # noqa: E402

OUT = os.path.join(HERE, "preview")


def save(img, name):
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(os.path.join(OUT, "2x"), exist_ok=True)
    img.save(os.path.join(OUT, name + ".png"))
    img.resize((img.width * 2, img.height * 2), Image.NEAREST).save(
        os.path.join(OUT, "2x", name + ".png"))


def make(a4=440.0, instrument="guitar"):
    cfg = cfgmod.load()
    cfg["_fixed_time"] = "21:07"
    cfg["a4"] = a4
    cfg["instrument"] = instrument
    cfg["preset"] = 0
    cfg["auto"] = True
    cfg["save_state"] = False        # 出图不能污染真实配置，否则场景之间会串味
    R = render.Renderer(cfg)
    R.status_override = {"battery": 68, "charging": False, "wifi": 3}
    a = appmod.App(cfg, R, display.NullDisplay(), keys.ScriptedReader([]))
    return cfg, R, a


def feed(a, freq, detune=0.0, rounds=6):
    a.mic = FakeMic(freq * (2.0 ** (detune / 1200.0)), 44100, 4096)
    for _ in range(rounds):
        a.tick()
    a.level = 0.22


def main():
    # 1 吉他·自动·偏高 12 音分（A 弦）
    cfg, R, a = make()
    feed(a, 110.0, 12)
    save(a.render(), "01-guitar-sharp")

    # 2 吉他·自动·刚好准
    cfg, R, a = make()
    feed(a, 146.83, 1)
    save(a.render(), "02-guitar-in-tune")

    # 3 没在弹（麦克风一切正常，只是还没拨弦）
    cfg, R, a = make()
    a.mic = FakeMic(82.41, 44100, 4096, level=0.0)
    for _ in range(5):
        a.tick()
    save(a.render(), "03-idle")

    # 4 锁定模式：手动选 2 弦，结果弹的是 3 弦
    cfg, R, a = make()
    a.auto = False
    a.target = 4            # B3
    feed(a, 196.0, -6)      # 实际在弹 G3
    save(a.render(), "04-locked-wrong-string")

    # 5 锁定模式：就弹这一根，偏低 22
    cfg, R, a = make()
    a.auto = False
    a.target = 3
    feed(a, 196.0, -22)
    save(a.render(), "05-locked-flat")

    # 6 尤克里里 High-G
    cfg, R, a = make(instrument="ukulele")
    feed(a, 392.0, 3)
    save(a.render(), "06-ukulele")

    # 7 尤克里里 Low-G 调弦（含参考音提示）
    cfg, R, a = make(instrument="ukulele")
    a.auto = False
    a.next_preset()
    a.target = 0
    feed(a, 196.0, 0)
    a.message = "参考音 196.0 Hz"
    a.message_tone = "primary"
    a.message_until = 9e9
    save(a.render(), "07-ukulele-lowg-reference")

    # 8 贝斯 5 弦 B0
    cfg, R, a = make(instrument="bass")
    a.next_preset()
    a.next_preset()
    feed(a, 30.87, -14, rounds=8)
    save(a.render(), "08-bass-low-b")

    # 9 超出调弦范围（弹了个 C3）
    cfg, R, a = make()
    feed(a, 130.81, 0)
    save(a.render(), "09-out-of-tuning")

    # 10 帮助页
    cfg, R, a = make()
    a.page = "help"
    save(a.render(), "10-help")

    # 11 A4=442 校准
    cfg, R, a = make(a4=442.0)
    feed(a, 146.83 * 2 ** (2 / 1200.0), 0)
    save(a.render(), "11-calibrated-442")

    # 12 麦克风不可用
    cfg, R, a = make()
    a.mic = None
    save(a.render(), "12-no-mic")

    # 13 暂停
    cfg, R, a = make()
    feed(a, 82.41, 4)
    a.paused = True
    save(a.render(), "13-paused")

    print("预览图已输出到", OUT)


if __name__ == "__main__":
    main()
