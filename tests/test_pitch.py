"""音高检测自测：合成「拨弦音」，验证检测精度。

跑法：python -m unittest discover -s tests -v
关键是不要只测纯正弦 —— 真实琴弦是基频 + 一串强泛音 + 指数衰减，
纯正弦测过了不代表算法能用。
"""
import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tn import instruments, pitch  # noqa: E402

SR = 44100
FRAME = 4096


def pluck(freq, harmonics=12, noise=0.012, decay=6.0, sr=SR, n=FRAME, seed=0):
    """合成一个拨弦音：泛音按 1/k 衰减 + 指数包络 + 白噪声。"""
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64) / sr
    sig = np.zeros(n)
    for k in range(1, harmonics + 1):
        if k * freq >= sr / 2:
            break
        phase = rng.uniform(0, 2 * math.pi)
        sig += (1.0 / k) * np.sin(2 * math.pi * k * freq * t + phase)
    sig *= np.exp(-decay * t)
    sig /= max(1e-9, np.max(np.abs(sig)))
    sig += rng.normal(0, noise, n)
    return sig


def cents(a, b):
    return 1200.0 * math.log2(a / b)


class TestDetect(unittest.TestCase):
    def check(self, freq, tol=6.0, **kw):
        got, clarity = pitch.detect(pluck(freq, **kw), SR)
        self.assertIsNotNone(got, "%.1fHz 没检测到" % freq)
        err = abs(cents(got, freq))
        self.assertLess(err, tol, "%.2fHz 测成 %.2fHz（偏差 %.1f 音分）" % (freq, got, err))
        return clarity

    def test_guitar_standard(self):
        _, ins = instruments.find_instrument("guitar")
        for s in instruments.strings(ins, 0):
            with self.subTest(string=s["label"]):
                self.check(s["freq"])

    def test_ukulele_high_g(self):
        _, ins = instruments.find_instrument("ukulele")
        for s in instruments.strings(ins, 0):
            with self.subTest(string=s["label"]):
                self.check(s["freq"])

    def test_bass_low_e(self):
        _, ins = instruments.find_instrument("bass")
        low = instruments.strings(ins, 0)[0]
        self.assertLess(low["freq"], 45)
        self.check(low["freq"], tol=8.0)

    def test_sweep(self):
        """60~1000Hz 扫一遍，模拟任意跑调的音。"""
        worst = 0.0
        for f in range(60, 1001, 10):
            got, clarity = pitch.detect(pluck(float(f), seed=f), SR)
            if got is None:
                self.fail("%dHz 没检测到" % f)
            err = abs(cents(got, float(f)))
            worst = max(worst, err)
            self.assertLess(err, 10.0, "%dHz 测成 %.1fHz" % (f, got))
        print("\n扫频最大误差 %.1f 音分" % worst)

    def test_detuned_string(self):
        """故意调偏 30 音分，算法要如实报偏差而不是硬吸到标准音。"""
        target = instruments.note_freq("A", 2)
        off = target * 2 ** (30 / 1200.0)
        got, _ = pitch.detect(pluck(off), SR)
        self.assertAlmostEqual(cents(got, target), 30.0, delta=6.0)

    def test_noise_rejected(self):
        rng = np.random.default_rng(1)
        noise = rng.normal(0, 0.2, FRAME)
        got, clarity = pitch.detect(noise, SR)
        self.assertTrue(got is None or clarity < pitch.MIN_CLARITY,
                        "白噪声被当成了音高（clarity=%.2f）" % clarity)

    def test_silence(self):
        got, clarity = pitch.detect(np.zeros(FRAME), SR)
        self.assertIsNone(got)
        self.assertEqual(clarity, 0.0)

    def test_loudness(self):
        self.assertGreater(pitch.rms(pluck(220.0)), 0.02)
        self.assertLess(pitch.rms(np.zeros(FRAME)), 1e-9)


class TestNotes(unittest.TestCase):
    def test_a4(self):
        name, octave, cents = pitch.freq_to_note(440.0)
        self.assertEqual((name, octave), ("A", 4))
        self.assertAlmostEqual(cents, 0.0, places=6)

    def test_sharp_names(self):
        self.assertEqual(pitch.freq_to_note(82.41)[:2], ("E", 2))
        self.assertEqual(pitch.freq_to_note(369.99)[:2], ("F#", 4))

    def test_calibration_moves_table(self):
        _, ins = instruments.find_instrument("guitar")
        a440 = instruments.strings(ins, 0, 440.0)[0]["freq"]
        a442 = instruments.strings(ins, 0, 442.0)[0]["freq"]
        self.assertAlmostEqual(cents(a442, a440), 1200 * math.log2(442 / 440), places=3)

    def test_nearest_string(self):
        _, ins = instruments.find_instrument("guitar")
        strs = instruments.strings(ins, 0)
        i, c = instruments.nearest_string(strs, strs[1]["freq"] * 2 ** (20 / 1200.0))
        self.assertEqual(i, 1)
        self.assertAlmostEqual(c, 20.0, delta=0.5)
        # 两根弦正中间的音不应归到任何一根
        between = strs[3]["freq"] * 2 ** (60 / 1200.0)
        self.assertEqual(instruments.nearest_string(strs, between)[0], -1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
