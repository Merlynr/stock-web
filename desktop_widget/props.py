"""Pixel props for the companion scenes. Drawn on the native 80 x 66 grid."""

import math

from PIL import ImageDraw

DARK = "#302536"
RIM = "#55425a"
LIGHT = "#fff9db"
MINT = "#6cf1bc"
PINK = "#ff6686"
GOLD = "#ffcb47"
BLUE = "#68c6fc"


def draw_props(im, mode, t):
    d = ImageDraw.Draw(im)
    f = int(t * 16)
    wave = round(math.sin(t * math.pi * 2))

    def rect(x, y, w, h, c, edge=None):
        d.rectangle((x, y, x + w - 1, y + h - 1), c, edge)

    def line(c, *p, w=1):
        d.line(p, c, width=w)

    def disk(x, y, r, c, edge=None):
        d.ellipse((x - r, y - r, x + r, y + r), c, edge)

    def paw(x, y):
        disk(x, y, 4, "#f99943", DARK)
        rect(x - 3, y, 7, 4, "#79462e", DARK)

    def notes(x, y):
        disk(x, y, 2, PINK)
        line(DARK, x + 1, y, x + 1, y - 7, x + 5, y - 6, w=2)

    if mode in (
        "code",
        "pair",
        "terminal",
        "chart",
        "forum",
        "movie",
        "build",
        "bug",
        "success",
        "server",
        "puzzle",
    ):
        # Keyboard, independent typing paws, and a dark terminal bezel.
        rect(15, 54, 33, 7, "#a3b6c5", DARK)
        for x in range(18, 46, 4):
            rect(x, 56, 3, 2, LIGHT)
        paw(38, 51 + wave)
        paw(46, 51 - wave)
        rect(2, 29, 34, 25, RIM, DARK)
        rect(4, 31, 30, 20, "#142535")
        for j, c in enumerate((PINK, GOLD, MINT)):
            rect(5 + j * 3, 32, 2, 1, c)
        rect(3, 53, 34, 4, "#92a6c2", DARK)
        if mode in ("code", "pair", "bug", "success"):
            for j, c in enumerate((PINK, MINT, BLUE, GOLD, MINT)):
                rect(
                    6 + (j % 3) * 3, 35 + j * 3, (10, 16, 8, 13, 4)[j] + (f // 3 % 6 if j == 4 else 0), 2, c
                )
            if mode == "pair":
                y = 10 + wave
                line(DARK, 10, y + 1, 10, y - 3)
                disk(10, y - 3, 2, PINK)
                rect(2, y, 19, 13, "#eafaff", DARK)
                rect(4, y + 2, 15, 8, DARK)
                for x in (7, 14):
                    rect(x, y + 4, 2, 1 if f % 16 == 0 else 4, MINT)
                rect(7, y + 12, 9, 5, BLUE, DARK)
                line(DARK, 15, y + 15, 22, 25 + wave, 26, 21 + wave, w=2)
            if mode == "bug":
                for j in range(3):
                    disk(26 + j * 2, 26 - (f + j * 3) % 11, 2 + j, "#adb6bf", RIM)
                line(PINK, 18, 37, 28, 47, w=3)
                line(PINK, 28, 37, 18, 47, w=3)
            if mode == "success":
                disk(26, 41, 8, "#1b9160", MINT)
                line(LIGHT, 21, 41, 25, 45, 31, 37, w=2)
                for j in range(5):
                    rect(10 + j * 8, 3 + (f + j * 7) % 13, 2, 3, (GOLD, PINK, BLUE)[j % 3])
        elif mode == "puzzle":
            for x, y in ((18, 36), (11, 42), (25, 42), (8, 47), (14, 47)):
                if y > 36:
                    line(LIGHT, x, y, 18 if y == 42 else 11, y - 6)
                disk(x, y, 2, MINT if f // 6 == x % 5 else GOLD)
        elif mode == "build":
            rect(7, 39, 24, 6, DARK, LIGHT)
            rect(9, 41, 1 + f * 19 // 31, 2, MINT)
            for i in range(3):
                rect(14 + i * 4, 47, 2, 2, GOLD if i == f // 4 % 3 else RIM)
        elif mode == "terminal":
            line(MINT, 7, 36, 11, 39, 7, 42, w=2)
            rect(14, 39, 3 + f % 13, 2, MINT)
            if f % 8 < 5:
                rect(8, 46, 5, 2, LIGHT)
        elif mode == "server":
            for j in range(3):
                rect(6, 35 + j * 5, 26, 4, "#537087", DARK)
                rect(8, 36 + j * 5, 12, 1, BLUE)
                disk(28, 36 + j * 5, 1, MINT if f // 4 % 3 == j else GOLD)
            rect(34, 14 + wave, 36, 5, GOLD, DARK)
            rect(40, 9 + wave, 24, 7, GOLD, DARK)
        elif mode == "forum":
            for j in range(3):
                y = 36 + j * 5 - f // 8
                disk(8, y + 1, 1 + (j % 2), [GOLD, MINT, PINK][j])
                rect(12, y, 12 + j * 3, 1, LIGHT)
                rect(12, y + 2, 9, 1, BLUE)
            rect(31, 35 + f // 3, 2, 5, MINT)
        elif mode == "chart":
            for i in range(8):
                y = 46 - i + round(2 * math.sin(i + f / 5))
                c = PINK if i % 3 else MINT
                line(c, 7 + 3 * i, y - 3, 7 + 3 * i, y + 3)
                rect(6 + 3 * i, y - 1, 3, 3, c)
        else:
            d.polygon([(16, 35), (16, 45), (25, 40)], GOLD)
            rect(6, 48, 1 + f * 25 // 31, 1, PINK)
            rect(37, 48, 12, 13, "#e84737", DARK)
            for i in (39, 43, 47):
                rect(i, 49, 1, 10, LIGHT)
                disk(i, 47 + wave, 2, GOLD)
    elif mode in ("book", "paper", "study", "research"):
        for side in (-1, 1):
            x = 30 + side * 24
            d.polygon([(30, 40), (x, 35), (x, 56), (30, 61)], LIGHT, DARK)
            for j in range(4):
                line(RIM, 30 + side * 3, 45 + j * 4, x - side * 3, 41 + j * 4)
        if mode == "paper":
            rect(9, 39, 14, 3, DARK)
            rect(10, 44, 10, 7, BLUE, RIM)
        elif mode == "study":
            for j in range(3):
                rect(10, 39 + 5 * j, 4, 4, LIGHT, RIM)
                if f >= j * 10:
                    line("#289564", 10, 40 + j * 5, 12, 42 + j * 5, 15, 38 + j * 5)
            line(GOLD, 33, 51 + wave, 42, 36 + wave, w=3)
        elif mode == "research":
            disk(19, 46 + wave, 7, BLUE, DARK)
            line(DARK, 24, 51 + wave, 30, 57 + wave, w=3)
            line(LIGHT, 15, 45 + wave, 18, 42 + wave, w=2)
        else:
            x = 30 + round(math.cos(math.pi * t) * 18)
            d.polygon([(30, 41), (x, 35), (x, 54), (30, 60)], "#f3c489", RIM)
        paw(7, 51 + wave)
        paw(54, 51 - wave)
    elif mode == "coffee":
        rect(31, 42, 11, 10, LIGHT, DARK)
        rect(33, 44, 7, 6, "#cc803c")
        rect(16, 39, 19, 17, LIGHT, DARK)
        rect(18, 40, 15, 3, "#80402d")
        for i in range(3):
            x = 20 + i * 5
            line(LIGHT, x, 37, x + wave * 2, 33, x, 28 + wave, w=2)
        disk(25, 49, 3, "#975125")
        paw(38, 52)
    elif mode in ("game", "chat"):
        if mode == "chat":
            rect(20, 30, 17, 29, RIM, DARK)
            rect(22, 33, 13, 21, "#e3f5ff")
            for i in range(3):
                rect(23 + i % 2 * 3, 36 + i * 6 - wave, 8, 4, BLUE if i % 2 else "#49c878")
            disk(28, 56, 1, LIGHT)
            paw(18, 52)
            paw(39, 49 + wave)
        else:
            rect(12, 43, 32, 11, DARK)
            for x in (13, 43):
                disk(x, 50, 8, RIM, DARK)
            line(LIGHT, 9, 48, 17, 48, w=2)
            line(LIGHT, 13, 44, 13, 52, w=2)
            disk(42, 46, 2, PINK)
            disk(46, 49, 2, GOLD)
            paw(10, 54 - wave)
            paw(46, 54 + wave)
    elif mode == "music":
        d.arc((32, 7 + wave, 70, 45 + wave), 180, 360, DARK, 4)
        for x in (34, 68):
            rect(x - 4, 24 + wave, 9, 15, RIM, DARK)
            rect(x - 2, 27 + wave, 4, 8, BLUE)
        notes(10, 33 + wave)
        notes(29, 12 - wave)
    elif mode == "commit":
        y = 40 - round(26 * (t / 2) ** 2)
        rect(9, y, 24, 17, "#cc7844", DARK)
        rect(8, y - 2, 26, 6, GOLD, DARK)
        rect(19, y, 4, 8, LIGHT)
        for x in (14, 27):
            line(GOLD, x, y + 18, x, y + 21 + wave, w=2)
    elif mode == "think":
        for i in range(3):
            disk(22 + i * 5, 10 - i * 2 + round(math.sin(t * 6 + i)), 2, DARK)
        paw(45, 45 + wave)
