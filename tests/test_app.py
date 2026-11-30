"""状态机与调弦表的行为测试（不需要麦克风、不需要屏幕）。

跑法：python -m unittest discover -s tests -v
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tn import app as appmod  # noqa: E402
from tn import config as cfgmod, display, instruments, keys, render  # noqa: E402


def make_app(**over):
    cfg = json.loads(json.dumps(cfgmod.DEFAULTS))
    cfg.update(over)
    cfg["save_state"] = False          # 测试不许写用户配置
    cfg["_font_path"] = cfgmod.find_font(cfg)
    cfg["_bold_path"] = cfgmod.find_bold_font(cfg)
    cfg["_icon_path"] = cfgmod.find_icon_font(cfg)
    R = render.Renderer(cfg)
    return appmod.App(cfg, R, display.NullDisplay(), keys.ScriptedReader([]))


class TestStrings(unittest.TestCase):
    def test_guitar_has_six_strings_high_to_low(self):
        a = make_app()
        strs = a.strings()
        self.assertEqual(len(strs), 6)
        self.assertEqual([s["num"] for s in strs], [6, 5, 4, 3, 2, 1])
        self.assertEqual(strs[0]["label"], "E2")
        self.assertEqual(strs[-1]["label"], "E4")
        # 从低到高，频率必须单调递增
        freqs = [s["freq"] for s in strs]
        self.assertEqual(freqs, sorted(freqs))

    def test_ukulele_high_g_is_not_monotonic(self):
        """High-G 的 4 弦 G4 比 3 弦 C4 高，顺序不能靠频率排序。"""
        a = make_app(instrument="ukulele")
        strs = a.strings()
        self.assertEqual([s["label"] for s in strs], ["G4", "C4", "E4", "A4"])
        self.assertGreater(strs[0]["freq"], strs[1]["freq"])

    def test_bass_five_string_reaches_b0(self):
        _, ins = instruments.find_instrument("bass")
        strs = instruments.strings(ins, 2)
        self.assertEqual(len(strs), 5)
        self.assertLess(strs[0]["freq"], 32)

    def test_all_presets_load(self):
        for ins in instruments.INSTRUMENTS:
            for i in range(len(ins["presets"])):
                strs = instruments.strings(ins, i)
                self.assertTrue(strs)
                for s in strs:
                    self.assertGreater(s["freq"], 20)


class TestInteraction(unittest.TestCase):
    def test_cycle_instrument(self):
        a = make_app()
        self.assertEqual(a.instrument_name(), "吉他")
        a.handle(["4"])
        self.assertEqual(a.instrument_name(), "尤克里里")
        self.assertEqual(len(a.strings()), 4)
        a.handle(["4"])
        self.assertEqual(a.instrument_name(), "贝斯")
        a.handle(["4"])
        self.assertEqual(a.instrument_name(), "吉他")

    def test_preset_wraps(self):
        a = make_app()
        n = len(a.ins["presets"])
        for _ in range(n):
            a.handle(["5"])
        self.assertEqual(a.preset, 0)
        a.handle(["z"])
        self.assertEqual(a.preset, n - 1)

    def test_auto_to_locked_on_arrow(self):
        a = make_app()
        self.assertTrue(a.auto)
        a.handle(["x"])
        self.assertFalse(a.auto)
        self.assertEqual(a.target, 1)

    def test_toggle_auto_keeps_target(self):
        a = make_app()
        a.handle(["enter"])
        self.assertFalse(a.auto)
        a.handle(["enter"])
        self.assertTrue(a.auto)

    def test_calibration_cycles(self):
        a = make_app()
        seen = []
        for _ in range(4):
            a.handle(["7"])
            seen.append(a.a4)
        self.assertEqual(seen, [442.0, 435.0, 415.0, 440.0])

    def test_paused_and_help(self):
        a = make_app()
        a.handle(["space"])
        self.assertTrue(a.paused)
        a.handle(["8"])
        self.assertEqual(a.page, "help")
        self.assertEqual(len(a.footer_actions()), 1)
        a.handle(["esc"])
        self.assertEqual(a.page, "tuner")
        self.assertTrue(a.running)

    def test_esc_quits(self):
        a = make_app()
        a.handle(["esc"])
        self.assertFalse(a.running)


class TestReading(unittest.TestCase):
    def test_idle_status(self):
        a = make_app()
        a.mic = object()               # 有麦克风但还没拨弦
        text, tone = a.status_line()
        self.assertEqual(text, "拨一下琴弦")
        self.assertEqual(a.display_note(), "—")

    def test_no_mic_status(self):
        a = make_app()
        text, tone = a.status_line()
        self.assertIn("麦克风", text)
        self.assertEqual(tone, "warning")

    def test_message_takes_over_status_line(self):
        a = make_app()
        a.toast("锁定第 3 弦 G3")
        text, _ = a.status_line()
        self.assertEqual(text, "锁定第 3 弦 G3")

    def test_classify_in_tune(self):
        a = make_app()
        a.freq = 110.0                 # A2 精确值
        a._classify()
        self.assertEqual(a.hit, 1)
        self.assertEqual(a.note, "A2")
        self.assertAlmostEqual(a.cents, 0.0, delta=0.5)

    def test_classify_detuned(self):
        a = make_app()
        a.freq = 110.0 * 2 ** (12 / 1200.0)
        a._classify()
        self.assertAlmostEqual(a.cents, 12.0, delta=0.5)

    def test_locked_wrong_string(self):
        a = make_app()
        a.auto = False
        a.target = 0                   # 锁定 6 弦 E2
        a.freq = 440.0                 # 却在弹 A4
        a._classify()
        self.assertTrue(a.wrong_string)
        self.assertEqual(a.note, "A4")  # 大音名显示实际响的音
        self.assertEqual(a.hit, -1)

    def test_out_of_tuning(self):
        a = make_app()
        a.freq = 130.81                # C3 不在 EADGBE 里
        a._classify()
        self.assertEqual(a.hit, -1)
        self.assertEqual(a.note, "C3")

    def test_smoothing_rejects_outlier(self):
        a = make_app()
        a._hist.extend([110.0, 110.2, 110.1])
        a._hist.append(220.0)          # 突然跳八度
        self.assertLess(a._smooth(), 120.0)

    def test_decay_clears_after_silence(self):
        a = make_app()
        a.freq, a.cents, a.note = 110.0, 2.0, "A2"
        for _ in range(appmod.SILENT_FRAMES):
            a._decay()
        self.assertIsNone(a.freq)
        self.assertIsNone(a.cents)
        self.assertEqual(a.note, "")


class TestRender(unittest.TestCase):
    def test_every_state_renders(self):
        a = make_app()
        img = a.render()
        self.assertEqual(img.size, (320, 170))
        for inst in ("guitar", "ukulele", "bass"):
            a.cfg["instrument"] = inst
            _, a.ins = instruments.find_instrument(inst)
            a._strings_cache = None
            a.page = "tuner"
            self.assertEqual(a.render().size, (320, 170))
            a.page = "help"
            self.assertEqual(a.render().size, (320, 170))

    def test_render_speed_sanity(self):
        """在电脑上单帧渲染不该超过 200ms，否则设备上根本跑不动。"""
        import time
        a = make_app()
        a.render()
        t = time.time()
        for _ in range(10):
            a.render()
        per = (time.time() - t) / 10 * 1000
        self.assertLess(per, 200, "单帧 %.0f ms 太慢" % per)


if __name__ == "__main__":
    unittest.main(verbosity=2)
