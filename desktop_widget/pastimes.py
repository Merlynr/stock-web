"""Quiet idle scenes drawn directly on the native pixel grid."""
import math

from PIL import ImageDraw


def draw_pastime(im, mode, t):
    d = ImageDraw.Draw(im)
    wave = math.sin(math.pi * t)
    bob = round(wave)
    dark, cream, blue = "#563327", "#fff0cb", "#6bcbe5"

    def paw(x, y):
        d.ellipse((x - 3, y - 3, x + 3, y + 3), "#f4a34b", dark)
        d.line((x - 2, y + 2, x + 2, y + 2), "#7a4b36", 2)

    if mode == "sip":
        # Cup lifts toward the muzzle, with a handle and a moving water line.
        y = 43 - round(4 * max(0, wave))
        d.rounded_rectangle((34, y + 1, 44, y + 10), 3, blue, dark)
        d.rounded_rectangle((36, y + 3, 42, y + 7), 2, cream, dark)
        d.rounded_rectangle((22, y - 3, 37, y + 12), 2, "#d9f1ed", dark)
        d.rectangle((24, y + 2 + bob, 35, y + 9), blue)
        d.line((25, y - 1, 25, y + 8), "#ffffff")
        d.line((23, y - 3, 36, y - 3), cream, 2)
        paw(39, y + 9)
    elif mode == "bubbles":
        d.rectangle((12, 48, 21, 59), "#ffd476", dark)
        d.rectangle((14, 46, 19, 49), cream, dark)
        d.line((36, 43 + bob, 25, 29 + bob), dark, 2)
        d.ellipse((18, 21 + bob, 28, 31 + bob), outline=blue, width=2)
        paw(35, 45 + bob)
        for i in range(3):
            p = (t / 2 + i / 3) % 1
            x = round(15 + i * 9 + 3 * math.sin(6 * p))
            y = round(30 - 24 * p)
            r = 2 + i % 2
            d.ellipse((x - r, y - r, x + r, y + r), outline=blue)
            d.point((x - 1, y - r), "#fffdf1")
            d.point((x + r, y), "#f3b6cf")
    elif mode == "ball":
        # Ground contact and a parabolic bounce, with a shadow under the ball.
        p = (t / 2) % 1
        x = round(13 + 19 * (1 - math.cos(2 * math.pi * p)) / 2)
        height = round(12 * 4 * p * (1 - p))
        y = 55 - height
        d.ellipse((x - 5, 60, x + 5, 62), "#b2825b")
        d.ellipse((x - 6, y - 6, x + 6, y + 6), "#ffca68", dark)
        d.arc((x - 5, y - 5, x + 5, y + 5), int(p * 360), int(p * 360) + 150, "#e66b50", 3)
        d.line((x - 3, y - 4, x - 1, y - 5), cream)
        paw(37 - round(3 * max(0, wave)), 51 + bob)
    elif mode == "garden":
        d.polygon([(9, 50), (27, 50), (24, 61), (12, 61)], "#bd7454", dark)
        d.rectangle((8, 48, 28, 51), "#e59d65", dark)
        d.line((18, 48, 18 + bob, 33), "#477841", 2)
        d.ellipse((11, 38, 18, 42), "#6b9f4a", dark)
        d.ellipse((19, 35, 25, 39), "#8ac55f", dark)
        for dx, dy in ((-4, 0), (4, 0), (0, -4), (0, 4)):
            d.ellipse((16 + bob + dx, 28 + dy, 21 + bob + dx, 33 + dy), "#edb2be", dark)
        d.ellipse((17 + bob, 29, 21 + bob, 33), "#ffdc77", dark)
        d.rounded_rectangle((33, 36 + bob, 44, 43 + bob), 2, outline=dark, width=2)
        d.polygon([(28, 39 + bob), (39, 39 + bob), (40, 50 + bob), (30, 51 + bob)], blue, dark)
        d.polygon([(29, 43 + bob), (24, 38 + bob), (22, 40 + bob), (30, 48 + bob)], blue, dark)
        for i in range(3):
            y = 41 + (int(t * 12) + i * 3) % 7
            d.line((23 - i, y, 23 - i, y + 1), blue)
        paw(43, 48 + bob)
