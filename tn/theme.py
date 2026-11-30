"""视觉规范：与 CardputerZero 系统内置界面保持一致。

W/H、标题栏、导航栏、色板、圆角都来自官方 Template（src/view/ui_const.h、theme.cpp），
和 cpz-fileman 用的是同一套，切换应用看不出割裂感。
"""

W, H = 320, 170

TITLE_H = 30                 # 标题栏（kTitleBarHeight）
NAV_H = 30                   # 导航栏（kNavBarHeight）
BODY_Y = TITLE_H
BODY_H = H - TITLE_H - NAV_H  # 110

# 底部五个动作正对机身 4~8 键
NAV_KEY_X = (49, 105, 161, 217, 273)

PANEL_W, PANEL_H = 292, 146
RADIUS = 6

TOKENS = {
    "dark": {
        "body": "101014", "card": "18181c", "action": "0f0f0f", "button": "141414",
        "border": "3d3d3d", "text": "e6e6e6", "disabled": "616161",
        "primary": "63e2b7", "info": "70c0e8", "success": "63e2b7",
        "warning": "f2c97d", "error": "e88080",
    },
    "light": {
        "body": "ffffff", "card": "ffffff", "action": "fafafc", "button": "f5f5f5",
        "border": "e0e0e6", "text": "1f2225", "disabled": "c2c2c2",
        "primary": "18a058", "info": "2080f0", "success": "18a058",
        "warning": "f0a020", "error": "d03050",
    },
}


def rgb(hexstr):
    s = hexstr.lstrip("#")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def resolve(appearance="dark", overrides=None):
    tokens = TOKENS.get(appearance) or TOKENS["dark"]
    c = {k: rgb(v) for k, v in tokens.items()}
    c["sel"] = mix(c["body"], c["primary"], 0.20)
    c["sel_row"] = mix(c["card"], c["primary"], 0.20)
    c["shadow"] = mix(c["body"], (0, 0, 0), 0.45)
    c["scrim"] = mix(c["body"], (0, 0, 0), 0.55 if appearance != "light" else 0.30)
    c["track"] = mix(c["button"], c["border"], 0.35)
    c["on_primary"] = (255, 255, 255) if appearance == "light" else (10, 12, 14)
    for k, v in (overrides or {}).items():
        c[k] = rgb(v) if isinstance(v, str) else v
    return c


# ------------------------------------------------------------------ 图标
# Phosphor-Fill 码位（与系统 ui_const.h 同名同值）
ICON = {
    "music": "e340", "music-notes": "e340",
    "play": "e3d0", "pause": "e39e", "stop": "e46c",
    "caret-right": "e13a", "caret-down": "e136", "caret-up": "e13c",
    "info": "e2ce", "warning": "e4e0", "check": "e182", "x": "e4f6",
    "list": "e2f0", "gear": "e272", "house": "e2c2", "refresh": "e094",
    "wifi-none": "e4f0", "wifi-low": "e4ec", "wifi-medium": "e4ee", "wifi-high": "e4ea",
    "bat-full": "e7c4", "bat-high": "e7c2", "bat-medium": "e7c0",
    "bat-low": "e7be", "bat-empty": "e7c6", "bat-charging": "e0bc",
}


def glyph(name):
    return chr(int(ICON[name], 16))


def wifi_glyph(level):
    if level is None:
        return "wifi-none"
    return ("wifi-low", "wifi-medium", "wifi-high")[max(0, min(2, level - 1))] if level else "wifi-low"


def battery_glyph(percent, charging=False):
    if charging:
        return "bat-charging"
    if percent is None:
        return "bat-empty"
    if percent >= 95:
        return "bat-full"
    if percent >= 70:
        return "bat-high"
    if percent >= 35:
        return "bat-medium"
    if percent >= 10:
        return "bat-low"
    return "bat-empty"


# ------------------------------------------------------------------ 音准色阶

def accuracy_tone(cents):
    """按偏差给颜色 token：越准越绿，越远越黄/红。"""
    a = abs(cents)
    if a <= 5:
        return "success"
    if a <= 15:
        return "primary"
    if a <= 30:
        return "warning"
    return "error"


def accuracy_label(cents):
    """方向交给文字，程度交给颜色（accuracy_tone），免得字符串又长又重复。"""
    if abs(cents) <= 3:
        return "准了"
    return "偏高" if cents > 0 else "偏低"
