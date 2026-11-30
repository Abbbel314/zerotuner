#!/usr/bin/env python3
"""电脑上真跑调音器 —— 外观与官方 template_app 模拟器一致。

官方 template_app 是 C++/LVGL 的可执行文件，加载不了 Python 代码，
但它用的机身外壳图是公开的（630×405，屏幕位在 155,21），这里复用同一张外壳
和同一套键位坐标，所以窗口看起来和 template_app 一模一样，屏幕里跑的是我们的程序。

音频三种来源（决定指针会不会动）：
    python sim.py                 先试真实麦克风，打不开就自动转演示信号
    python sim.py --demo          直接演示：围绕当前选中的弦慢慢漂移 ±15 音分
    python sim.py --wav a.wav     拿一段录音当输入，循环播放

其他：
    python sim.py --plain             不画机身外壳，只把 320×170 放大
    python sim.py --appearance light   浅色外壳 + 浅色界面
    python sim.py --script 4,x,x,6     按脚本按键并逐帧存图（不开窗口，验证交互）

操作：机身键盘可以用鼠标点，电脑键盘也能用
    4 乐器  5 调弦  6 参考音  7 校准  8 帮助
    F/X 或 ↑↓ 选弦   Enter 自动/锁定   空格 暂停   Tab 换乐器
    Ctrl+Q 退出   F12 存 PNG
"""
import argparse
import math
import os
import sys
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from tn import app as appmod
from tn import audio, config as cfgmod, display, keys, render

W, H = render.W, render.H

# 官方模拟器外壳：630×405，屏幕贴在 (155, 21)，键盘从 (8,195) 起
SHELL_W, SHELL_H = 630, 405
SCREEN_XY = (155, 21)
SHELL_FILES = {
    "dark": os.path.join(HERE, "assets", "sim", "cp0-dark-simulator.png"),
    "light": os.path.join(HERE, "assets", "sim", "cp0-light-simulator.png"),
}

KEY_COLS, KEY_ROWS = 11, 4
KEY_X, KEY_Y = 8, 195
KEY_W, KEY_H = 50, 47
COL_STEP, ROW_STEP = 57, 49
ESC_RECT = (8, 142, 67, 52)
TAB_RECT = (575, 142, 48, 52)

KEY_LAYOUT = [
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "backspace",
    None, "q", "w", "e", "r", "t", "y", "u", "i", "o", "p",
    None, "a", "s", "d", "f", "g", "h", "j", "k", "l", "enter",
    None, None, None, "z", "x", "c", "v", "b", "n", "m", "space",
]

KEYMAP = {
    "escape": "esc",
    "return": "enter",
    "kp enter": "enter",
    "backspace": "backspace",
    "space": "space",
    "tab": "tab",
    "up": "up", "down": "down", "left": "left", "right": "right",
}


class DemoMic:
    """没有麦克风时的演示信号：围绕「当前选中的弦」慢慢漂移。

    指针会左右摆，看起来像有人拧弦轴慢慢调准，比一张静态图有用得多。
    """

    def __init__(self, rate=44100, frame=4096, level=0.22, swing=15.0, period=9.0):
        try:
            import numpy as np
        except ImportError:
            raise SystemExit("需要 numpy：pip install numpy")
        self.np = np
        self.rate, self.frame = rate, frame
        self.level = level
        self.swing = swing
        self.period = period
        self.app = None            # 构造完之后回填，用来跟随切换的弦
        self.error = None
        self._phase = 0.0
        self._t0 = time.time()

    def latest(self, n=None):
        n = n or self.frame
        np = self.np
        base = 110.0
        if self.app is not None:
            base = self.app.target_freq() or 110.0
        offset = self.swing * math.sin(2 * math.pi * (time.time() - self._t0) / self.period)
        f = base * (2.0 ** (offset / 1200.0))
        step = 2 * math.pi * f / self.rate
        k = np.arange(n)
        sig = np.zeros(n)
        for h, amp in ((1, 1.0), (2, 0.35), (3, 0.18), (4, 0.08)):
            sig += amp * np.sin(self._phase * h + step * h * k)
        self._phase = (self._phase + step * n) % (2 * math.pi)
        sig = sig / max(1e-9, np.max(np.abs(sig))) * self.level
        return sig + np.random.normal(0, 0.0012, n)

    def alive(self):
        return True

    def close(self):
        pass


def in_rect(x, y, rect):
    rx, ry, rw, rh = rect
    return rx <= x < rx + rw and ry <= y < ry + rh


def key_at(x, y):
    """窗口坐标 → (逻辑键, 键帽矩形)；点不到键返回 (None, None)。"""
    if in_rect(x, y, ESC_RECT):
        return "esc", ESC_RECT
    if in_rect(x, y, TAB_RECT):
        return "tab", TAB_RECT
    col = (x - KEY_X) // COL_STEP
    row = (y - KEY_Y) // ROW_STEP
    if 0 <= col < KEY_COLS and 0 <= row < KEY_ROWS:
        rect = (KEY_X + col * COL_STEP, KEY_Y + row * ROW_STEP, KEY_W, KEY_H)
        if in_rect(x, y, rect):
            key = KEY_LAYOUT[row * KEY_COLS + col]
            return (key, rect) if key else (None, rect)
    return None, None


def build_app(args):
    cfg = cfgmod.load()
    if args.appearance:
        cfg["appearance"] = args.appearance
    cfg["save_state"] = False        # 模拟器里切乐器别写进真机配置

    rate = int(cfg.get("sample_rate") or 44100)
    frame = int(cfg.get("frame") or 4096)

    source = ""
    mic = None
    if args.wav:
        from main import FileMic
        mic = FileMic(args.wav, rate, frame)
        source = "录音 %s" % os.path.basename(args.wav)
    elif args.demo:
        mic = DemoMic(rate, frame)
        source = "演示信号"
    else:
        try:
            mic = audio.open_mic(cfg.get("mic_device") or "default")
            cfg["sample_rate"], cfg["frame"] = mic.rate, mic.frame
            source = "麦克风 %d Hz" % mic.rate
        except audio.AudioError as ex:
            print("[warn] %s" % ex)
            print("[warn] 自动切到演示信号（加 --demo 可显式指定）")
            mic = DemoMic(rate, frame)
            source = "演示信号（没有麦克风）"

    R = render.Renderer(cfg)
    if not args.real_status:
        # 电脑上没有电池/WiFi 传感器，给一组假值让标题栏和机身一样
        R.status_override = {"battery": 76, "charging": False, "wifi": 3}

    tone = audio.Tone(gain=float(cfg.get("tone_gain") or 0.45))
    app = appmod.App(cfg, R, display.NullDisplay(), keys.ScriptedReader([]),
                     mic=mic, tone=tone)
    if isinstance(mic, DemoMic):
        mic.app = app
    return app, source


def map_event(e):
    """pygame 键盘事件 → 应用的逻辑键名（与机身 evdev 映射一致）。"""
    name = pygame.key.name(e.key)
    if name in KEYMAP:
        return KEYMAP[name]
    if e.unicode and len(e.unicode) == 1 and e.unicode.isprintable():
        return e.unicode.lower()
    return None


def run_script(app, script, prefix):
    """按脚本按键并逐帧存图（2 倍放大），不需要窗口，便于验证交互。"""
    os.makedirs(os.path.dirname(os.path.abspath(prefix)), exist_ok=True)
    steps = [s.strip() for s in script.split(",") if s.strip()]
    app.render()
    for i, key in enumerate(steps):
        app.handle([key])
        app.tick()
        img = app.render()
        out = "%s-%02d-%s.png" % (prefix, i + 1, key.replace("/", "_"))
        img.resize((img.width * 2, img.height * 2), 0).save(out)
        print("%-6s -> %s  (page=%s auto=%s)" % (key, os.path.basename(out), app.page, app.auto))
    return 0


def main():
    ap = argparse.ArgumentParser(description="CardputerZero 调音器 · 电脑端模拟器")
    ap.add_argument("--plain", action="store_true", help="不画机身外壳，只放大屏幕")
    ap.add_argument("--scale", type=int, default=2, help="--plain 模式的放大倍数（默认 2）")
    ap.add_argument("--appearance", choices=["dark", "light"], help="配色")
    ap.add_argument("--real-status", action="store_true", help="显示本机真实电量/WiFi")
    ap.add_argument("--demo", action="store_true", help="不用麦克风，用合成信号演示")
    ap.add_argument("--wav", help="用 wav 录音当输入")
    ap.add_argument("--script", help="按键脚本（逗号分隔，如 4,x,x,6），执行后逐帧存图")
    ap.add_argument("--frames", type=int, help="跑满 N 帧自动退出（配合 SDL_VIDEODRIVER=dummy 做验证）")
    ap.add_argument("--shot", help="中途把整个窗口存成 PNG（验证外壳+屏幕合成）")
    ap.add_argument("--shots", default=os.path.join(HERE, "preview", "sim"),
                    help="--script 模式的输出前缀")
    args = ap.parse_args()

    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    try:
        import pygame
    except ImportError:
        print("当前 Python 没有 pygame：%s" % sys.executable)
        print("装一下（任选其一）：")
        print("    pip install pygame-ce     # 新版 Python（3.14 等）只有这个有预编译包")
        print("    pip install pygame")
        return 1

    app, source = build_app(args)
    print("音频源：%s" % source)

    if args.script:
        return run_script(app, args.script, args.shots)

    scale = max(1, min(4, args.scale))
    pygame.init()
    window = pygame.display.set_mode((SHELL_W, SHELL_H))

    shell = None
    if not args.plain:
        path = SHELL_FILES["light" if app.rend.appearance == "light" else "dark"]
        try:
            shell = pygame.image.load(path).convert_alpha()
        except Exception as ex:
            print("[warn] 外壳图加载失败（%s），退化为 --plain 模式" % ex)

    if shell is not None:
        win_size = (SHELL_W, SHELL_H)
        screen_xy = SCREEN_XY
    else:
        win_size = (W * scale, H * scale)
        screen_xy = (0, 0)
        window = pygame.display.set_mode(win_size)
    pygame.display.set_caption(
        "调音器 · CardputerZero 模拟器  [%s]   点键盘或按 4-8   Ctrl+Q 退出" % source)
    clock = pygame.time.Clock()

    pressed = None
    running = True
    shot = 0
    frame_i = 0
    last_analyze = 0.0
    try:
        while running and app.running:
            for e in pygame.event.get():
                if e.type == pygame.QUIT:
                    running = False

                elif e.type == pygame.KEYDOWN:
                    mods = pygame.key.get_mods()
                    if e.key == pygame.K_q and (mods & pygame.KMOD_CTRL):
                        running = False
                        continue
                    if e.key == pygame.K_F12:
                        shot += 1
                        out = os.path.join(HERE, "preview", "sim-shot-%d.png" % shot)
                        os.makedirs(os.path.dirname(out), exist_ok=True)
                        app.render().save(out)
                        app.toast("已保存 sim-shot-%d.png" % shot, "success")
                        continue
                    key = map_event(e)
                    if key:
                        app.handle([key])

                elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and shell is not None:
                    x, y = e.pos
                    if not in_rect(x, y, (screen_xy[0], screen_xy[1], W, H)):
                        key, rect = key_at(x, y)
                        if key:
                            pressed = (key, rect)
                            app.handle([key])

            # 调音器是指针动画，不能只在按键时重绘；分析仍按 100ms 节流
            now = time.time()
            if now - last_analyze >= 0.09:
                app.tick()
                last_analyze = now

            ui = app.render()
            surf = pygame.image.frombytes(ui.tobytes(), ui.size, "RGB")
            if shell is not None:
                window.blit(shell, (0, 0))
                window.blit(surf, screen_xy)
                if pressed:
                    px, py, pw, ph = pressed[1]
                    overlay = pygame.Surface((pw, ph), pygame.SRCALPHA)
                    overlay.fill((255, 255, 255, 70))
                    window.blit(overlay, (px, py))
                    pressed = None
            else:
                window.blit(pygame.transform.scale(surf, win_size), (0, 0))
            pygame.display.flip()
            frame_i += 1
            if args.shot and frame_i == max(1, (args.frames or 30) // 2):
                pygame.image.save(window, args.shot)
                print("窗口截图 -> %s" % args.shot)
            if args.frames and frame_i >= args.frames:
                running = False
            clock.tick(20)
    finally:
        if app.tone is not None:
            app.tone.stop()
        if app.mic is not None:
            app.mic.close()
        pygame.quit()

    return 0


if __name__ == "__main__":
    sys.exit(main())
