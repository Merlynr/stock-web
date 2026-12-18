"""Design-only pixel shapes, based on stock-web ca16e71.

These functions render prototype assets and do not update application state.
"""
import math
from pathlib import Path
import sys
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "desktop_widget"))
from xiaoman import (
    GRID, EDGE, SHADE, RUST, FUR, SUN, LIGHT, CREAM, WHITE, TAN, DARK, HOOF,
    LABELS, PLAYFUL, draw_props, draw_pastime,
)

def demo(stage,mode, t, scale=3, facing_left=False, outfit="原装"):
    FUR,SUN,LIGHT,RUST=[("#ef9857","#ffc481","#ffe8a1","#ca672f"),("#e9854b","#ffb264","#ffdb99","#c46729"),("#df762f","#fa9c42","#ffc26b","#b85324"),("#d4602d","#fa8f3b","#ffca70","#9c3927"),("#d58423","#f8af36","#ffde82","#a75422"),("#c96e34","#ef964c","#ffc673","#9b432a"),("#cb8256","#f1aa68","#ffdda2","#a85937"),("#b9502c","#e48342","#ffbd77","#843925"),("#dc7621","#ffae2d","#ffda7a","#99401b"),("#455683","#6277a1","#a0b7de","#322e57")][stage]
    im = Image.new("RGBA", GRID)
    d = ImageDraw.Draw(im)
    wave = math.sin(math.pi * t)
    nap = mode in ("nap", "rest")
    graze = mode in ("eat", "market", "watch")
    jump = mode in ("jump", "coins")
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
    # Tail curls over the rump.
    oy = (12 if nap else 0) - lift
    flick = round(3 * wave) + lift
    tx=10+round(wave*2)
    ty=([26,22,16,11,12,11,14,13,12,13][stage])+flick
    for col,w in [(EDGE,5),(FUR,2)]:
        line(col,19,34,8,29,6,ty+4,tx,ty,width=w)
    for px,py,r in [[(0,0,5)],[(0,0,4),(4,-2,3)],[(0,0,4),(4,-2,3)],[(0,0,3),(4,-2,4),(9,-3,3)],[(0,0,3),(4,-3,3),(8,-5,2)],[(0,0,4),(6,-2,5)],[(0,0,4),(4,-4,4),(9,0,4)],[(0,0,5),(4,-3,5),(10,-4,4)],[(0,0,5),(5,-3,5),(10,-4,3)],[(0,0,4),(4,-4,4)]][stage]:
        xx=tx+px;yy=ty+py
        d.ellipse((xx-r,oy+yy-r,xx+r,oy+yy+r),[CREAM,SUN,WHITE,RUST,"#ffca44","#419786",WHITE,"#81362a","#ffb926","#8c99df"][stage],EDGE)
    if stage==4:
        for j in range(3):line("#8b421c",tx+j*3,ty-j*2,tx+j*3+1,ty-j*2-3)
    if stage==9:
        stamp(tx+2,ty-7,("...#...","..###..","#######","..###..",".##.##."),"#ffe798")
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
    if stage in (5,6,9):
        for xx,yy in [(17,30),(24,27),(28,40),(14,37)]:
            stamp(xx,yy,(".#.","###",".#."),["#35776a","#fffcec","#ffe978"][(5,6,9).index(stage)])
    if stage==7:
        poly("#833728",16,28,18,19,24,22,26,14,31,20,39,15,43,27,36,39,23,37,edge=EDGE)
        line("#d26c30",19,25,24,28,27,21,31,25,width=2)
    if stage in (3,8,9):
        poly("#c53b28" if stage!=9 else "#36387b",34,31,19,28,10,32,3,30,9,38,17,37,12,42,25,40,edge=EDGE)
        if stage>=8:
            line("#ffcd60",8,35,19,33,24,34,width=2)
            line("#ffcd60",17,38,24,36)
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
    if mode in ("look", "yawn", "heart"):
        oy -= 3 + round(2 * abs(wave))
    oy += [4,3,2,1,0,0,0,-1,-1,-1][stage]
    if stage==1:
        for k in (-1,1):
            poly(FUR,k*11,-7,k*23,-20,k*24,-11,k*19,-5,edge=EDGE)
            line("#f59071",k*17,-10,k*22,-16,width=2)
    # Ears and ivory horns
    for k in (-1, 1):
        poly(RUST, 12 * k, -8, 19 * k, -11, 24 * k, -10, 27 * k, -7, 22 * k, -2, 15 * k, -1, edge=EDGE)
        line(SUN, 15 * k, -7, 21 * k, -10, 24 * k, -9, width=2)
        line("#f59071", 17 * k, -5, 22 * k, -7, 24 * k, -7, width=2)
        horns=[
        [],
        [(9,-10),(11,-16),(14,-17),(15,-12)],
        [(9,-11),(15,-14),(17,-19),(19,-15),(18,-11),(14,-8)],
        [(8,-10),(14,-16),(24,-18),(16,-12),(14,-8)],
        [(8,-12),(11,-18),(10,-24),(15,-19),(16,-11)],
        [(8,-11),(13,-16),(15,-24),(19,-19),(18,-13),(14,-7)],
        [(8,-11),(14,-19),(20,-21),(24,-17),(24,-11),(19,-9),(17,-13),(20,-15),(21,-13),(21,-17),(17,-17),(14,-8)],
        [(7,-11),(14,-16),(23,-16),(27,-21),(27,-14),(22,-10),(14,-8)],
        [(7,-10),(16,-17),(21,-24),(22,-16),(19,-10),(14,-6)],
        [(7,-12),(13,-17),(15,-23),(16,-18),(23,-24),(21,-15),(16,-9),(12,-7)]][stage]
        if horns:
            poly([TAN,TAN,CREAM,TAN,'#d99429','#4b958a','#afcee6','#7c4639','#ffb42c','#aacaf0'][stage],*[a for x1,y1 in horns for a in (k*x1,y1)],edge=EDGE)
            if stage in (2,3,4,5,7,8,9):
                line(WHITE,11*k,-12,(horns[1][0]+1)*k,horns[1][1]+1,horns[2][0]*k,horns[2][1]+2,width=2)
            if stage==6:line(WHITE,13*k,-14,16*k,-18,20*k,-19,22*k,-17)
            if stage in (7,8,9):line('#ffde73',13*k,-14,16*k,-10,width=2)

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
    if stage==0:
        for x1,y1 in [(-8,-14),(-3,-17),(3,-16),(7,-14)]:
            d.ellipse((ox+x1-4,oy+y1-4,ox+x1+4,oy+y1+3),CREAM)
    for k in (-1, 1):
        x = 1 + k * 9
        if mode == "nap" or graze or jump or mode in ("yawn", "heart") or t % 2 >= 1.875:
            line(DARK, x - 2, 1, x, (-1 if jump or mode == "heart" else 2), x + 2, 1, width=2)
        else:
            box(DARK, x - 2, -2, 5, 6)
            box(WHITE, x - 1, -2 if mode == "look" else -1, 2, 2)
            box("#975132", x, 2, 2, 1)
            if mode != "offline" and stage>1:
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
    ox = 51 if not nap else 49
    box(EDGE, 14, -4, 13, 10)
    box("#ffcc42", 15, -3, 11, 8)
    box(EDGE, 19, -5, 3, 2)
    digits = ("###.###.###", "#.....#.#.#", "###.###.#.#", "..#.#...#.#", "###.###.###")
    stamp(15, -1, [row[::-1] for row in digits] if facing_left else digits, EDGE)
    ox = oy = 0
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


def creature(z,second,mode, t, scale=3, facing_left=False, outfit="原装"):
    stage=[2,8,3,2,9,5,7,6,3,4,2,2][z]
    FUR,SUN,LIGHT,RUST=[
     ("#9794a8","#c3bed1","#fff3e6","#706576"),("#ac532c","#e88439","#ffc577","#853c27"),("#ed8e1a","#ffb836","#ffe391","#a64b24"),("#efe0ce","#fff6e8","#ffffff","#c28571"),("#385b8b","#5397b5","#8de9e7","#203259"),("#388e7d","#65bb8d","#b3e99b","#105553"),("#b65230","#df7b3f","#ffce76","#7d3326"),("#edd5b0","#fff1d5","#fffef0","#b77c51"),("#b96736","#f09b55","#ffc67b","#883e28"),("#eb8e2f","#ffca52","#ffeb92","#ab3825"),("#bb6a31","#e69f4f","#ffdb84","#793622"),("#ee9680","#ffbba3","#ffe2b2","#b75a57")][z]
    def patch(cx,cy,r,c,outline="#56271e"):
        d.ellipse((cx-r,cy-r,cx+r,cy+r),c,outline)
    im = Image.new("RGBA", GRID)
    d = ImageDraw.Draw(im)
    wave = math.sin(math.pi * t)
    nap = mode in ("nap", "rest")
    graze = mode in ("eat", "market", "watch")
    jump = mode in ("jump", "coins")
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
    # Tail curls over the rump.
    oy = (12 if nap else 0) - lift
    flick = round(3 * wave) + lift
    def stroke(path,c,w=2):
        d.line([(x,y+oy) for x,y in path],EDGE,w+2,joint="curve")
        d.line([(x,y+oy) for x,y in path],c,w,joint="curve")
    ty=12+flick
    if z in (0,8,11,10,5):
        path={0:[(19,33),(5,28),(4,ty+6),(9,ty),(19,ty-3)],8:[(17,32),(5,25),(4,ty),(10,ty-4),(19,ty-3),(21,ty+3),(16,ty+7),(11,ty+5),(12,ty+2)],11:[(18,32),(6,26),(5,ty+5),(11,ty),(17,ty+5),(13,ty+9),(9,ty+6)],10:[(18,32),(6,23),(7,ty+4),(13,ty),(21,ty+4),(18,ty+9)],5:[(16,34),(6,29),(6,ty+7),(16,ty+4),(18,ty-2),(13,ty-5),(9,ty-3)]}[z]
        stroke(path,[2,0,0,0,0,0,0,0,3,0,6,1][z] and (SUN if z!=0 else "#ffbaa7") or FUR,[2,0,0,0,0,5,0,0,4,0,7,2][z])
        if z==10:patch(18,oy+ty+9,3,WHITE)
    elif z in (3,7):
        for xx,yy in [(12,23),(8,27),(15,29),(11,28)]:patch(xx,oy+yy+flick//2,5,WHITE)
    elif z in (6,9):
        for k,col in enumerate((["#144655","#278283","#47ad8c"] if z==9 else ["#562321","#76292b","#a24325"])):
            v=ty+k*5
            poly(col,23,35,12,v+5,3,v+9,5,v,11,v-3,17,v-2,edge=EDGE)
    else:
        stroke([(18,34),(5,23),(7,ty+3),(17,ty)],SUN,5)
        if z==2:
            for xx,yy in [(6,22),(8,ty+3),(15,ty)]:patch(xx,yy+oy,3,DARK)
        else:
            poly("#ffe372" if z==1 else "#5ae1dc",9,ty,15,ty-6,23,ty-6,21,ty+1,15,ty+4,edge=EDGE)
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
    if z==2:
        for x1 in (16,22,28):poly(DARK,x1,27,x1+4,24,x1+2,36,edge=EDGE)
    if z==7:
        for xx,yy in [(17,28),(21,22),(26,24),(30,20),(36,22),(16,35),(23,38)]:patch(xx,yy+oy,5,WHITE,"#ac7846")
    if z in (1,10,11):
        patch(21,32+oy,7,CREAM if z==10 else RUST,None)
        patch(13,39+oy,3,WHITE if z!=1 else RUST,None)
    if z in (4,5):
        for xx in [14,21,28]:
            for yy in [29,36]:line(LIGHT,xx,yy,xx+2,yy+2,xx+5,yy,width=2)
        if z==4:
            for xx in [15,21,27,33]:poly("#49cfcb",xx,27,xx-3,17,xx+6,23,edge=EDGE)
    if z==6:
        for xx in (18,24,30):
            poly("#702d28",xx,28,xx-9,20,xx-1,20,xx-6,13,xx+7,20,xx+7,29,edge=EDGE)
    if second:
        if z in (4,6,2):
            for k in range(3):
                y=10+7*k+breath
                poly(["#efefe9","#cbe7ee","#99c4d5"][k] if z!=2 else ["#45283a","#e8831f","#612c25"][k],36,31,21,y+3,6,y-4,10,y+5,17,y+10,27,y+13,edge=EDGE)
                line("#ffaa35",13,y+3,25,y+9,width=2)
        if z in (0,11,9,5,10):
            for jj in range(5):
                xx=11+jj*5
                yy=12+abs(jj-2)*3
                col=("#ffc038" if z in (0,11,9) else "#5997b2" if z==5 else WHITE)
                poly(col,xx,30,xx-7,yy+2,xx-3,yy-5,xx+4,yy+3,xx+5,29,edge=EDGE)
                line("#ce732d",xx,yy,xx+2,yy+9,width=1)
        if z==8:
            line("#733816",18,22,23,10,34,6,width=2)
            for xx,yy in [(21,12),(29,7),(35,10)]:patch(xx,yy+oy,3,"#ff99b3")
        poly("#2c4778",38,31,21,29,8,36,16,36,11,44,27,40,edge=EDGE)
        line("#ffd161",14,39,22,36,32,35,width=2)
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
    if mode in ("look", "yawn", "heart"):
        oy -= 3 + round(2 * abs(wave))
    oy=max(26,oy)
    for k in (-1,1):
        if z in (0,2,8):
            r=8 if z==0 else 6
            patch(ox+k*17,oy-12,r,FUR)
            patch(ox+k*17,oy-12,r-3,"#ffad9f" if z!=2 else DARK,None)
        if z==3:
            poly(WHITE,8*k,-11,12*k,-24,17*k,-25,19*k,-22,15*k,-10,edge=EDGE)
            line("#ef9496",15*k,-21,13*k,-13,width=3)
        if z==4:
            line("#ffc049",10*k,-12,14*k,-19,14*k,-24,width=3)
            line("#ffd871",13*k,-16,22*k,-22,22*k,-25,width=2)
        if second and z in (1,7):
            poly("#ffcb40",6*k,-13,8*k,-25,11*k,-21,13*k,-12,edge=EDGE)
    if second and z==3:
        line("#388667",-16,-14,-7,-22,8,-21,14,-16,width=2)
        for xx in (-10,-5,2,7):patch(ox+xx,oy-21,2,"#ffcd44")
    # Ears and ivory horns
    for k in (-1, 1):
        poly(RUST, 12 * k, -8, 19 * k, -11, 24 * k, -10, 27 * k, -7, 22 * k, -2, 15 * k, -1, edge=EDGE)
        line(SUN, 15 * k, -7, 21 * k, -10, 24 * k, -9, width=2)
        line("#f59071", 17 * k, -5, 22 * k, -7, 24 * k, -7, width=2)
        horns=[
        [],
        [(9,-10),(11,-16),(14,-17),(15,-12)],
        [(9,-11),(15,-14),(17,-19),(19,-15),(18,-11),(14,-8)],
        [(8,-10),(14,-16),(24,-18),(16,-12),(14,-8)],
        [(8,-12),(11,-18),(10,-24),(15,-19),(16,-11)],
        [(8,-11),(13,-16),(15,-24),(19,-19),(18,-13),(14,-7)],
        [(8,-11),(14,-19),(20,-21),(24,-17),(24,-11),(19,-9),(17,-13),(20,-15),(21,-13),(21,-17),(17,-17),(14,-8)],
        [(7,-11),(14,-16),(23,-16),(27,-21),(27,-14),(22,-10),(14,-8)],
        [(7,-10),(16,-17),(21,-24),(22,-16),(19,-10),(14,-6)],
        [(7,-12),(13,-17),(15,-23),(16,-18),(23,-24),(21,-15),(16,-9),(12,-7)]][stage]
        if horns and z not in (3,0,2,8):
            poly([TAN,TAN,CREAM,TAN,'#d99429','#4b958a','#afcee6','#7c4639','#ffb42c','#aacaf0'][stage],*[a for x1,y1 in horns for a in (k*x1,y1)],edge=EDGE)
            if stage in (2,3,4,5,7,8,9):
                line(WHITE,11*k,-12,(horns[1][0]+1)*k,horns[1][1]+1,horns[2][0]*k,horns[2][1]+2,width=2)
            if stage==6:line(WHITE,13*k,-14,16*k,-18,20*k,-19,22*k,-17)
            if stage in (7,8,9):line('#ffde73',13*k,-14,16*k,-10,width=2)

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
    if z==9:
        for k in (-1,0,1):
            patch(ox+k*5,oy-19-2*(k==0),4,"#ef3226")
    if z==2:
        for yy in (-15,-12):box(DARK,-5,yy,11,2)
        box(DARK,0,-16,2,9)
    if z in (10,11):
        for k in (-1,1):
            if z==10:poly("#6f372b",11*k,-11,18*k,-12,23*k,-6,23*k,6,18*k,9,15*k,2,edge=EDGE)
            else:poly("#ffac99",9*k,-11,15*k,-19,22*k,-15,18*k,-6,edge=EDGE)
    if z in (0,8,3):
        for k in (-1,1):
            patch(ox+14*k,oy+4,3,"#ff9c8c",None)
            poly(TAN,7*k,-12,11*k,-18,12*k,-12,edge=EDGE)
    if z==7:
        for u in (-1,1):
            patch(ox+u*16,oy-13,7,"#efd1a2")
            patch(ox+u*16,oy-13,4,"#af7648")
            patch(ox+u*16,oy-13,2,WHITE,None)
    if second:
        stamp(-3,-12,("...#...","..###..","#######","..###..",".##.##."),"#fff28b")
    for k in (-1, 1):
        x = 1 + k * 9
        if mode == "nap" or graze or jump or mode in ("yawn", "heart") or t % 2 >= 1.875:
            line(DARK, x - 2, 1, x, (-1 if jump or mode == "heart" else 2), x + 2, 1, width=2)
        else:
            box(DARK, x - 2, -2, 5, 6)
            box(WHITE, x - 1, -2 if mode == "look" else -1, 2, 2)
            box("#975132", x, 2, 2, 1)
            if mode != "offline" and stage>1:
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
    d.rounded_rectangle((ox - 8, oy + 4, ox + 11, oy + 14), 5, "#ff93a0" if z==11 else CREAM, EDGE)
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
    ox = 51 if not nap else 49
    box(EDGE, 14, -4, 13, 10)
    box("#ffcc42", 15, -3, 11, 8)
    box(EDGE, 19, -5, 3, 2)
    digits = ("###.###.###", "#.....#.#.#", "###.###.#.#", "..#.#...#.#", "###.###.###")
    stamp(15, -1, [row[::-1] for row in digits] if facing_left else digits, EDGE)
    ox = oy = 0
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


def sprite(s,m,t=0,scale=1):
 a=demo(s,m,t,1)
 if s<5:
  w,h=[(56,47),(60,50),(65,54),(71,59),(76,63)][s]
  small=a.resize((w,h),Image.Resampling.NEAREST)
  a=Image.new('RGBA',(80,66));a.paste(small,((80-w)//2,66-h))
 return a.resize((80*scale,66*scale),Image.Resampling.NEAREST)


def paint(s,m='idle',t=0):
 if s<5:return sprite(s,m,t)
 return creature((s-5)%12,int(s>=17),m,t,1)
