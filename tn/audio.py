"""麦克风采集（arecord）与参考音播放（aplay）。

设备上没有 PulseAudio，直接走 ALSA：
  arecord 开一次流，后台线程把 PCM 持续塞进缓冲；
  主循环随时取「最新一帧」，界面慢一点也不会让采集丢音。

三个坑：
1. 不要每个分析周期重新起一次 arecord —— 起停有 100ms 级开销，而且会丢拨弦起始段。
2. 采样率必须问设备要，不能假设。按 44.1k → 32k → 16k 依次试，起流后等一下看进程死活。
3. aplay 写 stdin 要在线程里做，1.5 秒的参考音不能把界面卡住。
"""
import shutil
import subprocess
import sys
import threading
import time

try:
    import numpy as np
except ImportError:                 # pragma: no cover - 设备上必装 numpy
    np = None

# (采样率, 帧长) 依次尝试；帧长决定分析延迟
RATE_PLAN = [(44100, 4096), (32000, 4096), (16000, 2048)]


class AudioError(RuntimeError):
    pass


def _require_numpy():
    if np is None:
        raise AudioError("需要 numpy：sudo apt install python3-numpy")


class SoundDeviceMic:
    """跨平台采集（PortAudio）：电脑上用它，设备上走 arecord。

    机器还没到手时，这一段让「采集 → 检测」整条链路可以先用电脑麦克风验证，
    代码路径和真机完全一致，只是后端换了。
    """

    # (采样率, 帧长)：44.1k 精度最好，48k 次之（Windows 声卡常见默认值）
    PLAN = [(44100, 4096), (48000, 4096), (32000, 4096), (16000, 2048)]

    def __init__(self, device=None, prefer_rate=None):
        _require_numpy()
        try:
            import sounddevice as sd
        except ImportError:
            raise AudioError("没装 sounddevice：pip install sounddevice")
        self._sd = sd
        self.error = None
        self._lock = threading.Lock()
        self._stream = None
        self.device = device
        self._keep = 8192
        self._buf = np.zeros(self._keep, dtype=np.float32)
        last = ""
        plan = self.PLAN
        if prefer_rate:
            plan = [p for p in self.PLAN if p[0] == prefer_rate] + \
                   [p for p in self.PLAN if p[0] != prefer_rate]
        for rate, frame in plan:
            try:
                stream = sd.InputStream(device=device or None, channels=1,
                                        samplerate=rate, dtype="float32",
                                        blocksize=0, callback=self._cb)
                stream.start()
            except Exception as ex:            # PortAudioError / ValueError
                last = str(ex)
                continue
            self._stream = stream
            self.rate, self.frame = rate, frame
            self._keep = frame * 2
            self._buf = np.zeros(self._keep, dtype=np.float32)
            return
        raise AudioError("麦克风打不开：%s" % (last or "没有可用的输入设备"))

    def _cb(self, indata, frames, time_info, status):
        arr = indata[:, 0].astype(np.float32).copy()
        with self._lock:
            self._buf = np.concatenate((self._buf, arr))[-self._keep:]

    def latest(self, n=None):
        n = n or self.frame
        with self._lock:
            if self._buf.size < n:
                return np.zeros(n, dtype=np.float32)
            return self._buf[-n:].copy()

    def alive(self):
        return self._stream is not None and self._stream.active

    def close(self):
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None


def list_input_devices():
    """给 --list-mics 用：返回 [(序号, 名字, 默认采样率)]。"""
    try:
        import sounddevice as sd
    except ImportError:
        return []
    out = []
    try:
        default_in = sd.default.device[0]
    except Exception:
        default_in = -1
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_input_channels", 0) > 0:
            out.append((i, d["name"], d.get("default_samplerate"), i == default_in))
    return out


def open_mic(device="default"):
    """优先 arecord（设备上是它），不行再退到 sounddevice（电脑）。"""
    err_arec = None
    if shutil.which("arecord"):
        try:
            return MicCapture(device or "default")
        except AudioError as ex:
            err_arec = ex
    sd_device = None if str(device).lower() in ("", "none", "default") else device
    try:
        return SoundDeviceMic(sd_device)
    except AudioError as ex:
        if err_arec is not None:
            raise AudioError("%s；备用后端也失败：%s" % (err_arec, ex))
        raise


class MicCapture:
    """持续采集麦克风，暴露 latest(n) 取最新样本。"""

    def __init__(self, device="default", exe="arecord"):
        _require_numpy()
        self.device = device
        self.exe = exe
        self.rate = 44100
        self.frame = 4096
        self.error = None
        self._proc = None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._buf = np.zeros(self.frame, dtype=np.float32)
        self._keep = self.frame * 2
        self._open()

    # ------------------------------------------------------------------ 启停
    def _open(self):
        path = shutil.which(self.exe)
        if not path:
            raise AudioError("没找到 %s，装一下：sudo apt install alsa-utils" % self.exe)
        last = ""
        for rate, frame in RATE_PLAN:
            # 用时间而不是样本数指定缓冲：不同驱动对 period 的整除约束不一样，
            # 写死样本数在部分声卡上会被拒。
            period_ms = max(10, int(frame * 1000 / rate / 2))
            buffer_ms = max(40, int(frame * 1000 / rate * 2))
            cmd = [path, "-q", "-D", self.device, "-f", "S16_LE",
                   "-r", str(rate), "-c", "1", "-t", "raw",
                   "--period-time", str(period_ms * 1000),
                   "--buffer-time", str(buffer_ms * 1000)]
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, bufsize=0)
            except OSError as ex:
                last = str(ex)
                continue
            # 设备不支持这个采样率时 arecord 会立刻退出，等一小会儿看它还在不在
            time.sleep(0.18)
            if proc.poll() is not None:
                try:
                    last = proc.stderr.read().decode("utf-8", "replace").strip()
                except Exception:
                    last = "arecord 退出码 %s" % proc.returncode
                continue
            self._proc = proc
            self.rate, self.frame = rate, frame
            self._keep = frame * 2
            self._buf = np.zeros(self._keep, dtype=np.float32)
            self._thread = threading.Thread(target=self._run, name="mic", daemon=True)
            self._thread.start()
            return
        raise AudioError("麦克风打不开（%s）：%s" % (self.device, last or "未知原因"))

    def _run(self):
        block = self.frame * 2          # int16 每样本 2 字节
        while not self._stop.is_set():
            try:
                data = self._proc.stdout.read(block)
            except (OSError, ValueError):
                break
            if not data:
                break
            arr = np.frombuffer(data, dtype="<i2")
            if arr.size < 32:
                continue
            arr = arr.astype(np.float32) / 32768.0
            with self._lock:
                self._buf = np.concatenate((self._buf, arr))[-self._keep:]
        self.error = self.error or "采集线程已结束（麦克风被占用？）"

    # ------------------------------------------------------------------ 读取
    def latest(self, n=None):
        n = n or self.frame
        with self._lock:
            if self._buf.size < n:
                return np.zeros(n, dtype=np.float32)
            return self._buf[-n:].copy()

    def alive(self):
        return self._proc is not None and self._proc.poll() is None

    def close(self):
        self._stop.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=0.5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass


class Tone:
    """参考音：合成带泛音的正弦，像拨了一下弦，走 aplay 播出去。"""

    def __init__(self, exe="aplay", rate=44100, gain=0.5):
        self.exe = exe
        self.rate = rate
        self.gain = gain
        self.error = None
        self._proc = None
        self._thread = None
        self._backend = None          # "aplay" 或 "sd"
        self._until = 0.0
        self._lock = threading.Lock()

    def _synth(self, freq, seconds):
        sr = self.rate
        n = int(sr * seconds)
        t = np.arange(n, dtype=np.float64) / sr
        sig = np.zeros(n)
        for k, amp in ((1, 1.0), (2, 0.30), (3, 0.16), (4, 0.08), (5, 0.04)):
            if k * freq >= sr / 2:
                break
            sig += amp * np.sin(2 * np.pi * k * freq * t)
        sig /= max(1e-9, np.max(np.abs(sig)))
        attack = np.clip(t / 0.012, 0, 1)                   # 12ms 起音，防爆音
        decay = np.exp(-1.9 * t / seconds)
        tail = np.clip((seconds - t) / 0.06, 0, 1)          # 60ms 收尾
        sig = sig * attack * decay * tail * self.gain
        return (sig * 32767.0).astype("<i2").tobytes()

    def play(self, freq, seconds=2.5):
        if np is None:
            self.error = "需要 numpy 才能合成参考音"
            return False
        pcm = self._synth(freq, seconds)
        self.stop()
        path = shutil.which(self.exe)
        if not path:
            # 电脑上没有 aplay，退到 sounddevice（模拟器里也能听见参考音）
            return self._play_via_sounddevice(pcm, seconds)
        try:
            proc = subprocess.Popen([path, "-q", "-f", "S16_LE", "-r", str(self.rate),
                                     "-c", "1", "-t", "raw"],
                                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        except OSError as ex:
            self.error = str(ex)
            return False
        with self._lock:
            self._proc = proc
            self._backend = "aplay"
            self._until = time.time() + seconds + 0.2

        def _feed():
            try:
                proc.stdin.write(pcm)
                proc.stdin.close()
            except (BrokenPipeError, ValueError, OSError):
                pass

        self._thread = threading.Thread(target=_feed, name="tone", daemon=True)
        self._thread.start()
        return True

    def _play_via_sounddevice(self, pcm, seconds):
        try:
            import sounddevice as sd
        except ImportError:
            # 界面只有 320 宽，错误文案要短；细节打到控制台，方便定位是哪个解释器缺包
            self.error = "没有播放后端 aplay / sounddevice"
            print("[tone] 播放失败：aplay 与 sounddevice 都不可用\n"
                  "       当前解释器 %s\n"
                  "       电脑上：pip install sounddevice；设备上：sudo apt install alsa-utils"
                  % sys.executable)
            return False
        try:
            arr = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
            sd.play(arr, self.rate)
        except Exception as ex:
            self.error = "播放失败：%s" % ex
            return False
        with self._lock:
            self._backend = "sd"
            self._until = time.time() + seconds + 0.2
        return True

    def playing(self):
        with self._lock:
            if self._backend == "sd":
                if time.time() > self._until:
                    self._backend = None
                    return False
                return True
            if self._proc is None:
                return False
            if self._proc.poll() is not None or time.time() > self._until:
                self._proc = None
                return False
            return True

    def stop(self):
        with self._lock:
            sd_on = self._backend == "sd"
            self._backend = None
            proc, self._proc = self._proc, None
        if sd_on:
            try:
                import sounddevice as sd
                sd.stop()
            except Exception:
                pass
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass


def list_devices(exe="arecord"):
    """给 --probe 用：列出可用采集设备。"""
    path = shutil.which(exe)
    if not path:
        return []
    try:
        out = subprocess.run([path, "-l"], capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return []
    return [line.strip() for line in out.splitlines() if line.strip().startswith("card")]
