<p align="center"><img src="packaging/icon.png" width="88" alt="ZeroTuner"></p>

# ZeroTuner · CardputerZero 调音器

给 **吉他 / 尤克里里 / 贝斯** 调弦的 320×170 原生应用。直接写 `/dev/fb0`、读
`/dev/input/event*`、走 ALSA 录放音，不依赖 X/Wayland，也不用 root。

视觉和系统内置应用同源（Naive UI 深色 + 30px 标题栏/导航栏），和 `cpz-fileman`
用的是同一套主题、字体、键盘抽象。

```
┌ 调音器 ──────────── 自动 440 ▌▌▌ 🔋 68% 21:07 ┐
│ 6  E2        吉他 · 标准 EADGBE              │
│ 5  A2                                        │
│ 4  D3               D3                       │
│ 3  G3            146.9 Hz                    │
│ 2  B3      ─┼──┼──╂──┼──┼─                  │
│ 1  E4            准了 +1 音分                 │
└ 4 乐器 5 调弦 6 参考 7 校准 8 帮助 ────────────┘
```

## 功能

- **自动识别正在弹哪根弦**：不用先选弦，拨一下就知道，左侧列表高亮对应的那根
- **音分刻度尺**：±50 音分满量程，指针 + 颜色分级（≤5 准 / ≤15 可接受 / ≤30 偏 / 更多红）
- **锁定模式**：上下键锁住某根弦，界面只报这一根，适合逐弦细调
- **乐器 / 调弦**：吉他（标准、Drop D、降半音 Eb、DADGAD、Open G、Open D）、
  尤克里里（High-G、Low-G、Baritone DGBE）、贝斯（4 弦 EADG、Drop D、5 弦 BEADG）
- **参考音**：按 6 播出当前弦的标准音（带泛音和衰减，像拨了一下弦）
- **A4 校准**：440 / 442 / 435 / 415 循环，整张频率表跟着变
- 配置自动保存到 `~/.config/zerotuner/config.json`

## 按键

| 键 | 作用 |
|---|---|
| `4` / `Tab` | 换乐器（吉他 → 尤克里里 → 贝斯） |
| `5` / `C` | 下一个调弦，`Z` 上一个 |
| `6` | 播参考音 |
| `7` | 换 A4 校准值 |
| `8` / `H` | 帮助页 |
| `Enter` | 自动 / 锁定 切换 |
| `F` / `X`（或 ↑↓） | 锁定模式下选弦（自动模式下按一下即进入锁定） |
| `空格` | 暂停 / 继续监听 |
| `Esc` | 退出（长按回 HOME 由系统处理） |

## 装到设备

```bash
# 先测麦克风：比 --probe 更直接，看得见电平、频率、音名
zerotuner --measure 5
zerotuner --list-mics            # 有多路输入时挑一个：--mic-device 1

# 在 Debian / WSL 里打包，然后把 deb 传到设备
./build-deb.sh
scp dist/zerotuner_0.1.0_arm64.deb <user>@<设备IP>:~

# 设备上
sudo apt install --no-install-recommends ./zerotuner_0.1.0_arm64.deb
zerotuner --probe      # 先体检，确认麦克风能出数
```

装完会出现在 APPLaunch 主界面（应用名「调音器」）。

### 上机前必做的三件事

1. **权限**：当前用户要在 `video`、`input`、`audio` 组
   ```bash
   sudo usermod -aG video,input,audio $USER   # 重新登录生效
   ```
2. **麦克风别是静音的**：ES8389 的采集通路有时默认关着
   ```bash
   arecord -l                                  # 看卡号
   amixer -c 0 sset 'Capture' cap              # 打开采集
   arecord -D default -d 2 -f S16_LE -r 44100 /tmp/t.wav && aplay /tmp/t.wav
   ```
   能听到自己说话就说明通路通了。`arecord -l` 里的卡号不是 0 的话，
   把 `config.json` 的 `mic_device` 改成 `hw:1,0` 或 `plughw:1,0`。
3. **别用 root 跑**（商店会拒），也别忘了设备是 16bpp framebuffer
   （`display.py` 两种位深都支持）。

## 在电脑上开发

**双击 `run-sim.bat`** 就能跑起来：套着官方 template_app 的机身外壳（630×405），
屏幕里是真实运行的程序，机身上的键盘可以用鼠标点，电脑键盘也能用。

```bash
run-sim.bat              # 双击即可；没有麦克风会自动切成演示信号
python sim.py            # 同上，手动跑
python sim.py --demo     # 强制演示：指针围绕当前选中的弦慢慢漂移 ±15 音分
python sim.py --wav a.wav  # 拿一段录音当输入，循环播放
python sim.py --plain    # 不要机身外壳，只把 320×170 放大
```

模拟器里 `Ctrl+Q` 退出、`F12` 存 PNG。音频有三种来源：真实麦克风（sounddevice）、
合成演示信号、wav 录音——指针要动起来才有意义，静态图看不出调音器的感觉。

不需要设备就能调界面：

```bash
python preview.py                                # 出 13 张各状态截图到 preview/
python main.py --simulate 110 --detune 12 \
       --render-to out.png                       # 用合成信号出单张图
python main.py --wav 录音.wav --render-to out.png  # 拿真录音跑（手机录一段拨弦）
python main.py --measure 5                        # 用电脑麦克风实测（需要 sounddevice）
python main.py --list-mics                        # 列出输入设备
python -m unittest discover -s tests -v          # 34 个测试（算法 + 状态机）
```

电脑上要有麦克风就得装 `pip install sounddevice`（设备上不需要，走 arecord）。

`--simulate` 会造一个带泛音、带噪声的拨弦音喂给整套流程，所以截图里的
音名、频率、指针位置都是真实算出来的，不是硬凑的。

真机调算法最省事的办法：手机贴着琴录一段拨弦，转成 16bit PCM wav 拷到电脑上
（`ffmpeg -i in.m4a -ac 1 -ar 44100 -sample_fmt s16 out.wav`），
`--wav out.wav --render-to a.png` 就能看到每根弦算出来是多少音分。

## 算法（为什么能准）

- **YIN**（累积均值归一化差函数）而不是 FFT 找峰：吉他 6 弦 E2=82.41Hz，
  1024 点 FFT 的分辨率 15.6Hz，连 82 和 83 都分不开，而调音要的是「几个音分」。
- **44.1kHz 采样、4096 帧**：精度瓶颈是 lag 的整数化。16kHz 下 1kHz 的 lag 只有
  16 个样本，抛物线插值误差到 7 音分；44.1kHz 下是 44 个样本，误差 0.8 音分以内。
  代价只是 FFT 大一号。
- **抛物线插值** + **倍周期纠正**（低音弦偶尔锁到低八度，用 2τ 处的谷深判定）。
- **平滑**：最近 7 帧、剔除与中位数差 >25 音分的离群值再平均。否则拨弦瞬间冲高、
  衰减时往下掉，指针会跳舞。

自测数据（合成拨弦音，扫频 60–1000Hz）：**最大误差 0.8 音分**；
白噪声不会被误判成音高。

## 已知限制

- 同时响多根弦时只会报最强的那一音（调音本来就是一根一根调）
- 贝斯 5 弦 B0（30.87Hz）能测，但要求环境安静、拨得干净，低频很容易被噪声带偏
- 参考音播放期间暂停分析（否则扬声器声音会被麦克风拾回来）
- 麦克风坏了/被占用时应用照常启动，可以只用参考音

## 上架（可选）

`.deb` 结构和商店要求对齐了（`/opt` + `/usr/bin` + APPLaunch desktop + 图标）。
上架前还需要在 `app-builder.json` 里补 `package_name`、`share_code`、截图
（必须正好 320×170，`preview/` 里的图直接能用），流程见
`notes/CardputerZero-开发备忘.md` 第 8 节。

## 文件结构

```
cpz-tuner/            # 源码目录（发布名是 ZeroTuner）
├── main.py              入口：--probe / --measure / --render-to / --simulate
├── sim.py               电脑端交互模拟器（套官方机身外壳，支持鼠标点键盘）
├── run-sim.bat          双击启动模拟器（自动找带 pygame 的 Python）
├── preview.py           电脑上批量出图
├── make_assets.py       生成图标
├── build-deb.sh         打 .deb
├── tn/
│   ├── pitch.py         YIN 基频检测 + 音名/音分换算
│   ├── instruments.py   乐器与调弦表
│   ├── audio.py         arecord 采集 / aplay 参考音
│   ├── app.py           状态机：采集→检测→平滑→选弦
│   ├── render.py        320×170 界面
│   ├── theme.py         色板 / 图标 / 音准色阶
│   ├── display.py       framebuffer（RGB565/32bpp）
│   ├── keys.py          evdev 键盘
│   ├── status.py        电量 / WiFi
│   └── config.py        配置读写
├── assets/fonts/        Phosphor-Fill 图标字体
├── assets/sim/          模拟器机身外壳图（630×405，与官方 template_app 同源）
├── packaging/           .desktop
└── tests/               算法与状态机测试
```
