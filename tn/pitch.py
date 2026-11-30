"""基频检测：YIN（cumulative mean normalized difference）+ 抛物线插值。

为什么不用 FFT 找峰：
  吉他 6 弦空弦 E2 = 82.41Hz。1024 点、16kHz 采样的 FFT 频率分辨率是 15.6Hz，
  连 82 和 83 Hz 都分不开，而调音器要的是「几个音分」——1 音分在 82Hz 处只有 0.05Hz。
  YIN 在时域比波形周期，再对谷底做抛物线插值，误差能压到 0.1Hz 量级。

为什么不用纯自相关：
  ACF 峰容易被泛音骗（吉他的 2/3 次谐波很强），YIN 的 CMND 归一化能把倍周期错误压下去。

采样率为什么是 44.1kHz：
  精度主要受 lag（周期样本数）的整数限制。16kHz 下 1kHz 的 lag 只有 16，
  抛物线插值误差到 7 音分；44.1kHz 下同样频率 lag 44，误差降到 0.8 音分以内。
  代价只是 FFT 大一号，numpy 几毫秒的事。

数组长度与延迟：
  帧 4096 @44.1kHz ≈ 93ms，窗口取一半 2048，fmin=25Hz 时覆盖到贝斯 5 弦 B0=30.9Hz。
"""
import math

import numpy as np

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# 低于这个「清晰度」基本就是噪声 / 拨弦后的余音，不当成有效音高
MIN_CLARITY = 0.55


def rms(frame):
    x = np.asarray(frame, dtype=np.float64)
    if x.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(x * x)))


def _difference(x, w, tau_max):
    """YIN 差函数 d(tau) = Σ_{j<w} (x[j] - x[j+tau])²，用 FFT 算互相关。"""
    n = len(x)
    size = 1 << int(math.ceil(math.log2(max(2, w + tau_max + 1))))
    xa = x[:w]
    xb = x[:w + tau_max]
    fa = np.fft.rfft(xa, size)
    fb = np.fft.rfft(xb, size)
    corr = np.fft.irfft(fb * np.conj(fa), size)[:tau_max + 1]
    e0 = float(np.dot(xa, xa))
    sq = np.concatenate(([0.0], np.cumsum(xb * xb)))
    et = sq[w:w + tau_max + 1] - sq[:tau_max + 1]
    d = e0 + et - 2.0 * corr
    np.maximum(d, 0.0, out=d)
    return d


def _cmnd(d):
    """累积均值归一化：去掉 d 随 tau 增长的偏置，让阈值有意义。"""
    cm = np.ones_like(d)
    cum = np.cumsum(d)
    taus = np.arange(len(d), dtype=np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        cm[1:] = d[1:] * taus[1:] / cum[1:]
    cm[~np.isfinite(cm)] = 1.0
    cm[0] = 1.0
    return cm


def _first_dip(cm, tau_min, tau_max, threshold):
    """取第一个低于阈值的局部极小；没有就退回全局最小（低置信度也要给个数）。"""
    tau = tau_min
    while tau < tau_max:
        if cm[tau] < threshold:
            while tau + 1 <= tau_max and cm[tau + 1] < cm[tau]:
                tau += 1
            return tau
        tau += 1
    seg = cm[tau_min:tau_max + 1]
    return tau_min + int(np.argmin(seg))


def _parabolic(cm, tau):
    """三点抛物线插值，把整数 lag 细化到小数，这是精度来源。"""
    if tau <= 0 or tau >= len(cm) - 1:
        return float(tau)
    a, b, c = cm[tau - 1], cm[tau], cm[tau + 1]
    denom = a - 2.0 * b + c
    if abs(denom) < 1e-12:
        return float(tau)
    shift = 0.5 * (a - c) / denom
    if abs(shift) > 1.0:          # 插值跑飞说明谷底不干净
        return float(tau)
    return tau + shift


def detect(frame, sr=44100, fmin=25.0, fmax=2000.0, threshold=0.15, window=None):
    """返回 (频率 Hz, 清晰度 0~1)。检测不到返回 (None, 0.0)。"""
    x = np.asarray(frame, dtype=np.float64)
    if x.ndim > 1:
        x = x.mean(axis=1)
    n = x.size
    w = int(window or n // 2)
    if n < 256 or w < 128 or n - w < 128:
        return None, 0.0

    x = x - x.mean()
    if not np.any(x):
        return None, 0.0

    tau_min = max(2, int(math.floor(sr / fmax)))
    tau_max = min(n - w - 1, int(math.ceil(sr / fmin)))
    if tau_max <= tau_min + 2:
        return None, 0.0

    d = _difference(x, w, tau_max)
    cm = _cmnd(d)
    tau = _first_dip(cm, tau_min, tau_max, threshold)
    clarity = float(max(0.0, min(1.0, 1.0 - cm[tau])))

    # 倍周期纠正：低音弦偶尔会锁到 2 倍周期（低一个八度）。
    # 若 2τ 处的谷明显更浅（cm 更小），说明真正的周期是 2τ。
    tau2 = tau * 2
    if tau2 <= tau_max and cm[tau2] < cm[tau] * 0.9:
        tau = tau2
        clarity = float(max(0.0, min(1.0, 1.0 - cm[tau])))

    freq = sr / _parabolic(cm, tau)
    if not (fmin * 0.9 <= freq <= fmax * 1.05):
        return None, clarity
    return freq, clarity


def freq_to_note(freq, a4=440.0):
    """频率 → (音名, 八度, 相对最近半音的音分偏差 -50~+50)。"""
    midi = 69.0 + 12.0 * math.log2(freq / a4)
    nearest = int(round(midi))
    cents = (midi - nearest) * 100.0
    return NOTE_NAMES[nearest % 12], nearest // 12 - 1, cents


def cents_between(freq, target):
    if not freq or not target:
        return None
    return 1200.0 * math.log2(freq / target)


def note_label(name, octave):
    return "%s%d" % (name, octave)
