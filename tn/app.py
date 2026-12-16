"""应用状态机：采集 → 检测 → 平滑 → 选弦 → 渲染。

平滑策略（这是我踩过的坑）：
  拨弦瞬间频率会冲高，衰减过程中又会往下掉一点，直接显示原始值指针会乱跳。
  取最近 7 帧，先剔掉与中位数相差超过 25 音分的离群值（换弦时会突然跳，
  不剔除的话要等半天才稳），再做平均。松音之后的静音靠「连续 3 帧没信号」清空。
"""
import math
import time
from collections import deque

from . import config, instruments, pitch, theme

A4_CHOICES = (440.0, 442.0, 435.0, 415.0)

ANALYZE_INTERVAL = 0.10     # 每 100ms 分析一次（采集是连续的，不会丢音）
LOOP_INTERVAL = 0.055       # 界面刷新间隔
SILENCE_LEVEL = 0.0035      # RMS 低于这个当作没在弹
SILENT_FRAMES = 3           # 连续这么多次没信号就清空显示
HISTORY = 7
CLUSTER_CENTS = 25.0        # 围绕中位数 ±25 音分内算同一根弦


class App:
    def __init__(self, cfg, rend, disp, reader, mic=None, tone=None):
        self.cfg = cfg
        self.rend = rend
        self.disp = disp
        self.reader = reader
        self.mic = mic
        self.tone = tone

        self.auto = bool(cfg.get("auto", True))
        _, self.ins = instruments.find_instrument(cfg.get("instrument", "guitar"))
        self.preset = int(cfg.get("preset", 0)) % max(1, len(self.ins["presets"]))
        self.a4 = float(cfg.get("a4", 440.0))
        self.target = 0

        self.page = "tuner"
        self.paused = False
        self.running = True

        self.freq = None
        self.clarity = 0.0
        self.level = 0.0
        self.cents = None
        self.hit = -1
        self.note = ""
        self.wrong_string = False

        self.message = ""
        self.message_tone = "text"
        self.message_until = 0.0

        self._hist = deque(maxlen=HISTORY)
        self._silent = 0
        self._strings_cache = None

    # ------------------------------------------------------------------ 数据
    def strings(self):
        key = (self.ins["id"], self.preset, self.a4)
        if self._strings_cache is None or self._strings_cache[0] != key:
            self._strings_cache = (key, instruments.strings(self.ins, self.preset, self.a4))
        return self._strings_cache[1]

    def instrument_name(self):
        return self.ins["name"]

    def preset_name(self):
        return instruments.preset_name(self.ins, self.preset)

    def active_string(self):
        if not self.auto:
            return self.target
        return self.hit

    def target_freq(self):
        strs = self.strings()
        i = self.target if not self.auto else (self.hit if self.hit >= 0 else self.target)
        if 0 <= i < len(strs):
            return strs[i]["freq"]
        return None

    def display_note(self):
        return self.note or "—"

    def status_line(self):
        """返回 (文字, 颜色 token)。

        操作提示优先占用这一行：界面上海拔最高的信息位是音准，
        用 toast 弹在底部会正好压住刻度尺和读数，所以提示改走状态行。
        """
        if self.message:
            return self.message, self.message_tone
        if self.paused:
            return "已暂停监听", "warning"
        if self.freq is None:
            if self.mic is None:
                return "麦克风未开启 · 6 听参考音", "warning"
            return "拨一下琴弦", "disabled"
        cents = self.cents or 0.0
        if self.wrong_string:
            strs = self.strings()
            return "目标是 %s · 现在响的是别的弦" % strs[self.target]["label"], "warning"
        if self.auto and self.hit < 0:
            return "%s 不在当前调弦里" % self.note, "warning"
        label = theme.accuracy_label(cents)
        if abs(cents) < 1:
            return label, theme.accuracy_tone(cents)
        return "%s %d 音分" % (label, abs(round(cents))), theme.accuracy_tone(cents)

    def footer_actions(self):
        if self.page == "help":
            # 底部 5 格固定对应 4~8 键：任意键（含 4）都能返回，显示成 4 返回 才对齐
            return ["返回"]
        return [("4", "乐器"), ("5", "调弦"), ("6", "参考"),
                ("7", "校准"), ("8", "帮助")]

    # ------------------------------------------------------------------ 采集
    def tick(self):
        if self.mic is None or self.paused:
            return
        # 参考音播放时扬声器会被自己的麦克风收进去，暂停分析免得指针乱跳
        if self.tone is not None and self.tone.playing():
            self._decay()
            return

        frame = self.mic.latest(len_frame(self.cfg))
        self.level = pitch.rms(frame)
        if self.level < SILENCE_LEVEL:
            self._decay()
            return

        freq, clarity = pitch.detect(frame, rate_of(self.cfg),
                                     window=len(frame) // 2)
        self.clarity = clarity
        if freq is None or clarity < pitch.MIN_CLARITY:
            self._decay()
            return

        self._hist.append(freq)
        self._silent = 0
        self.freq = self._smooth()
        self._classify()

    def _smooth(self):
        vals = list(self._hist)
        if len(vals) == 1:
            return vals[0]
        vals_sorted = sorted(vals)
        mid = vals_sorted[len(vals_sorted) // 2]
        keep = [v for v in vals if abs(1200.0 * math.log2(v / mid)) <= CLUSTER_CENTS]
        return sum(keep) / len(keep)

    def _decay(self):
        self._silent += 1
        self.level *= 0.6
        if self._silent >= SILENT_FRAMES:
            self._hist.clear()
            self.freq = None
            self.cents = None
            self.hit = -1
            self.note = ""
            self.wrong_string = False

    def _classify(self):
        strs = self.strings()
        self.wrong_string = False
        if self.auto:
            i, cents = instruments.nearest_string(strs, self.freq)
            self.hit = i
            if i >= 0:
                self.cents = cents
                self.note = strs[i]["label"]
            else:
                name, octave, cents2 = pitch.freq_to_note(self.freq, self.a4)
                self.cents = cents2
                self.note = "%s%d" % (name, octave)
        else:
            target = strs[self.target]
            self.cents = pitch.cents_between(self.freq, target["freq"])
            self.hit = self.target if abs(self.cents) <= 50 else -1
            if abs(self.cents) > 100:
                # 锁定模式下弹错弦：大音名要显示「现在响的是什么」，
                # 不然用户会以为目标弦自己跑调了一整个八度
                name, octave, _ = pitch.freq_to_note(self.freq, self.a4)
                self.note = "%s%d" % (name, octave)
                self.wrong_string = True
            else:
                self.note = target["label"]

    # ------------------------------------------------------------------ 交互
    _TONES = {"ok": "success", "warn": "warning", "normal": "text"}

    def toast(self, text, tone="text", seconds=2.2):
        self.message = text
        self.message_tone = self._TONES.get(tone, tone)
        self.message_until = time.time() + seconds

    # ------------------------------------------------------------ 外观

    THEME_CYCLE = ("auto", "dark", "light")
    THEME_LABEL = {"auto": "跟随机器", "dark": "深色", "light": "浅色"}

    def toggle_theme(self):
        """fn+P(F12)：跟随机器 → 深色 → 浅色 → 跟随机器，立即生效并记住。"""
        cur = str(self.cfg.get("appearance") or "auto").lower()
        idx = self.THEME_CYCLE.index(cur) if cur in self.THEME_CYCLE else 0
        nxt = self.THEME_CYCLE[(idx + 1) % len(self.THEME_CYCLE)]
        self.cfg["appearance"] = nxt
        self.cfg["theme_version"] = config.THEME_VERSION
        self.R.refresh_theme(self.cfg)
        try:
            config.save_appearance(nxt)
            self.toast("外观：" + self.THEME_LABEL[nxt], "normal", 2.2)
        except OSError as e:
            print("[warn] 保存外观失败:", e)
            self.toast("外观：" + self.THEME_LABEL[nxt] + "（没记住）", "warn", 2.0)

    def save(self):
        if not self.cfg.get("save_state", True):
            return
        self.cfg.update({
            "instrument": self.ins["id"], "preset": self.preset,
            "a4": self.a4, "auto": self.auto,
        })
        from . import config
        config.save(self.cfg)

    def handle(self, keys):
        for k in keys:
            self._one(k)

    def _one(self, k):
        if k in ("f12", "9"):               # 外观切换（9 单击 / fn+P）
            self.toggle_theme()
            return
        if self.page == "help":
            if k in ("esc", "enter", "8", "h"):
                self.page = "tuner"
            return
        if k == "esc":
            self.running = False
        elif k == "4" or k == "tab":
            self.cycle_instrument()
        elif k == "5":
            self.next_preset()
        elif k == "6":
            self.play_reference()
        elif k == "7":
            self.cycle_a4()
        elif k == "8" or k == "h":
            self.page = "help"
        elif k == "enter":
            self.toggle_auto()
        elif k == "space":
            self.paused = not self.paused
            self.toast("暂停监听" if self.paused else "继续监听")
        elif k in ("f", "up"):
            self.move_target(-1)
        elif k in ("x", "down"):
            self.move_target(1)
        elif k in ("z", "left"):
            self.prev_preset()
        elif k in ("c", "right"):
            self.next_preset()

    def cycle_instrument(self):
        i = (instruments.INSTRUMENTS.index(self.ins) + 1) % len(instruments.INSTRUMENTS)
        self.ins = instruments.INSTRUMENTS[i]
        self.preset = 0
        self.target = 0
        self._strings_cache = None
        self._hist.clear()
        self.toast("%s · %s" % (self.ins["name"], self.preset_name()))
        self.save()

    def next_preset(self, step=1):
        n = len(self.ins["presets"])
        self.preset = (self.preset + step) % n
        self.target = min(self.target, len(self.strings()) - 1)
        self._strings_cache = None
        self._hist.clear()
        self.toast("%s · %s" % (self.ins["name"], self.preset_name()))
        self.save()

    def prev_preset(self):
        self.next_preset(-1)

    def toggle_auto(self):
        self.auto = not self.auto
        if not self.auto and self.hit >= 0:
            self.target = self.hit
        self.toast("自动识别" if self.auto else "锁定第 %d 弦" % self.strings()[self.target]["num"])
        self.save()

    def move_target(self, step):
        if self.auto:
            self.auto = False
            if self.hit >= 0:
                self.target = self.hit
        n = len(self.strings())
        self.target = (self.target + step) % n
        self.toast("锁定第 %d 弦 %s" % (self.strings()[self.target]["num"],
                                        self.strings()[self.target]["label"]))
        self.save()

    def cycle_a4(self):
        try:
            i = A4_CHOICES.index(self.a4)
        except ValueError:
            i = 0
        self.a4 = A4_CHOICES[(i + 1) % len(A4_CHOICES)]
        self._strings_cache = None
        self.toast("校准 A4 = %d Hz" % round(self.a4))
        self.save()

    def play_reference(self):
        freq = self.target_freq()
        if not freq:
            return
        if self.tone is None:
            self.toast("没有可用的播放设备", "error")
            return
        if self.tone.play(freq):
            self.toast("参考音 %.1f Hz · 2.5 秒" % freq, "success")
        else:
            self.toast(self.tone.error or "播放失败", "error")

    # ------------------------------------------------------------------ 主循环
    def render(self):
        if self.message and time.time() > self.message_until:
            self.message = ""
        if self.page == "help":
            return self.rend.help(self)
        return self.rend.tuner(self)

    def run(self):
        last_analyze = 0.0
        while self.running:
            keys = self.reader.read(LOOP_INTERVAL)
            if keys:
                self.handle(keys)
            now = time.time()
            if now - last_analyze >= ANALYZE_INTERVAL:
                self.tick()
                last_analyze = now
            self.disp.show(self.render())


def len_frame(cfg):
    return int(cfg.get("frame") or 4096)


def rate_of(cfg):
    return int(cfg.get("sample_rate") or 44100)
