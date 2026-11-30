#!/usr/bin/env python3
"""CardputerZero 调音器 · 入口

原生 Linux 应用：直接写 /dev/fb0、读 /dev/input/event*、走 ALSA（arecord/aplay），
不依赖 X/Wayland，也不用 root。

常用：
  zerotuner                     # 真机运行
  zerotuner --probe             # 只体检：屏幕/键盘/麦克风/字体
  zerotuner --render-to a.png   # 导出一张界面图（电脑上也能跑）
  zerotuner --simulate 110 --detune 12 --render-to a.png   # 合成信号演示
"""
import argparse
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tn import app as appmod
from tn import audio, config as cfgmod, display, instruments, keys, pitch, render


class FakeMic:
    """电脑上没麦克风时，用合成波形驱动整套流程（演示 / 截图用）。"""

    def __init__(self, freq, rate=44100, frame=4096, level=0.25, noise=0.0008):
        self.freq = freq
        self.rate = rate
        self.frame = frame
        self.level = level
        self.noise = noise
        self.error = None
        self._n = 0
        try:
            import numpy as np
            self.np = np
        except ImportError:
            self.np = None

    def latest(self, n=None):
        n = n or self.frame
        if self.np is None:
            return []
        np = self.np
        t = (np.arange(n) + self._n) / self.rate
        self._n += n
        sig = np.zeros(n)
        for k, amp in ((1, 1.0), (2, 0.32), (3, 0.15), (4, 0.07)):
            sig += amp * np.sin(2 * np.pi * k * self.freq * t)
        sig = sig / max(1e-9, np.max(np.abs(sig))) * self.level
        return sig + np.random.normal(0, self.noise, n)

    def alive(self):
        return True

    def close(self):
        pass


class FileMic:
    """拿一个 wav 当麦克风（手机录一段拨弦，拷到电脑上验证）。

    只认 PCM wav；手机录的 m4a/aac 先转：
      ffmpeg -i in.m4a -ac 1 -ar 44100 -sample_fmt s16 out.wav
    """

    def __init__(self, path, rate=44100, frame=4096):
        import wave
        try:
            import numpy as np
        except ImportError:
            raise SystemExit("需要 numpy：pip install numpy")
        self.np = np
        self.rate, self.frame = rate, frame
        self.error = None
        with wave.open(path, "rb") as w:
            ch, width, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
            raw = w.readframes(w.getnframes())
        if width != 2:
            raise SystemExit("只支持 16bit PCM wav，转一下：ffmpeg -i in.wav -sample_fmt s16 out.wav")
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        if ch > 1:
            data = data.reshape(-1, ch).mean(axis=1)
        if sr != rate and data.size:
            n = int(round(data.size * rate / sr))
            data = np.interp(np.arange(n) * (sr / rate), np.arange(data.size), data).astype(np.float32)
        if data.size < frame * 2:
            raise SystemExit("录音太短（%d 样本），至少要 %.1f 秒" % (data.size, frame * 2 / rate))
        self.data = data
        self.pos = 0

    def latest(self, n=None):
        n = n or self.frame
        np = self.np
        end = self.pos + n
        if end <= self.data.size:
            out = self.data[self.pos:end]
        else:                                  # 到头了从头再来
            out = np.concatenate((self.data[self.pos:], self.data[:end - self.data.size]))
        self.pos = end % self.data.size
        return out.copy()

    def alive(self):
        return True

    def close(self):
        pass


def probe(cfg):
    import glob
    import time

    ok = True
    print("== 调音器运行环境 ==")
    print("Python      %s" % sys.version.split()[0])

    try:
        import numpy
        print("numpy       %s（检测算法依赖它）" % numpy.__version__)
    except ImportError:
        print("numpy       未安装！sudo apt install python3-numpy")
        ok = False

    print("中文字体    %s" % (cfg.get("_font_path") or "没找到！sudo apt install fonts-noto-cjk"))
    print("图标字体    %s" % (cfg.get("_icon_path") or "没找到！检查 assets/fonts/Phosphor-Fill.ttf"))

    dev = cfg["fb"].get("dev", "/dev/fb0")
    fb = None
    if not os.path.exists(dev):
        print("framebuffer %s 不存在（电脑上正常，用 --render-to 导图）" % dev)
    else:
        try:
            fb = display.Framebuffer(dev, int(cfg["fb"].get("bits", 0) or 0),
                                     cfg["fb"].get("byteorder", "bgra"))
        except Exception as ex:
            print("framebuffer 打不开：%s（要 video 组权限）" % ex)
            ok = False

    kb = cfg.get("keyboard", "")
    if kb and os.path.exists(kb):
        print("键盘        %s" % kb)
    else:
        cands = sorted(glob.glob("/dev/input/event*"))
        print("键盘        %s 不存在，可用：%s" % (kb or "(未配置)", " ".join(cands) or "无"))

    print("arecord     %s" % _which("arecord"))
    print("aplay       %s" % _which("aplay"))
    for line in audio.list_devices()[:4]:
        print("采集设备    %s" % line)

    print("\n== 试开麦克风 ==")
    mic = None
    try:
        t0 = time.time()
        mic = audio.open_mic(cfg.get("mic_device") or "default")
        print("已打开      %d Hz / %d 帧（%.0f ms，协商耗时 %.2fs）"
              % (mic.rate, mic.frame, mic.frame * 1000.0 / mic.rate, time.time() - t0))
        time.sleep(0.4)
        frame = mic.latest(mic.frame)
        lvl = pitch.rms(frame)
        freq, clarity = pitch.detect(frame, mic.rate, window=mic.frame // 2)
        if lvl > 0.004:
            print("输入电平    %.4f（有声音）" % lvl)
        elif lvl > 0.0015:
            print("输入电平    %.4f（很安静，拨一下弦试试）" % lvl)
        else:
            print("输入电平    %.4f（几乎没有信号：麦克风可能被静音了）" % lvl)
            print("            检查：amixer -c 0 sset 'Capture' cap")
        if freq:
            print("检测到      %.1f Hz（清晰度 %.2f）" % (freq, clarity))
        # 报告一次实际耗时，设备上跑得动跑不动心里有数
        t0 = time.time()
        for _ in range(5):
            pitch.detect(frame, mic.rate, window=mic.frame // 2)
        print("单次检测    %.1f ms" % ((time.time() - t0) / 5 * 1000))
    except audio.AudioError as ex:
        print("麦克风失败  %s" % ex)
        ok = False
    finally:
        if mic:
            mic.close()

    if fb is not None:
        rend = render.Renderer(cfg)
        a = appmod.App(cfg, rend, display.NullDisplay(), keys.ScriptedReader([]))
        img = a.render()
        t = time.time()
        for _ in range(10):
            img = a.render()
        print("\n渲染一屏    %.1f ms" % ((time.time() - t) / 10 * 1000))
        t = time.time()
        for _ in range(10):
            display.pack(img, fb.bpp, fb.byteorder)
        print("打包一帧    %.1f ms" % ((time.time() - t) / 10 * 1000))
        fb.close()

    print("提示        当前用户需在 video / input 组：sudo usermod -aG video,input $USER")
    print("== 检查完毕，%s ==" % ("可以跑" if ok else "有问题，见上"))
    return 0 if ok else 2


def list_mics():
    devs = audio.list_input_devices()
    if not devs:
        print("没找到输入设备（Windows 上需要 pip install sounddevice）")
        return 2
    print("== 可用麦克风 ==")
    for i, name, sr, is_default in devs:
        print("%s %-3d %-42s %5.0f Hz" % ("*" if is_default else " ", i, name[:42], sr or 0))
    print("\n用 --mic-device <序号或名字> 指定，默认走系统默认输入设备")
    return 0


def measure(cfg, seconds=5.0):
    """实测信号：采集 N 秒，逐行打印电平/频率/音名/音分。

    设备上验 arecord 通路，电脑上验 sounddevice 通路，检测的代码完全一样。
    """
    print("== 麦克风实测 %.0f 秒：对着麦克风拨弦（或哼一个音）==" % seconds)
    try:
        mic = audio.open_mic(cfg.get("mic_device") or "default")
    except audio.AudioError as ex:
        print("打不开麦克风：%s" % ex)
        return 3
    cfg["sample_rate"], cfg["frame"] = mic.rate, mic.frame
    print("后端 %-16s %5d Hz  %4d 帧（%.0f ms）"
          % (type(mic).__name__, mic.rate, mic.frame, mic.frame * 1000.0 / mic.rate))

    _, instrument = instruments.find_instrument(cfg.get("instrument") or "guitar")
    strs = instruments.strings(instrument, int(cfg.get("preset") or 0),
                               float(cfg.get("a4") or 440.0))

    peak = 0.0
    hits = []
    total = 0
    t0 = time.time()
    try:
        while time.time() - t0 < seconds:
            time.sleep(0.12)
            frame = mic.latest(mic.frame)
            lvl = pitch.rms(frame)
            peak = max(peak, lvl)
            total += 1
            freq, clarity = pitch.detect(frame, mic.rate, window=mic.frame // 2)
            bar = "#" * min(24, int(lvl * 200)) + "." * max(0, 24 - min(24, int(lvl * 200)))
            stamp = "%4.1fs" % (time.time() - t0)
            if freq and clarity >= pitch.MIN_CLARITY:
                name, octave, cents = pitch.freq_to_note(freq, float(cfg.get("a4") or 440.0))
                which = ""
                for i, s in enumerate(strs):
                    c = pitch.cents_between(freq, s["freq"])
                    if abs(c) <= 50:
                        which = "→ %d弦 %s %+d" % (s["num"], s["label"], round(c))
                        break
                hits.append(freq)
                print("  %s  %.4f %s %7.1fHz  %-3s %+4d cents  %s"
                      % (stamp, lvl, bar, freq, "%s%d" % (name, octave), round(cents),
                         which or "(不在 %s 调弦里)" % instrument["name"]))
            else:
                print("  %s  %.4f %s      -        噪声 / 太轻" % (stamp, lvl, bar))
    except KeyboardInterrupt:
        pass
    finally:
        mic.close()

    print("\n== 结论 ==")
    print("峰值电平    %.4f" % peak)
    if peak < 0.002:
        print("判定        几乎没有信号")
        print("            · Windows：设置 > 隐私和安全性 > 麦克风 > 允许桌面应用访问")
        print("            · 设备：amixer -c 0 sset 'Capture' cap，再 arecord -l 确认卡号")
    elif peak < 0.02:
        print("判定        有信号但偏小（离麦克风近一点，或把输入增益调大）")
    else:
        print("判定        信号正常")
    if hits:
        hits_sorted = sorted(hits)
        med = hits_sorted[len(hits_sorted) // 2]
        name, octave, cents = pitch.freq_to_note(med, float(cfg.get("a4") or 440.0))
        print("有效检测    %d / %d 帧" % (len(hits), total))
        print("中位音高    %.1f Hz  %s%d  %+d 音分" % (med, name, octave, round(cents)))
    else:
        print("有效检测    0 / %d 帧 —— 完全没识别到音高" % total)
    return 0 if peak >= 0.002 else 4


def test_tone(cfg):
    """单独测扬声器：播 3 秒 A4，确认到底是软件没播还是硬件听不见。"""
    print("== 扬声器自检 ==")
    try:
        import sounddevice as sd
        out = sd.default.device[1]
        d = sd.query_devices(out)
        print("默认输出    %s（%d 通道，%.0f Hz）"
              % (d["name"], d["max_output_channels"], d["default_samplerate"]))
    except Exception as ex:
        print("查不到输出设备：%s" % ex)

    t = audio.Tone(gain=0.6)
    print("播放 A4 440Hz，3 秒……")
    if not t.play(440.0, 3.0):
        print("播放失败：%s" % (t.error or "未知原因"))
        return 3
    time.sleep(3.2)
    print("命令已发出。若完全听不到，按顺序查：系统音量 → 输出设备是否为扬声器 → 静音键")
    return 0


def _which(name):
    from shutil import which
    return which(name) or "未安装（sudo apt install alsa-utils）"


def main():
    ap = argparse.ArgumentParser(description="CardputerZero 吉他 / 尤克里里调音器")
    ap.add_argument("--config", help="配置文件路径（默认 ~/.config/zerotuner/config.json）")
    ap.add_argument("--fb", help="framebuffer 设备，默认 /dev/fb0")
    ap.add_argument("--keyboard", help="键盘 event 设备")
    ap.add_argument("--render-to", help="不显示，把当前界面存成 PNG")
    ap.add_argument("--probe", action="store_true", help="体检环境（屏幕/键盘/麦克风/字体）")
    ap.add_argument("--measure", type=float, nargs="?", const=5.0, metavar="SECONDS",
                    help="实测麦克风信号（默认 5 秒），电脑和真机都能用")
    ap.add_argument("--list-mics", action="store_true", help="列出输入设备")
    ap.add_argument("--test-tone", action="store_true", help="播 3 秒 A4，测扬声器")
    ap.add_argument("--mic-device", help="指定麦克风（序号或名字）")
    ap.add_argument("--no-mic", action="store_true", help="不开麦克风（只调参考音 / 截图）")
    ap.add_argument("--wav", help="用 wav 录音代替麦克风（电脑上验证算法用）")
    ap.add_argument("--simulate", type=float, metavar="HZ", help="用合成信号代替麦克风")
    ap.add_argument("--detune", type=float, default=0.0, metavar="CENTS",
                    help="配合 --simulate：把合成音调偏多少音分")
    ap.add_argument("--instrument", help="guitar / ukulele / bass")
    ap.add_argument("--a4", type=float, help="校准音高，默认 440")
    args = ap.parse_args()

    cfg = cfgmod.load(args.config)
    if args.fb:
        cfg["fb"]["dev"] = args.fb
    if args.keyboard:
        cfg["keyboard"] = args.keyboard
    if args.instrument:
        cfg["instrument"] = args.instrument
    if args.a4:
        cfg["a4"] = args.a4

    if args.mic_device:
        cfg["mic_device"] = args.mic_device
        if str(args.mic_device).isdigit():
            cfg["mic_device"] = int(args.mic_device)
    if args.list_mics:
        return list_mics()
    if args.test_tone:
        return test_tone(cfg)
    if args.measure:
        return measure(cfg, args.measure)
    if args.probe:
        return probe(cfg)

    if not cfg.get("_font_path"):
        print("[warn] 没找到中文字体，界面会显示方块：sudo apt install fonts-noto-cjk")

    # 麦克风：失败也照常进界面（还能用参考音）
    mic = None
    if args.wav:
        mic = FileMic(args.wav, int(cfg.get("sample_rate") or 44100),
                      int(cfg.get("frame") or 4096))
        print("[wav] %s，%.1f 秒" % (args.wav, mic.data.size / mic.rate))
    elif args.simulate:
        freq = args.simulate * (2.0 ** (args.detune / 1200.0))
        mic = FakeMic(freq, int(cfg.get("sample_rate") or 44100), int(cfg.get("frame") or 4096))
        print("[sim] 合成 %.2f Hz（%+.0f 音分）" % (freq, args.detune))
    elif not args.no_mic:
        try:
            mic = audio.open_mic(cfg.get("mic_device") or "default")
            # 设备可能降级采样率，必须跟着改，否则算出来的频率是错的
            cfg["sample_rate"], cfg["frame"] = mic.rate, mic.frame
            print("[mic] %d Hz, %d 帧" % (mic.rate, mic.frame))
        except audio.AudioError as ex:
            print("[warn] %s" % ex)
            print("[warn] 界面会用「麦克风不可用」提示，参考音仍可用")

    tone = audio.Tone(gain=float(cfg.get("tone_gain") or 0.45))

    rend = render.Renderer(cfg)
    dev = cfg["fb"].get("dev", "/dev/fb0")
    if args.render_to:
        disp = display.NullDisplay()
    elif os.path.exists(dev):
        disp = display.Framebuffer(dev, int(cfg["fb"].get("bits", 0) or 0),
                                   cfg["fb"].get("byteorder", "bgra"))
    else:
        print("[error] 找不到 %s。电脑上请用 --render-to 导图，或 --simulate 演示。" % dev)
        if mic:
            mic.close()
        return 2

    reader = keys.EvdevReader(cfg.get("keyboard", ""))
    application = appmod.App(cfg, rend, disp, reader, mic=mic, tone=tone)

    if args.render_to:
        for _ in range(6):          # 让平滑窗口填满，截出来的数值才稳
            application.tick()
        img = application.render()
        img.save(args.render_to)
        print("已导出", args.render_to)
        if mic:
            mic.close()
        return 0

    try:
        application.run()
    except KeyboardInterrupt:
        pass
    finally:
        disp.close()
        reader.close()
        if mic:
            mic.close()
        tone.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
