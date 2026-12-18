"""小满 · 桌宠动作原型。仅使用模拟事件，不连接行情服务。需要 Pillow。"""

import math
import random
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

if __package__:
    from .activity import PLAYFUL, ROUTINE_SCENES
    from .pastimes import draw_pastime
    from .companion import LABELS
    from .props import draw_props
else:
    from activity import PLAYFUL, ROUTINE_SCENES
    from pastimes import draw_pastime
    from companion import LABELS
    from props import draw_props

INK = "#512E25"
MILK = "#FFF1CF"
TREASURE_SCENES = {
    "explore_find": ("发现星点", "小满嗅到了一点星光！"),
    "explore_dig": ("寻宝挖掘", "小满正在用小铲子挖宝。"),
    "explore_found": ("发现宝藏", "小满举起了新发现！"),
}
MODES = {
    "idle": ("日常", "我在看盘呢。"),
    "eat": ("持仓走弱", "持仓回落了，我先吃两口草。"),
    "market": ("大盘走弱", "大盘有点弱，慢慢嚼一嚼。"),
    "watch": ("自选走弱", "自选里有股票回落啦。"),
    "jump": ("持仓回暖", "持仓有起色啦！"),
    "bell": ("风险提醒", "持仓触及预设风险线，请查看。"),
    "nap": ("休市", "收工，打个小盹。"),
    "offline": ("连接中断", "行情断开了，等一等。"),
    "walk": ("散步", "去任务栏走走。"),
    "run": ("奔跑", "活动一下！"),
    "rest": ("趴下", "歇歇脚。"),
    "yawn": ("哈欠", "伸个懒腰。"),
    "look": ("抬头", "你来啦。"),
    "heart": ("摸头", "收到你的摸摸！"),
    "lift": ("提起", "带我去哪儿？"),
    "coins": ("撒金币", "触及止盈目标，请查看。"),
    "flag": ("举旗", "发现新的关注标的。"),
    "scan": ("望远镜", "正在扫描行情。"),
    **{name: (title, "小满 · " + title) for name, title in LABELS.items()},
    **{name: (title, "小满正在" + title) for name, title in PLAYFUL.items()},
    **{name: (title, "小满正在" + title) for name, title in ROUTINE_SCENES.items()},
    **TREASURE_SCENES,
}


GRID = (80, 66)
# Native sprite grid. Draw at one pixel per cell and scale only after compositing.
EDGE, SHADE, RUST = "#56271e", "#89391f", "#b85324"
FUR, SUN, LIGHT = "#df762f", "#fa9c42", "#ffc26b"
CREAM, WHITE, TAN = "#ffe2ac", "#fff6d9", "#d99863"
DARK, HOOF = "#382025", "#694035"
EARLY_STAGE_NAMES = ("绒团", "探耳", "月牙", "追风", "麦穗")
STAGE_PALETTES = (
    ("#ef9857", "#ffc481", "#ffe8a1", "#ca672f"),
    ("#e9854b", "#ffb264", "#ffdb99", "#c46729"),
    ("#df762f", "#fa9c42", "#ffc26b", "#b85324"),
    ("#d4602d", "#fa8f3b", "#ffca70", "#9c3927"),
    ("#d58423", "#f8af36", "#ffde82", "#a75422"),
)
ACCESSORY_ALIASES = {
    "小叶胸针": "leaf_brooch",
    "布结尾饰": "cloth_tail",
    "圆木铃扣": "wood_bell_clasp",
    "种子挎包": "seed_satchel",
    "铜边单片镜": "brass_monocle",
    "萤石灯坠": "fluorite_pendant",
    "云纹围巾": "cloud_scarf",
    "月牙耳坠": "crescent_earring",
    "星砂罗盘": "star_compass",
    "星河斗篷": "star_cloak",
    "四季花冠": "season_crown",
    "时光怀表": "time_watch",
    "leaf_pin": "leaf_brooch",
    "cloth_tail_knot": "cloth_tail",
    "seed_bag": "seed_satchel",
    "copper_monocle": "brass_monocle",
    "fluorite_lamp": "fluorite_pendant",
    "sand_compass": "star_compass",
    "galaxy_cape": "star_cloak",
}


def resolve_stage(stage):
    if isinstance(stage, str):
        return EARLY_STAGE_NAMES.index(stage) if stage in EARLY_STAGE_NAMES else 2
    if isinstance(stage, int):
        return max(0, min(4, stage))
    return 2


def _draw_routine_props(im, mode, t):
    d = ImageDraw.Draw(im)
    wave = math.sin(math.pi * t)
    bob = round(wave)
    if mode == "wake":
        # Morning sunbeams in upper-left corner
        d.ellipse((6, 6, 16, 16), "#ffd95e", EDGE)
        for dx, dy in ((0, 7), (7, 0), (5, 5)):
            d.line((11 + dx, 11 + dy, 13 + dx + bob, 13 + dy + bob), "#ffec99", width=1)
    elif mode == "snack":
        # Cozy cushion + green grass bun
        d.rounded_rectangle((11, 48, 53, 57), 3, "#e9c496", EDGE)
        d.rectangle((14, 50, 50, 54), "#f6dfb9")
        d.ellipse((55, 49 + bob, 66, 58 + bob), "#73a83b", "#405322")
        d.line((58, 52 + bob, 63, 52 + bob), "#b5d751", width=2)
    elif mode == "read_night":
        # Warm night lamp + open book
        d.line((10, 55, 10, 26), DARK, width=2)
        d.polygon([(5, 26), (15, 26), (13, 18), (7, 18)], "#ffcf56", EDGE)
        d.ellipse((7, 27 + bob, 13, 31 + bob), "#fff1a8")
        d.polygon([(14, 52), (32, 47), (32, 59), (14, 61)], WHITE, DARK)
        d.polygon([(32, 47), (50, 52), (50, 61), (32, 59)], CREAM, DARK)
        d.line((18, 52, 29, 50), "#7b6558")
        d.line((35, 50, 46, 52), "#7b6558")
    elif mode == "blanket":
        # Cozy blanket draped over sleeping body + soft Zzz
        d.rounded_rectangle((11, 35, 49, 55), 5, "#5a7db0", "#2f4161")
        d.line((14, 41, 46, 41), "#9ec5ea", width=2)
        d.line((14, 47, 46, 47), "#dbeeff", width=1)
        for x, y in ((55, 18), (62, 12)):
            d.line((x, y + bob, x + 3, y + bob, x, y + 3 + bob, x + 3, y + 3 + bob), EDGE)


def _draw_treasure_props(im, mode, t):
    d = ImageDraw.Draw(im)
    wave = math.sin(math.pi * t)
    bob = round(wave)
    if mode == "explore_find":
        # Twinkling star near feet
        x, y = 62, 54 + bob
        d.line((x - 3, y, x + 3, y), "#ffd747", width=1)
        d.line((x, y - 3, x, y + 3), "#ffd747", width=1)
        d.point((x, y), WHITE)
    elif mode == "explore_dig":
        # Dirt mound + animated shovel
        d.polygon([(10, 60), (16, 51), (26, 51), (32, 60)], "#9b6442", DARK)
        d.line((15, 54, 24, 54), "#c98b5b")
        shift = round(2 * wave)
        d.line((28 + shift, 38 + shift, 21 + shift, 52 + shift), "#7c4a2d", width=2)
        d.polygon([(17 + shift, 51 + shift), (24 + shift, 50 + shift), (21 + shift, 56 + shift)], "#aebbc7", DARK)
        d.point((13, 47 - abs(bob) * 2), "#8c5636")
        d.point((28, 46 - abs(bob) * 2), "#8c5636")
    elif mode == "explore_found":
        # Open treasure box + rising gem sparkle
        d.rectangle((14, 49, 30, 59), "#b36b34", DARK)
        d.rectangle((14, 45, 30, 49), "#e69f45", DARK)
        d.rectangle((20, 48, 24, 52), "#ffd84d", DARK)
        sy = 36 - round(4 * abs(wave))
        d.line((20, sy, 24, sy), "#ffdf5e", width=2)
        d.line((22, sy - 2, 22, sy + 2), "#ffdf5e", width=2)


def _draw_accessories(im, accessories, mode, t, ox, oy, bell_ox, nap):
    if not accessories:
        return
    if isinstance(accessories, str):
        items = [accessories]
    else:
        items = list(accessories)
    norm = {ACCESSORY_ALIASES.get(a, a) for a in items if a}
    if not norm:
        return
    d = ImageDraw.Draw(im)
    wave = round(math.sin(math.pi * t))
    hide_eye_bell = mode == "bell"

    # Cloak / Satchel / Compass on body (under head)
    if "star_cloak" in norm:
        d.polygon([(13, 25), (34, 27), (35, 38), (12, 40)], "#2e396b", DARK)
        d.point((18, 30), "#ffe478")
        d.point((26, 33), "#ffe478")
        d.point((21, 36), "#9ee7ff")
    if "seed_satchel" in norm:
        d.rounded_rectangle((17, 29, 27, 39), 2, "#b77c4c", EDGE)
        d.rectangle((19, 31, 25, 34), "#6ea64f")
    if "star_compass" in norm:
        d.ellipse((18, 30, 26, 38), "#f5c64c", EDGE)
        d.line((22, 32, 22, 36), "#2e6fb8")
        d.line((20, 34, 24, 34), "#d9413b")
    if "cloud_scarf" in norm:
        d.line((26, 33, 36, 35, 44, 42), "#e7f5ff", width=2)
    if "cloth_tail" in norm:
        d.polygon([(11, 27 + wave), (16, 25 + wave), (15, 30 + wave)], "#ef6b73", EDGE)
    if "leaf_brooch" in norm:
        d.ellipse((28, 31, 34, 36), "#63b349", "#2c5b22")
        d.line((29, 34, 33, 32), "#b7eb75")

    # Head / Ear accessories (never obscure eyes)
    if "season_crown" in norm:
        for dx, col in ((-6, "#ff93a9"), (0, "#ffd95c"), (6, "#88d68b")):
            d.ellipse((ox + dx - 2, oy - 17, ox + dx + 2, oy - 13), col, EDGE)
    if "crescent_earring" in norm:
        d.arc((ox - 22, oy - 4, ox - 16, oy + 2), 40, 280, "#ffd24a", 2)
    if "brass_monocle" in norm and not hide_eye_bell and mode not in ("scan", "nap"):
        # Thin rim around right eye without covering pupil
        d.ellipse((ox + 5, oy - 4, ox + 15, oy + 5), outline="#d9a13b", width=1)
        d.line((ox + 15, oy + 1, ox + 17, oy + 6), "#b88228", width=1)

    # Bell-area / chest charms (hidden during bell risk alert so bell stays clear)
    if not hide_eye_bell:
        if "wood_bell_clasp" in norm and not nap:
            d.ellipse((bell_ox - 2, 41, bell_ox + 2, 45), "#9e6238", EDGE)
        if "fluorite_pendant" in norm:
            d.polygon([(33, 37), (36, 40), (33, 44), (30, 40)], "#63f0df", "#1e6e68")
        if "time_watch" in norm:
            d.ellipse((31, 36, 37, 42), "#ffd352", EDGE)
            d.line((34, 39, 34, 37), DARK)
            d.line((34, 39, 36, 39), DARK)


def draw_pet(mode, t, scale=3, facing_left=False, outfit="原装", stage=2, accessories=None):
    stage_idx = resolve_stage(stage)
    fur, sun, light, rust = STAGE_PALETTES[stage_idx]
    im = Image.new("RGBA", GRID)
    d = ImageDraw.Draw(im)
    wave = math.sin(math.pi * t)
    nap = mode in ("nap", "rest", "blanket", "snack")
    graze = mode in ("eat", "market", "watch")
    jump = mode in ("jump", "coins", "explore_found")
    lift = round(8 * max(0, math.sin(2 * math.pi * t)) ** 0.8) if jump else 0
    breath = round(wave)
    stride = math.pi * t * (6 if mode == "run" else 3)
    if mode in ("run", "walk"):
        lift = round(abs(math.sin(stride)) * (3 if mode == "run" else 1))
    if mode == "lift":
        lift = 5 + breath
    ox = oy = 0

    def poly(color, *coords, edge=None):
        d.polygon([(ox + x, oy + y) for x, y in zip(coords[::2], coords[1::2])], color, edge)

    def box(color, x, y, w, h):
        d.rectangle((ox + x, oy + y, ox + x + w - 1, oy + y + h - 1), color)

    def line(color, *coords, width=1):
        d.line([(ox + x, oy + y) for x, y in zip(coords[::2], coords[1::2])], color, width)

    def stamp(x, y, rows, color):
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch != ".":
                    box(color, x + i, y + j, 1, 1)

    if mode != "lift":
        d.ellipse((8 + lift, 58, 68 - lift, 61), "#B78359")
    if graze:
        for x in (45, 51, 58, 66, 72):
            poly(
                "#699431",
                x - 3,
                60,
                x - 5,
                55,
                x - 1,
                57,
                x,
                52,
                x + 2,
                57,
                x + 4,
                55,
                x + 3,
                60,
                edge="#405322",
            )
            line("#b5d751", x, 59, x, 56)
    # Tail curls over the rump (varies by growth stage).
    oy = (12 if nap else 0) - lift
    flick = round(3 * wave) + lift
    tx = 10 + round(wave * 2)
    ty = (26, 22, 16, 11, 12)[stage_idx] + flick
    for col, w in [(EDGE, 5), (fur, 2)]:
        line(col, 19, 34, 8, 29, 6, ty + 4, tx, ty, width=w)
    tail_puffs = (
        [(0, 0, 5)],
        [(0, 0, 4), (4, -2, 3)],
        [(0, 0, 4), (4, -2, 3)],
        [(0, 0, 3), (4, -2, 4), (9, -3, 3)],
        [(0, 0, 3), (4, -3, 3), (8, -5, 2)],
    )[stage_idx]
    tail_colors = (CREAM, sun, WHITE, rust, "#ffca44")
    for px, py, r in tail_puffs:
        xx, yy = tx + px, ty + py
        d.ellipse((xx - r, oy + yy - r, xx + r, oy + yy + r), tail_colors[stage_idx], EDGE)
    if stage_idx == 4:
        for j in range(3):
            line("#8b421c", tx + j * 3, ty - j * 2, tx + j * 3 + 1, ty - j * 2 - 3)

    def leg(x, foot, far=False):
        y = 59 - lift
        if mode in ("walk", "run", "lift"):
            phase = stride + (math.pi if far else 0) + (2.4 if x > 30 else 0)
            foot += round((6 if mode == "run" else 4) * math.cos(phase))
            y -= round(4 * max(0, math.sin(phase)))
            foot = max(3, foot)
            if mode == "lift":
                foot = x + round(5 * math.sin(phase))
                y += 3
        pts = (x, 40 - lift, x + 9, 40 - lift, foot + 8, y - 3, foot, y - 3)
        poly(SHADE if far else fur, *pts, edge=EDGE)
        if not far:
            line(sun, x + 2, 44 - lift, foot + 2, y - 6, width=2)
            box(CREAM, foot + 1, y - 7, 7, 3)
        poly(HOOF, foot, y - 5, foot + 7, y - 5, foot + 10, y - 2, foot + 10, y, foot - 1, y, edge=DARK)
        box("#986048", foot + 1, y - 4, 4, 1)
        box(DARK, foot + 7, y - 2, 1, 2)

    oy = 0
    if not nap:
        leg(22, 22, True)
        leg(37, 37, True)
        leg(14, 6 + lift // 2)
        leg(43, 50 - lift // 2)
    oy = (10 if nap else 0) + breath - lift
    poly(
        rust,
        10,
        40,
        11,
        31,
        15,
        25,
        21,
        22,
        37,
        22,
        48,
        26,
        52,
        41,
        44,
        49,
        25,
        49,
        17,
        46,
        14,
        48,
        edge=EDGE,
    )
    poly(fur, 12, 39, 13, 31, 17, 26, 23, 23, 36, 23, 44, 29, 40, 44, 28, 46, 18, 42, 14, 45)
    poly(sun, 13, 35, 17, 27, 23, 24, 34, 24, 30, 28, 23, 28, 21, 33, 17, 32)
    line(light, 17, 28, 22, 25, 27, 25, width=2)
    poly(CREAM, 21, 43, 29, 45, 38, 42, 42, 47, 29, 48, 25, 47)
    box(rust, 17, 37, 3, 2)
    box(sun, 20, 34, 3, 2)
    if nap:
        for x in (13, 36, 54):
            poly(HOOF, x, 48, x + 2, 43, x + 8, 43, x + 11, 48, edge=DARK)
    if stage_idx == 3:
        poly("#c53b28", 34, 31, 19, 28, 10, 32, 3, 30, 9, 38, 17, 37, 12, 42, 25, 40, edge=EDGE)
    # Scarf knot, ribbon and swinging brass bell
    poly("#d93e25", 36, 32, 27, 29, 22, 32, 28, 35, 25, 39, 35, 37, 41, 45, 48, 46, 50, 39, edge=EDGE)
    line("#ff7543", 25, 32, 31, 32, 39, 40, width=2)
    line("#941f1b", 31, 35, 39, 43, 45, 44, width=2)
    bell_ox = 43 + round(3 * math.sin(5 * math.pi * t) if mode == "bell" else wave)
    if not nap:
        ox = bell_ox
        poly(
            "#ef9822",
            -1,
            44,
            1,
            44,
            1,
            46,
            3,
            47,
            4,
            51,
            1,
            51,
            0,
            53,
            -1,
            51,
            -4,
            51,
            -3,
            47,
            -1,
            46,
            edge=EDGE,
        )
        box("#ffdc46", -2, 48, 5, 2)
        box(WHITE, -2, 48, 2, 1)
    ox = 51 if not nap else 49
    oy = 45 if nap else 44 + round(math.sin(3 * math.pi * t)) if graze else 31 + breath - lift
    if mode in ("look", "yawn", "heart", "wake"):
        oy -= 3 + round(2 * abs(wave))
    oy += (4, 3, 2, 1, 0)[stage_idx]
    if stage_idx == 1:
        for k in (-1, 1):
            poly(fur, k * 11, -7, k * 23, -20, k * 24, -11, k * 19, -5, edge=EDGE)
            line("#f59071", k * 17, -10, k * 22, -16, width=2)
    # Ears and stage-specific horns
    stage_horns = (
        [],
        [(9, -10), (11, -16), (14, -17), (15, -12)],
        [(9, -11), (15, -14), (17, -19), (19, -15), (18, -11), (14, -8)],
        [(8, -10), (14, -16), (24, -18), (16, -12), (14, -8)],
        [(8, -12), (11, -18), (10, -24), (15, -19), (16, -11)],
    )[stage_idx]
    horn_colors = (TAN, TAN, CREAM, TAN, "#d99429")
    for k in (-1, 1):
        poly(rust, 12 * k, -8, 19 * k, -11, 24 * k, -10, 27 * k, -7, 22 * k, -2, 15 * k, -1, edge=EDGE)
        line(sun, 15 * k, -7, 21 * k, -10, 24 * k, -9, width=2)
        line("#f59071", 17 * k, -5, 22 * k, -7, 24 * k, -7, width=2)
        if stage_horns:
            poly(
                horn_colors[stage_idx],
                *[a for x1, y1 in stage_horns for a in (k * x1, y1)],
                edge=EDGE,
            )
            if stage_idx >= 2:
                line(
                    WHITE,
                    11 * k,
                    -12,
                    (stage_horns[1][0] + 1) * k,
                    stage_horns[1][1] + 1,
                    stage_horns[2][0] * k,
                    stage_horns[2][1] + 2,
                    width=2,
                )
    poly(
        rust,
        -16,
        -6,
        -13,
        -12,
        -6,
        -15,
        6,
        -15,
        13,
        -12,
        17,
        -6,
        17,
        5,
        13,
        11,
        7,
        14,
        -6,
        14,
        -14,
        10,
        -17,
        5,
        edge=EDGE,
    )
    poly(fur, -15, -5, -12, -11, -5, -13, 7, -13, 14, -9, 16, -4, 15, 6, 9, 11, -9, 11, -15, 5)
    poly(sun, -14, -5, -11, -10, 0, -12, 12, -10, 14, -5, 10, -2, 6, -3, 3, 5, -2, 2, -8, -3)
    poly(CREAM, -14, 4, -8, 6, -3, 4, 8, 4, 15, 2, 13, 8, 8, 12, -6, 12, -13, 9)
    poly(
        rust, -10, -12, -6, -17, -1, -18, -2, -20, 5, -18, 10, -14, 8, -10, 3, -7, 0, -9, -5, -8, edge=EDGE
    )
    poly(sun, -8, -12, -4, -16, 2, -17, 7, -14, 5, -12, 0, -14, -4, -11)
    line(light, -5, -15, 0, -17, 4, -16)
    stamp(-2, -10, (".##.##.", "#######", "#######", ".#####.", "..###..", "...#..."), WHITE)
    if stage_idx == 0:
        for x1, y1 in ((-8, -14), (-3, -17), (3, -16), (7, -14)):
            d.ellipse((ox + x1 - 4, oy + y1 - 4, ox + x1 + 4, oy + y1 + 3), CREAM)
    for k in (-1, 1):
        x = 1 + k * 9
        if mode in ("nap", "blanket", "snack") or graze or jump or mode in ("yawn", "heart") or t % 2 >= 1.875:
            line(DARK, x - 2, 1, x, (-1 if jump or mode == "heart" else 2), x + 2, 1, width=2)
        else:
            box(DARK, x - 2, -2, 5, 6)
            box(WHITE, x - 1, -2 if mode == "look" else -1, 2, 2)
            box("#975132", x, 2, 2, 1)
            if mode != "offline" and stage_idx > 1:
                line(EDGE, x + 3 * k, -6, x - 3 * k, -4, width=2)
        box("#f39165", x - 2, 5, 4, 1)
    if outfit in ("程序员眼镜", "学者眼镜") and mode != "scan":
        for x in (-8, 10):
            d.rounded_rectangle((ox + x - 6, oy - 4, ox + x + 6, oy + 4), 2, outline="#202c46", width=2)
            line("#83d1eb", x - 4, -2, x - 2, -2)
        line("#202c46", -2, -1, 4, -1, width=2)
    if outfit == "学士帽":
        poly("#263b67", -14, -14, -9, -25, 9, -25, 14, -14, edge=EDGE)
        box("#f4c95d", -16, -14, 33, 4)
        line("#f4c95d", 8, -22, 14, -12, width=2)
        box("#f4c95d", 12, -13, 4, 4)
    if outfit in ("生日帽", "冬日帽", "财神帽"):
        color = {"生日帽": "#ec657d", "冬日帽": "#268f96", "财神帽": "#c92320"}[outfit]
        if outfit == "财神帽":
            for side in (-1, 1):
                box(EDGE, side * 12 - 4, -17, 9, 4)
                box("#ffca4b", side * 12 - 3, -16, 7, 2)
            poly(color, -10, -12, -8, -22, 8, -22, 10, -12, edge=EDGE)
            box("#ffce54", -2, -20, 5, 5)
        else:
            poly(color, -9, -13, -2, -23, 2, -23, 9, -13, edge=EDGE)
            box(WHITE, -2, -23, 4, 3)
            line("#ffd869", -5, -17, 4, -17, width=2)
        box(EDGE, -10, -14, 21, 4)
        box(WHITE if outfit == "冬日帽" else "#ffd658", -9, -13, 19, 2)
    ox += round(math.sin(5 * math.pi * t)) if graze else 0
    d.rounded_rectangle((ox - 8, oy + 4, ox + 11, oy + 14), 5, CREAM, EDGE)
    box(WHITE, -4, 5, 12, 2)
    for x in (-4, 6):
        box(SHADE, x, 7, 2, 2)
    line(SHADE, -1, 11, 1, 12, 3, 12, 5, 10)
    if mode == "yawn":
        gap = round(4 * math.sin(math.pi * t / 2))
        d.ellipse((ox - 2, oy + 10 - gap, ox + 5, oy + 12 + gap), DARK)
        box("#f59071", 0, 10 + gap, 4, 2)
    if mode == "scan":
        oy += breath
        box(DARK, -11, -3, 24, 6)
        for x in (-8, 10):
            d.ellipse((ox + x - 8, oy - 8, ox + x + 8, oy + 8), "#344156", DARK, 2)
            d.ellipse((ox + x - 5, oy - 5, ox + x + 5, oy + 5), "#57beda", "#adf1ff")
            box(WHITE, x - 3 + breath, -3, 3, 2)
            line("#1474a3", x, 4, x + 3, 2, x + 4, 0)
        oy -= breath
    if graze:
        line("#537321", 4, 11, 9, 14, 15, 11 + breath, width=2)
    # Badge uses a hand-pixelled font at native resolution.
    head_ox, head_oy = ox, oy
    ox = 51 if not nap else 49
    box(EDGE, 14, -4, 13, 10)
    box("#ffcc42", 15, -3, 11, 8)
    box(EDGE, 19, -5, 3, 2)
    digits = ("###.###.###", "#.....#.#.#", "###.###.#.#", "..#.#...#.#", "###.###.###")
    stamp(15, -1, [row[::-1] for row in digits] if facing_left else digits, EDGE)
    ox = oy = 0
    _draw_accessories(im, accessories, mode, t, head_ox, head_oy, bell_ox, nap)
    if jump:
        for x, y in ((8, 35), (32, 14), (73, 16)):
            r = 2 + round(wave)
            line("#e88a16", x - r, y, x + r, y, width=2)
            line("#e88a16", x, y - r, x, y + r, width=2)
            box("#ffe858", x - 1, y - 1, 3, 3)
    if mode == "nap":
        for x, y in ((53, 18), (60, 12), (67, 6)):
            stamp(x, y + breath, ("#####", "...#.", "..#..", ".#...", "#####"), EDGE)
    if mode in ("bell", "offline"):
        oy = breath
        d.rounded_rectangle((25, 2 + oy, 35, 15 + oy), 3, "#ffcb46", EDGE)
        stamp(
            28,
            5,
            (".###.", ".###.", ".###.", "..#..", "..#..", ".....", "..#..")
            if mode == "bell"
            else (".###.", "#...#", "....#", "...#.", "..#..", ".....", "..#.."),
            EDGE,
        )
    if mode == "heart":
        for x, y in ((21, 15), (31, 8), (66, 4)):
            stamp(
                x, y + breath, (".##.##.", "#######", "#######", ".#####.", "..###..", "...#..."), "#ed334b"
            )
            box("#ffc1b2", x + 1, y + breath + 1, 2, 1)
    if mode == "flag":
        line(DARK, 28, 39, 28, 5, width=2)
        box("#ffcf44", 27, 3, 3, 3)
        poly("#ec4230", 27, 6, 17, 5 + breath, 6, 7, 10, 13, 6, 19, 17, 17 + breath, 27, 18, edge=EDGE)
        stamp(14, 8 + breath, ("...#...", "..###..", ".#####.", "...#...", "...#...", "...#..."), WHITE)
        box(HOOF, 25, 34, 7, 5)
    if mode == "coins":
        for i, x in enumerate((7, 19, 29, 68, 74)):
            p = (t + i * 0.37) % 1
            y = 6 + round(49 * p * p)
            w = 1 + round(2 * abs(math.cos(2 * math.pi * p)))
            d.ellipse((x - w, y - 4, x + w, y + 4), "#ffd737", "#a55114")
            box(WHITE, x, y - 2, 1, 4)
    if mode in LABELS:
        draw_props(im, mode, t)
    if mode in PLAYFUL:
        draw_pastime(im, mode, t)
    if mode in ROUTINE_SCENES:
        _draw_routine_props(im, mode, t)
    if mode in TREASURE_SCENES:
        _draw_treasure_props(im, mode, t)
    if outfit == "机械键盘" and mode not in LABELS and mode not in PLAYFUL:
        d.rounded_rectangle((16, 48, 49, 59), 2, "#283446", EDGE)
        for i in range(10):
            for j in range(3):
                x, y = 18 + 3 * i, 49 + j * 3
                d.rectangle(
                    (x, y, x + 1, y + 1), ("#ffa469", "#7ce8cc", "#bbafff")[(i + j + int(t * 5)) % 3]
                )
        d.rectangle((26, 58, 38, 58), WHITE)
    if facing_left:
        im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return im.resize((im.width * scale, im.height * scale), Image.Resampling.NEAREST)


class Pet:
    def __init__(self, root):
        self.root = root
        key = "#FF00FF"
        root.title("小满 · 桌宠预览")
        root.overrideredirect(True)
        root.attributes("-topmost", True, "-transparentcolor", key)
        root.geometry(
            f"260x252+{max(0, root.winfo_screenwidth() - 300)}+{max(0, root.winfo_screenheight() - 330)}"
        )
        self.canvas = tk.Canvas(root, width=260, height=252, bg=key, highlightthickness=0)
        self.canvas.pack()
        self.sprite = self.canvas.create_image(130, 149)
        self.canvas.create_rectangle(5, 4, 255, 49, fill=MILK, outline=INK, width=2, tags="tip")
        self.header = self.canvas.create_text(
            130, 16, font=("Microsoft YaHei UI", 9, "bold"), fill="#905125", tags="tip"
        )
        self.message = self.canvas.create_text(
            130, 34, font=("Microsoft YaHei UI", 9), fill=INK, tags="tip"
        )
        self.menu = tk.Menu(root, tearoff=False)
        for mode, (title, _) in MODES.items():
            self.menu.add_command(label=title, command=lambda m=mode: self.choose(m))
        self.menu.add_separator()
        self.menu.add_command(label="退出小满", command=root.destroy)
        self.canvas.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        self.canvas.bind("<Button-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        root.bind("<Escape>", lambda e: root.destroy())
        self.cache = {}
        self.choose("idle")
        self.canvas.itemconfigure(self.message, text="点我看动作 · 右键选场景或退出")
        self.tick()

    def press(self, e):
        self.origin = e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y()
        self.moved = False

    def drag(self, e):
        a, b, x, y = self.origin
        dx, dy = e.x_root - a, e.y_root - b
        if abs(dx) + abs(dy) > 3:
            self.moved = True
            self.root.geometry(f"+{x + dx}+{y + dy}")

    def release(self, e):
        if not self.moved:
            modes = list(MODES)
            self.choose(modes[(modes.index(self.selected) + 1) % len(modes)])

    def choose(self, mode):
        self.selected = self.mode = mode
        self.frame = 0
        self.canvas.itemconfigure("tip", state="normal")
        self.canvas.itemconfigure(self.header, text="小满  ·  模拟 " + MODES[mode][0])
        self.canvas.itemconfigure(self.message, text=MODES[mode][1])

    def tick(self):
        if self.frame == 32 and self.mode in ("jump", "bell"):
            self.mode = "idle"
        if self.frame == 96 and self.selected not in ("bell", "offline"):
            self.canvas.itemconfigure("tip", state="hidden")
        if self.selected == "idle" and self.frame % 320 == 256:
            self.mode = random.choice(["nap", "idle"])
        if self.selected == "idle" and self.frame % 320 == 0:
            self.mode = "idle"
        key = self.mode, self.frame % 32
        if key not in self.cache:
            im = draw_pet(self.mode, key[1] / 16)
            self.cache[key] = ImageTk.PhotoImage(im, master=self.root)
        self.canvas.itemconfigure(self.sprite, image=self.cache[key])
        self.frame += 1
        self.root.after(63, self.tick)


if __name__ == "__main__":
    window = tk.Tk()
    Pet(window)
    window.mainloop()
