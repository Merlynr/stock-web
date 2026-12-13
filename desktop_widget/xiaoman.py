"""小满 · 桌宠动作原型。仅使用模拟事件，不连接行情服务。需要 Pillow。"""

import math
import random
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

INK = "#512E25"
MILK = "#FFF1CF"
MODES = {
    "idle": ("日常", "我在看盘呢。"),
    "eat": ("持仓走弱", "持仓回落了，我先吃两口草。"),
    "market": ("大盘走弱", "大盘有点弱，慢慢嚼一嚼。"),
    "watch": ("自选走弱", "自选里有股票回落啦。"),
    "jump": ("持仓回暖", "持仓有起色啦！"),
    "bell": ("风险提醒", "持仓触及预设风险线，请查看。"),
    "nap": ("休市", "收工，打个小盹。"),
    "offline": ("连接中断", "行情断开了，等一等。"),
}


GRID = (80, 66)
# Native sprite grid. Draw at one pixel per cell and scale only after compositing.
EDGE, SHADE, RUST = "#56271e", "#89391f", "#b85324"
FUR, SUN, LIGHT = "#df762f", "#fa9c42", "#ffc26b"
CREAM, WHITE, TAN = "#ffe2ac", "#fff6d9", "#d99863"
DARK, HOOF = "#382025", "#694035"


def draw_pet(mode, t, scale=3):
    im = Image.new("RGBA", GRID)
    d = ImageDraw.Draw(im)
    wave = math.sin(math.pi * t)
    nap = mode == "nap"
    graze = mode in ("eat", "market", "watch")
    jump = mode == "jump"
    lift = round(8 * max(0, math.sin(2 * math.pi * t)) ** 0.8) if jump else 0
    breath = round(wave)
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
    # Tail curls over the rump.
    oy = (12 if nap else 0) - lift
    flick = round(3 * wave) + lift
    for col, w in [(EDGE, 5), (FUR, 2)]:
        line(col, 17, 31, 10, 29, 7, 24, 7, 18, 12, 13 + flick, width=w)
    oy += flick
    poly(RUST, 9, 16, 10, 11, 14, 7, 20, 6, 24, 8, 26, 13, 21, 12, 16, 16, 12, 17, edge=EDGE)
    poly(SUN, 11, 14, 13, 10, 17, 8, 21, 8, 23, 10, 17, 10, 14, 14)
    box(LIGHT, 16, 8, 4, 1)
    oy -= flick

    def leg(x, foot, far=False):
        y = 59 - lift
        pts = (x, 40 - lift, x + 9, 40 - lift, foot + 8, y - 3, foot, y - 3)
        poly(SHADE if far else FUR, *pts, edge=EDGE)
        if not far:
            line(SUN, x + 2, 44 - lift, foot + 2, y - 6, width=2)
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
        RUST,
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
    poly(FUR, 12, 39, 13, 31, 17, 26, 23, 23, 36, 23, 44, 29, 40, 44, 28, 46, 18, 42, 14, 45)
    poly(SUN, 13, 35, 17, 27, 23, 24, 34, 24, 30, 28, 23, 28, 21, 33, 17, 32)
    line(LIGHT, 17, 28, 22, 25, 27, 25, width=2)
    poly(CREAM, 21, 43, 29, 45, 38, 42, 42, 47, 29, 48, 25, 47)
    box(RUST, 17, 37, 3, 2)
    box(SUN, 20, 34, 3, 2)
    if nap:
        for x in (13, 36, 54):
            poly(HOOF, x, 48, x + 2, 43, x + 8, 43, x + 11, 48, edge=DARK)
    # Scarf knot, ribbon and swinging brass bell
    poly("#d93e25", 36, 32, 27, 29, 22, 32, 28, 35, 25, 39, 35, 37, 41, 45, 48, 46, 50, 39, edge=EDGE)
    line("#ff7543", 25, 32, 31, 32, 39, 40, width=2)
    line("#941f1b", 31, 35, 39, 43, 45, 44, width=2)
    if not nap:
        ox = 43 + round(3 * math.sin(5 * math.pi * t) if mode == "bell" else wave)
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
    # Ears and ivory horns
    for k in (-1, 1):
        poly(RUST, 12 * k, -8, 19 * k, -11, 24 * k, -10, 27 * k, -7, 22 * k, -2, 15 * k, -1, edge=EDGE)
        line(SUN, 15 * k, -7, 21 * k, -10, 24 * k, -9, width=2)
        line("#f59071", 17 * k, -5, 22 * k, -7, 24 * k, -7, width=2)
        poly(TAN, 7 * k, -12, 12 * k, -16, 13 * k, -21, 16 * k, -18, 17 * k, -13, 14 * k, -8, edge=EDGE)
        poly(WHITE, 10 * k, -12, 14 * k, -18, 15 * k, -15, 14 * k, -12, 12 * k, -11)
    poly(
        RUST,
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
    poly(FUR, -15, -5, -12, -11, -5, -13, 7, -13, 14, -9, 16, -4, 15, 6, 9, 11, -9, 11, -15, 5)
    poly(SUN, -14, -5, -11, -10, 0, -12, 12, -10, 14, -5, 10, -2, 6, -3, 3, 5, -2, 2, -8, -3)
    poly(CREAM, -14, 4, -8, 6, -3, 4, 8, 4, 15, 2, 13, 8, 8, 12, -6, 12, -13, 9)
    poly(
        RUST, -10, -12, -6, -17, -1, -18, -2, -20, 5, -18, 10, -14, 8, -10, 3, -7, 0, -9, -5, -8, edge=EDGE
    )
    poly(SUN, -8, -12, -4, -16, 2, -17, 7, -14, 5, -12, 0, -14, -4, -11)
    line(LIGHT, -5, -15, 0, -17, 4, -16)
    stamp(-2, -10, (".##.##.", "#######", "#######", ".#####.", "..###..", "...#..."), WHITE)
    for k in (-1, 1):
        x = 1 + k * 9
        if nap or graze or jump or t % 2 >= 1.875:
            line(DARK, x - 2, 1, x, (-1 if jump else 2), x + 2, 1, width=2)
        else:
            box(DARK, x - 2, -2, 5, 6)
            box(WHITE, x - 1, -1, 2, 2)
            box("#975132", x, 2, 2, 1)
            if mode != "offline":
                line(EDGE, x + 3 * k, -6, x - 3 * k, -4, width=2)
        box("#f39165", x - 2, 5, 4, 1)
    ox += round(math.sin(5 * math.pi * t)) if graze else 0
    d.rounded_rectangle((ox - 8, oy + 4, ox + 11, oy + 14), 5, CREAM, EDGE)
    box(WHITE, -4, 5, 12, 2)
    for x in (-4, 6):
        box(SHADE, x, 7, 2, 2)
    line(SHADE, -1, 11, 1, 12, 3, 12, 5, 10)
    if graze:
        line("#537321", 4, 11, 9, 14, 15, 11 + breath, width=2)
    # Badge uses a hand-pixelled font at native resolution.
    ox = 51 if not nap else 49
    box(EDGE, 14, -4, 13, 10)
    box("#ffcc42", 15, -3, 11, 8)
    box(EDGE, 19, -5, 3, 2)
    stamp(15, -1, ("###.###.###", "#.....#.#.#", "###.###.#.#", "..#.#...#.#", "###.###.###"), EDGE)
    ox = oy = 0
    if jump:
        for x, y in ((8, 35), (32, 14), (73, 16)):
            r = 2 + round(wave)
            line("#e88a16", x - r, y, x + r, y, width=2)
            line("#e88a16", x, y - r, x, y + r, width=2)
            box("#ffe858", x - 1, y - 1, 3, 3)
    if nap:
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
