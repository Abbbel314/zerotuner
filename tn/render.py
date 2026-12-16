"""界面渲染：320×170 纯 PIL 绘制。

布局（与系统内置应用同构）：
  0..29     标题栏：应用名 + 麦克风电平 + A4 校准值 + 电量/时间
  30..139   内容区：左 6 行弦列表（每行 16px），右侧大音名 + 音分刻度指针
  140..169  导航栏：正对机身 4~8 五个键

小字号中文直接渲染会被 FreeType 网格对齐切掉字顶，所以文字统一走
「3 倍超采样 + LANCZOS 缩放」，并按文本缓存字形位图。
缓存上限给到 1500：频率/音分数值每帧都在变，容量小了会反复清空重建，反而更慢。
"""
import os
import time

from PIL import Image, ImageDraw, ImageFont

from . import status as devstatus
from . import theme
from .theme import (BODY_H, BODY_Y, H, NAV_H, NAV_KEY_X, PANEL_H, PANEL_W,
                    RADIUS, TITLE_H, W)

SS_TEXT = 3
SS_ICON = 4

# 内容区分栏
STR_X0, STR_X1 = 8, 96
STR_Y0 = BODY_Y + 2
STR_ROW = 16
GAUGE_X0, GAUGE_X1 = 108, 306
GAUGE_BASE = BODY_Y + 86          # 116
GAUGE_SPAN = 50.0                 # 满量程 ±50 音分


class Renderer:
    def __init__(self, cfg):
        self.cfg = cfg
        self.refresh_theme(cfg)
        self.font_path = cfg.get("_font_path")
        self.bold_path = cfg.get("_bold_path") or self.font_path
        self.icon_path = cfg.get("_icon_path")
        self._fonts = {}
        self._masks = {}
        self._icons = {}
        self._img = None
        self.status_override = None      # 预览时注入假电量
        self.fixed_time = cfg.get("_fixed_time") or ""

    def refresh_theme(self, cfg=None):
        """改完 appearance 后重算颜色：字体缓存不动，只换配色。"""
        if cfg is not None:
            self.cfg = cfg
        self.c, self.appearance, self.theme_source = theme.resolve_machine(self.cfg)
        return self.appearance

    # ---------------------------------------------------------------- 字体

    def font(self, size, bold=False, icon=False):
        key = (size, bold, icon)
        f = self._fonts.get(key)
        if f is not None:
            return f
        path = self.icon_path if icon else (self.bold_path if bold else self.font_path)
        try:
            f = ImageFont.truetype(path, size) if path else ImageFont.load_default()
        except OSError:
            f = ImageFont.load_default()
        self._fonts[key] = f
        return f

    def textlength(self, text, size, bold=False):
        try:
            return self.font(size, bold).getlength(text)
        except Exception:
            return len(text) * size * 0.6

    def _mask(self, text, size, bold=False):
        key = (text, size, bold)
        got = self._masks.get(key)
        if got is not None:
            return got
        ss = SS_TEXT if size <= 15 else 2
        px = size * ss
        f = self.font(px, bold)
        ascent, descent = f.getmetrics()
        wpx = int(f.getlength(text)) + 4
        hpx = ascent + descent + 2
        tmp = Image.new("L", (max(2, wpx), max(2, hpx)), 0)
        ImageDraw.Draw(tmp).text((2, 1), text, font=f, fill=255, anchor="la")
        out = tmp.resize((max(1, wpx // ss), max(1, hpx // ss)), Image.LANCZOS)
        if len(self._masks) > 1500:
            self._masks.clear()
        self._masks[key] = out
        return out

    def t(self, d, xy, text, size, color, anchor="la", bold=False):
        if not text:
            return
        mask = self._mask(text, size, bold)
        w, h = mask.size
        x, y = xy
        px, py = x, y
        if anchor[0] == "m":
            px = x - w / 2
        elif anchor[0] == "r":
            px = x - w
        if anchor[1] == "m":
            py = y - h / 2
        elif anchor[1] == "b":
            py = y - h
        base = self._img if self._img is not None else getattr(d, "_image", None)
        if base is None:
            d.text((px, py), text, font=self.font(size, bold), fill=color, anchor="la")
            return
        base.paste(color, (int(round(px)), int(round(py))), mask)

    def fit(self, text, size, maxw, bold=False):
        if maxw <= 0:
            return ""
        if self.textlength(text, size, bold) <= maxw:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.textlength(text[:mid] + "…", size, bold) <= maxw:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo] + "…" if lo else "…"

    # ---------------------------------------------------------------- 图标

    def _icon_mask(self, ch, size):
        key = (ch, size)
        got = self._icons.get(key)
        if got is not None:
            return got
        f = self.font(size * SS_ICON, icon=True)
        big = Image.new("L", (size * SS_ICON + 8, size * SS_ICON + 8), 0)
        ImageDraw.Draw(big).text((4, 4), ch, font=f, fill=255, anchor="lt")
        bbox = big.getbbox()
        if bbox:
            big = big.crop(bbox)
        out = big.resize((max(1, big.width // SS_ICON), max(1, big.height // SS_ICON)),
                         Image.LANCZOS)
        if len(self._icons) > 200:
            self._icons.clear()
        self._icons[key] = out
        return out

    def glyph(self, d, name, cx, cy, size, color, anchor="mm"):
        if not name:
            return
        mask = self._icon_mask(theme.glyph(name), size)
        w, h = mask.size
        px = cx - w / 2 if anchor[0] == "m" else (cx - w if anchor[0] == "r" else cx)
        if anchor[1] == "m":
            py = cy - h / 2
        elif anchor[1] == "b":
            py = cy - h
        else:
            py = cy
        if self._img is None:
            return
        self._img.paste(color, (int(round(px)), int(round(py))), mask)

    # ---------------------------------------------------------------- 基础

    def canvas(self, bg=None, reuse=False):
        if reuse and self._img is not None and self._img.size == (W, H):
            return self._img, ImageDraw.Draw(self._img)
        img = Image.new("RGB", (W, H), bg or self.c["body"])
        self._img = img
        return img, ImageDraw.Draw(img)

    def panel(self, d, w=PANEL_W, h=PANEL_H, fill=None, border=True):
        c = self.c
        x0 = (W - w) // 2
        y0 = (H - h) // 2
        d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=RADIUS,
                            fill=fill or c["card"],
                            outline=c["border"] if border else None)
        return x0, y0, x0 + w, y0 + h

    def clock(self):
        return self.fixed_time or time.strftime("%H:%M")

    def status(self):
        if self.status_override is not None:
            return self.status_override
        try:
            return devstatus.read()
        except Exception:
            return {}

    # ---------------------------------------------------------------- 标题栏

    def titlebar(self, d, title, badge="", level=0.0):
        c = self.c
        cy = TITLE_H / 2
        d.rectangle([0, 0, W, TITLE_H], fill=c["action"])

        x = W - 6
        clock = self.clock()
        self.t(d, (x, cy), clock, 14, c["text"], "rm")
        x -= self.textlength(clock, 14) + 8

        st = self.status()
        bat = st.get("battery") if st else None
        if bat is not None:
            pct = "%d%%" % bat
            self.t(d, (x, cy), pct, 12, c["text"], "rm")
            x -= self.textlength(pct, 12) + 4
            self.glyph(d, theme.battery_glyph(bat, st.get("charging", False)), x - 8, cy, 16, c["text"])
            x -= 20

        # 麦克风电平：三格小柱子，跟着音量亮
        if level is not None:
            bw, gap = 4, 2
            base = cy + 6
            for i in range(3):
                hgt = 4 + i * 3
                on = level > (0.008, 0.03, 0.09)[i]
                col = c["primary"] if on else c["track"]
                bx = x - 8 - (2 - i) * (bw + gap)
                d.rectangle([bx, base - hgt, bx + bw, base], fill=col)
            x -= 8 + 3 * (bw + gap) + 6

        if badge:
            rw = self.textlength(badge, 11) + 12
            d.rounded_rectangle([x - rw, cy - 8, x, cy + 8], radius=3, fill=c["button"])
            self.t(d, (x - rw / 2, cy), badge, 11, c["primary"], "mm")
            x -= rw + 6

        self.t(d, (8, cy), self.fit(title, 14, max(50, x - 12), True), 14, c["text"], "lm", bold=True)
        return x

    # ---------------------------------------------------------------- 导航栏

    def navbar(self, d, actions):
        c = self.c
        top = H - NAV_H
        d.rectangle([0, top, W, H], fill=c["action"])
        for i in range(5):
            item = actions[i] if i < len(actions) else None
            if not item or item == "-":
                continue
            if isinstance(item, tuple):
                cap, label = item[0], item[1]
            else:
                cap, label = str(i + 4), str(item)
            cx = NAV_KEY_X[i]
            cap_w = self.textlength(cap, 13, True)
            gap = 5 if label else 0
            size = 12
            for size in (12, 11, 10):
                if not label or cap_w + gap + self.textlength(label, size) <= 54:
                    break
            txt_w = self.textlength(label, size) if label else 0
            x = cx - (cap_w + gap + txt_w) / 2
            self.t(d, (x, top + NAV_H / 2), cap, 13, c["primary"], "lm", bold=True)
            if label:
                self.t(d, (x + cap_w + gap, top + NAV_H / 2), label, size, c["text"], "lm")

    def frame(self, d, title, actions, badge="", level=None):
        self.titlebar(d, title, badge, level)
        self.navbar(d, actions)

    def toast(self, d, text, tone="text"):
        c = self.c
        if not text:
            return
        w = min(W - 20, self.textlength(text, 12) + 20)
        h = 22
        x0 = (W - w) / 2
        y0 = H - NAV_H - h - 6
        d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=10, fill=c["card"],
                            outline=c["border"])
        col = c.get(tone) or c["text"]
        self.t(d, (W / 2, y0 + h / 2), self.fit(text, 12, w - 14), 12, col, "mm")

    # ---------------------------------------------------------------- 主界面

    def tuner(self, app):
        c = self.c
        img, d = self.canvas()
        badge = "%s %d" % ("自动" if app.auto else "锁定", round(app.a4))
        self.frame(d, "调音器", app.footer_actions(), badge=badge,
                   level=None if app.paused else app.level)

        self._string_list(d, app)
        self._reading(d, app)
        return img

    def _string_list(self, d, app):
        c = self.c
        strs = app.strings()
        hit = app.active_string()
        for i, s in enumerate(strs):
            if i > 5:
                break
            y = STR_Y0 + i * STR_ROW
            focused = (i == hit)
            locked = (not app.auto and i == app.target)
            if focused or locked:
                d.rounded_rectangle([STR_X0 - 2, y, STR_X1, y + STR_ROW - 2],
                                    radius=4, fill=c["sel_row"])
            if locked:
                d.rectangle([STR_X0 - 2, y + 2, STR_X0, y + STR_ROW - 4], fill=c["primary"])

            name_col = c["text"] if (focused or locked) else c["disabled"]
            self.t(d, (STR_X0 + 8, y + STR_ROW / 2 - 1), "%d" % s["num"], 10,
                   c["primary"] if locked else c["disabled"], "mm")
            self.t(d, (STR_X0 + 24, y + STR_ROW / 2 - 1), s["label"], 13,
                   name_col, "lm", bold=focused or locked)

            if focused and app.cents is not None:
                cents = app.cents
                if abs(cents) > 99:
                    txt = "×"
                elif abs(cents) >= 1:
                    txt = "%+d" % round(cents)
                else:
                    txt = "0"
                self.t(d, (STR_X1 - 4, y + STR_ROW / 2 - 1), txt, 10,
                       c[theme.accuracy_tone(cents)], "rm")

    def _reading(self, d, app):
        c = self.c
        x0, x1 = STR_X1 + 6, W - 8
        mid = (x0 + x1) / 2

        head = "%s · %s" % (app.instrument_name(), app.preset_name())
        self.t(d, (mid, BODY_Y + 5), self.fit(head, 11, x1 - x0), 11, c["disabled"], "mm")

        # 大音名
        note = app.display_note()
        if app.cents is None:
            note_col = c["disabled"]
        elif app.wrong_string:
            note_col = c["warning"]
        elif app.hit >= 0 or not app.auto:
            note_col = c[theme.accuracy_tone(app.cents)]
        else:
            note_col = c["warning"]
        self.t(d, (mid, BODY_Y + 34), note, 40, note_col, "mm", bold=True)

        # 频率：没信号时只有锁定模式才报目标值，自动模式报目标会误导
        if app.freq:
            freq_txt = "%.1f Hz" % app.freq
            freq_col = c["text"]
        elif not app.auto and app.target_freq():
            freq_txt = "目标 %.1f Hz" % app.target_freq()
            freq_col = c["disabled"]
        else:
            freq_txt = ""
            freq_col = c["disabled"]
        self.t(d, (mid, BODY_Y + 60), freq_txt, 11, freq_col, "mm")

        self._gauge(d, app)

        # 状态行
        label, tone = app.status_line()
        self.t(d, (mid, BODY_Y + 99), self.fit(label, 11, x1 - x0), 11,
               c[tone] if tone else c["disabled"], "mm")

    def _gauge(self, d, app):
        c = self.c
        gb = GAUGE_BASE
        gmid = (GAUGE_X0 + GAUGE_X1) / 2
        scale = (GAUGE_X1 - GAUGE_X0) / 2.0 / GAUGE_SPAN

        # 准区（±10 音分）淡绿底
        half = 10 * scale
        d.rectangle([gmid - half, gb + 2, gmid + half, gb + 4],
                    fill=theme.mix(c["body"], c["success"], 0.45))
        d.line([GAUGE_X0, gb, GAUGE_X1, gb], fill=c["track"], width=1)

        for v in (-50, -40, -30, -20, -10, 0, 10, 20, 30, 40, 50):
            x = gmid + v * scale
            if v == 0:
                h = 13
            elif abs(v) == 50:
                h = 9
            elif abs(v) % 20 == 0:
                h = 6
            else:
                h = 4
            d.line([x, gb - h, x, gb], fill=c["border"] if v else c["disabled"], width=1)

        cents = app.cents
        if cents is None or getattr(app, "wrong_string", False):
            # 弹错弦时画指针没有意义（偏差是相对另一根弦算的），只保留刻度
            return
        if app.auto and app.hit < 0:
            # 弹的音不属于当前调弦，指针同样是空信息
            return
        pv = max(-GAUGE_SPAN, min(GAUGE_SPAN, cents))
        px = gmid + pv * scale
        col = c[theme.accuracy_tone(cents)]
        d.polygon([(px, gb + 3), (px - 5, gb - 11), (px + 5, gb - 11)], fill=col)

    # ---------------------------------------------------------------- 帮助

    def help(self, app):
        c = self.c
        img, d = self.canvas()
        self.frame(d, "按键说明 · %s" % app.instrument_name(), [("Esc", "返回")])

        rows = [
            ("F / X", "上下选弦（锁定模式）"),
            ("Enter", "自动 / 锁定切换"),
            ("空格", "暂停 / 继续监听"),
            ("Tab", "换乐器"),
            ("Z / C", "上 / 下一个调弦"),
            ("4 - 8", "底部五个动作"),
            ("9 / fn+P", "深色 / 浅色"),
        ]
        y = BODY_Y + 5
        for k, v in rows:
            self.t(d, (10, y), k, 11, c["primary"], "lt", bold=True)
            self.t(d, (64, y), v, 11, c["text"], "lt")
            y += 13

        # 右栏：当前调弦的目标频率，对着调最有用
        x = 214
        d.line([x - 10, BODY_Y + 4, x - 10, H - NAV_H - 6], fill=c["border"])
        self.t(d, (x, BODY_Y + 5), "目标频率", 10, c["disabled"], "lt")
        y = BODY_Y + 20
        for s in app.strings()[:6]:
            self.t(d, (x, y), "%d弦 %s" % (s["num"], s["label"]), 11, c["text"], "lt")
            self.t(d, (W - 10, y), "%.1f" % s["freq"], 10, c["disabled"], "rt")
            y += 14
        return img
