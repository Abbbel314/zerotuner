"""乐器与调弦表。

这里只存音名 + 八度，频率按当前 A4 实时换算（校准 442 时全表跟着走）。
弦顺序统一按弦号从大到小排（吉他 6→1，尤克里里 4→1），和琴谱习惯一致。

注意尤克里里的 High-G：4 弦 G4 比 3 弦 C4 还高，所以列表里的频率不是单调的，
自动识别弦时不能做「二分找区间」，只能逐个算音分距离。
"""

import math

SEMITONES = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5,
    "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11,
}

# 界面上统一用升号（Eb2 显示成 D#2），避免 ♭ 字形在 320 屏上糊掉
FLAT_TO_SHARP = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}


def note_midi(name, octave):
    return (octave + 1) * 12 + SEMITONES[name]


def note_freq(name, octave, a4=440.0):
    return a4 * (2.0 ** ((note_midi(name, octave) - 69) / 12.0))


def display_name(name):
    return FLAT_TO_SHARP.get(name, name)


# ---------------------------------------------------------------------------

INSTRUMENTS = [
    {
        "id": "guitar",
        "name": "吉他",
        "presets": [
            {"id": "standard", "name": "标准 EADGBE", "notes": [
                ("E", 2), ("A", 2), ("D", 3), ("G", 3), ("B", 3), ("E", 4)]},
            {"id": "dropd", "name": "Drop D", "notes": [
                ("D", 2), ("A", 2), ("D", 3), ("G", 3), ("B", 3), ("E", 4)]},
            {"id": "eb", "name": "降半音 Eb", "notes": [
                ("Eb", 2), ("Ab", 2), ("Db", 3), ("Gb", 3), ("Bb", 3), ("Eb", 4)]},
            {"id": "dadgad", "name": "DADGAD", "notes": [
                ("D", 2), ("A", 2), ("D", 3), ("G", 3), ("A", 3), ("D", 4)]},
            {"id": "openg", "name": "Open G", "notes": [
                ("D", 2), ("G", 2), ("D", 3), ("G", 3), ("B", 3), ("D", 4)]},
            {"id": "opend", "name": "Open D", "notes": [
                ("D", 2), ("A", 2), ("D", 3), ("F#", 3), ("A", 3), ("D", 4)]},
        ],
    },
    {
        "id": "ukulele",
        "name": "尤克里里",
        "presets": [
            {"id": "highg", "name": "标准 High-G", "notes": [
                ("G", 4), ("C", 4), ("E", 4), ("A", 4)]},
            {"id": "lowg", "name": "Low-G", "notes": [
                ("G", 3), ("C", 4), ("E", 4), ("A", 4)]},
            {"id": "baritone", "name": "Baritone DGBE", "notes": [
                ("D", 3), ("G", 3), ("B", 3), ("E", 4)]},
        ],
    },
    {
        "id": "bass",
        "name": "贝斯",
        "presets": [
            {"id": "standard", "name": "标准 EADG", "notes": [
                ("E", 1), ("A", 1), ("D", 2), ("G", 2)]},
            {"id": "dropd", "name": "Drop D", "notes": [
                ("D", 1), ("A", 1), ("D", 2), ("G", 2)]},
            {"id": "five", "name": "五弦 BEADG", "notes": [
                ("B", 0), ("E", 1), ("A", 1), ("D", 2), ("G", 2)]},
        ],
    },
]


def instrument(index):
    return INSTRUMENTS[index % len(INSTRUMENTS)]


def find_instrument(iid):
    for i, ins in enumerate(INSTRUMENTS):
        if ins["id"] == iid:
            return i, ins
    return 0, INSTRUMENTS[0]


def strings(ins, preset_index, a4=440.0):
    """当前调弦的弦列表：[{num, name, octave, label, freq}]，num 是琴上的弦号。"""
    presets = ins["presets"]
    preset = presets[preset_index % len(presets)]
    notes = preset["notes"]
    total = len(notes)
    out = []
    for i, (name, octave) in enumerate(notes):
        disp = display_name(name)
        out.append({
            "num": total - i,
            "name": name,
            "octave": octave,
            "label": "%s%d" % (disp, octave),
            "freq": note_freq(name, octave, a4),
        })
    return out


def preset_name(ins, preset_index):
    presets = ins["presets"]
    return presets[preset_index % len(presets)]["name"]


def nearest_string(strings_list, freq):
    """返回 (序号, 音分偏差)；不在任何弦 ±50 音分内则序号为 -1。"""
    best_i, best_c = -1, None
    for i, s in enumerate(strings_list):
        cents = 1200.0 * math.log2(freq / s["freq"])
        if best_c is None or abs(cents) < abs(best_c):
            best_i, best_c = i, cents
    if best_c is None or abs(best_c) > 50.0:
        return -1, best_c
    return best_i, best_c
