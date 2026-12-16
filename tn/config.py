"""配置加载：默认值 + ~/.config/zerotuner/config.json。

设备规范要求用户配置放 $HOME/.config/<App>/，这里同时兼容
「配置跟着程序目录走」的便携用法（--config 显式指定时优先）。
"""
import json
import os

# 主题机制改版号：老配置（没有这个键）里的 appearance 是写死的默认值，
# 不能当成用户的选择，load 时会按「跟随机器主题」处理。
THEME_VERSION = 2

APP_ID = "zerotuner"

DEFAULTS = {
    "font": "",
    "font_bold": "",
    "icon_font": "",
    "appearance": "auto",          # auto=跟随机器主题；也可写死 dark / light
    "accent": "",                  # 留空=用机器主题主色（~/.config/cpz/theme.conf）
    "theme_version": 2,
    "a4": 440.0,                   # 校准音高：440 / 442 / 435 / 415
    "instrument": "guitar",
    "preset": 0,
    "auto": True,                  # 自动识别正在弹哪根弦
    "mic_device": "default",
    "sample_rate": 44100,
    "frame": 4096,
    "tone_gain": 0.5,
    "save_state": True,
    "fb": {"dev": "/dev/fb0", "bits": 0, "byteorder": "bgra"},
    "keyboard": "/dev/input/by-path/platform-3f804000.i2c-event",
}

FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansSC-Regular.otf",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
]

BOLD_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansSC-Medium.otf",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
]


def user_config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, APP_ID, "config.json")


def save_appearance(value, path=None):
    """把外观选择落到用户配置，返回写入路径。"""
    p = os.path.expanduser(path or user_config_path())
    data = {}
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    data["appearance"] = value
    data["theme_version"] = THEME_VERSION
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return p


def _first(cfg, key, candidates):
    p = cfg.get(key)
    if p and os.path.exists(os.path.expanduser(p)):
        return os.path.expanduser(p)
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def find_font(cfg):
    return _first(cfg, "font", FONT_CANDIDATES)


def find_bold_font(cfg):
    return _first(cfg, "font_bold", BOLD_CANDIDATES) or find_font(cfg)


def find_icon_font(cfg):
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "assets", "fonts", "Phosphor-Fill.ttf")
    p = cfg.get("icon_font")
    if p and os.path.exists(os.path.expanduser(p)):
        return os.path.expanduser(p)
    for c in (here, "/usr/share/APPLaunch/share/font/Phosphor-Fill.ttf"):
        if os.path.exists(c):
            return c
    return None


def load(path=None):
    cfg = json.loads(json.dumps(DEFAULTS))
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for p in [path, os.path.join(here, "config.json"), user_config_path()]:
        if p and os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    _merge(cfg, json.load(f))
            except Exception as e:      # 配置坏了不能让应用起不来
                print("[warn] 读取 %s 失败: %s" % (p, e))
    # 老配置里的 appearance 不算数，统一按「跟随机器主题」处理
    if cfg.get("theme_version", 0) < THEME_VERSION:
        cfg["appearance"] = "auto"
        cfg["theme_version"] = THEME_VERSION
    cfg["_font_path"] = find_font(cfg)
    cfg["_bold_path"] = find_bold_font(cfg)
    cfg["_icon_path"] = find_icon_font(cfg)
    return cfg


def _merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v


def save(cfg, path=None):
    """只落盘用户可调的那几项，别把字体探测结果写进去。"""
    keys = ("appearance", "accent", "a4", "instrument", "preset", "auto",
            "mic_device", "sample_rate", "tone_gain", "save_state")
    data = {k: cfg[k] for k in keys if k in cfg}
    path = path or user_config_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except OSError as e:
        print("[warn] 保存配置失败: %s" % e)
        return False
