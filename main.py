#!/usr/bin/env python3
"""World's Worst Alarm Clock: Wake the Cat.

A tiny stdlib-only rasterizer draws one caption-free funny picture:
a frazzled twin-bell alarm clock, megaphone in hand, coffee spilled,
sweating through sunrise, failing completely to wake a huge orange
cat who is sprawled belly-up, drooling, paws limp in the air.

Output: /output/entry.png (1024x1024), or argv[1] if given.
"""
import math
import os
import struct
import sys
import zlib

W = H = 1024
SS = 2  # supersampling factor for anti-aliasing
CW, CH = W * SS, H * SS

# palette
INK = (43, 32, 54)
NAVY = (38, 42, 82)
NAVY2 = (74, 62, 122)
PEACH = (247, 178, 103)
CREAM = (255, 243, 214)
CAT = (245, 140, 44)
CAT_D = (214, 102, 26)
CAT_L = (255, 176, 92)
BELLY = (255, 226, 178)
PINK = (244, 130, 145)
RED = (216, 64, 64)
RED_D = (172, 42, 52)
TEAL = (46, 160, 160)
GOLD = (250, 195, 66)
GOLD_D = (222, 152, 36)
BROWN = (110, 72, 44)
WHITE = (255, 255, 255)


class Canvas:
    def __init__(self):
        self.px = bytearray(CW * CH * 3)

    def blend(self, x, y, color, a=1.0):
        if 0 <= x < CW and 0 <= y < CH:
            i = (y * CW + x) * 3
            if a >= 1.0:
                self.px[i], self.px[i + 1], self.px[i + 2] = color
            else:
                ia = 1.0 - a
                self.px[i] = int(color[0] * a + self.px[i] * ia)
                self.px[i + 1] = int(color[1] * a + self.px[i + 1] * ia)
                self.px[i + 2] = int(color[2] * a + self.px[i + 2] * ia)

    def span(self, y, x0, x1, color, a=1.0):
        """Fill one horizontal run (canvas coords)."""
        if y < 0 or y >= CH:
            return
        x0 = max(0, x0)
        x1 = min(CW - 1, x1)
        if x1 < x0:
            return
        i0 = (y * CW + x0) * 3
        i1 = (y * CW + x1 + 1) * 3
        if a >= 1.0:
            self.px[i0:i1] = bytes(color) * (x1 - x0 + 1)
        else:
            ia = 1.0 - a
            px = self.px
            for i in range(i0, i1, 3):
                px[i] = int(color[0] * a + px[i] * ia)
                px[i + 1] = int(color[1] * a + px[i + 1] * ia)
                px[i + 2] = int(color[2] * a + px[i + 2] * ia)

    # ---- primitives (coords in final-image space) ----
    def ellipse(self, cx, cy, rx, ry, color, rot=0.0, a=1.0):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        cr, sr = math.cos(rot), math.sin(rot)
        # conic in dx for each row: A dx^2 + B dx + C <= 0
        irx2, iry2 = 1.0 / (rx * rx), 1.0 / (ry * ry)
        A = cr * cr * irx2 + sr * sr * iry2
        bcoef = 2.0 * cr * sr * (irx2 - iry2)
        ccoef = sr * sr * irx2 + cr * cr * iry2
        ext = math.sqrt((rx * sr) ** 2 + (ry * cr) ** 2) + 1
        for y in range(max(0, int(cy - ext)), min(CH, int(cy + ext) + 1)):
            dy = y - cy
            B = bcoef * dy
            C = ccoef * dy * dy - 1.0
            disc = B * B - 4 * A * C
            if disc < 0:
                continue
            sq = math.sqrt(disc)
            self.span(y, int(cx + (-B - sq) / (2 * A)),
                      int(cx + (-B + sq) / (2 * A)), color, a)

    def circle(self, cx, cy, r, color, a=1.0):
        self.ellipse(cx, cy, r, r, color, 0.0, a)

    def ring(self, cx, cy, r, wdt, color, a=1.0, a0=0.0, a1=math.tau):
        steps = max(24, int(r * abs(a1 - a0) * 1.5))
        for i in range(steps + 1):
            t = a0 + (a1 - a0) * i / steps
            self.circle(cx + r * math.cos(t), cy + r * math.sin(t),
                        wdt / 2, color, a)

    def polygon(self, pts, color, a=1.0):
        pts = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys)), int(max(ys))
        n = len(pts)
        for y in range(max(0, y0), min(CH, y1 + 1)):
            nodes = []
            for i in range(n):
                x1, yy1 = pts[i]
                x2, yy2 = pts[(i + 1) % n]
                if (yy1 <= y < yy2) or (yy2 <= y < yy1):
                    nodes.append(x1 + (y - yy1) / (yy2 - yy1) * (x2 - x1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(y, int(nodes[i]), int(nodes[i + 1]), color, a)

    def capsule(self, x1, y1, x2, y2, wdt, color, a=1.0):
        dx, dy = x2 - x1, y2 - y1
        dist = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / dist * wdt / 2, dx / dist * wdt / 2
        self.polygon([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny),
                      (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)], color, a)
        self.circle(x1, y1, wdt / 2, color, a)
        self.circle(x2, y2, wdt / 2, color, a)

    def bezier(self, pts, wdt, color, a=1.0):
        """Thick stroke through a cubic (4 pts) or quadratic (3 pts)."""
        steps = 90
        prev = None
        for i in range(steps + 1):
            t = i / steps
            if len(pts) == 3:
                (ax, ay), (bx, by), (cx, cy) = pts
                mt = 1 - t
                x = mt * mt * ax + 2 * mt * t * bx + t * t * cx
                y = mt * mt * ay + 2 * mt * t * by + t * t * cy
            else:
                (ax, ay), (bx, by), (cx, cy), (dx, dy) = pts
                mt = 1 - t
                x = (mt ** 3 * ax + 3 * mt * mt * t * bx +
                     3 * mt * t * t * cx + t ** 3 * dx)
                y = (mt ** 3 * ay + 3 * mt * mt * t * by +
                     3 * mt * t * t * cy + t ** 3 * dy)
            if prev:
                self.capsule(prev[0], prev[1], x, y, wdt, color, a)
            prev = (x, y)

    def outlined_ellipse(self, cx, cy, rx, ry, color, rot=0.0, ow=7):
        self.ellipse(cx, cy, rx + ow, ry + ow, INK, rot)
        self.ellipse(cx, cy, rx, ry, color, rot)

    def outlined_capsule(self, x1, y1, x2, y2, wdt, color, ow=6):
        self.capsule(x1, y1, x2, y2, wdt + ow * 2, INK)
        self.capsule(x1, y1, x2, y2, wdt, color)

    def outlined_polygon(self, pts, color, ow=7):
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        big = []
        for x, y in pts:
            dx, dy = x - cx, y - cy
            d = math.hypot(dx, dy) or 1
            big.append((x + dx / d * ow, y + dy / d * ow))
        self.polygon(big, INK)
        self.polygon(pts, color)

    def rrect(self, cx, cy, w, h, r, color, rot=0.0, a=1.0):
        cr, sr = math.cos(rot), math.sin(rot)

        def tr(x, y):
            return (cx + x * cr - y * sr, cy + x * sr + y * cr)
        hw, hh = w / 2, h / 2
        self.polygon([tr(-hw + r, -hh), tr(hw - r, -hh), tr(hw, -hh + r),
                      tr(hw, hh - r), tr(hw - r, hh), tr(-hw + r, hh),
                      tr(-hw, hh - r), tr(-hw, -hh + r)], color, a)
        for sx in (-1, 1):
            for sy in (-1, 1):
                px, py = tr(sx * (hw - r), sy * (hh - r))
                self.circle(px, py, r, color, a)


def lerp(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def draw(c):
    # ---------- background: night giving up to sunrise ----------
    for y in range(H):
        t = y / H
        if t < 0.62:
            col = lerp(NAVY, NAVY2, t / 0.62)
        else:
            col = lerp(NAVY2, PEACH, (t - 0.62) / 0.38)
        for yy in range(y * SS, (y + 1) * SS):
            row = yy * CW * 3
            c.px[row:row + CW * 3] = bytes(col) * CW

    # stars fading on the left
    stars = [(70, 80, 5), (180, 50, 4), (300, 110, 5), (120, 210, 4),
             (420, 60, 4), (540, 130, 3), (60, 330, 4), (250, 260, 3),
             (650, 70, 3), (380, 190, 3)]
    for i, (x, y, r) in enumerate(stars):
        c.circle(x, y, r, (255, 240, 190), 0.85 - i * 0.05)
        c.capsule(x - r * 2.4, y, x + r * 2.4, y, 3, (255, 240, 190), 0.5)
        c.capsule(x, y - r * 2.4, x, y + r * 2.4, 3, (255, 240, 190), 0.5)

    # crescent moon, top-left, also yawning off duty
    c.circle(140, 140, 62, (250, 230, 170))
    c.circle(172, 122, 54, lerp(NAVY, NAVY2, 0.22))
    c.bezier([(96, 150), (108, 160), (122, 150)], 6, INK, 0.75)  # closed eye

    # sunrise window, top-right: the sun is already up. The cat is not.
    c.rrect(838, 196, 300, 320, 26, INK)
    c.rrect(838, 196, 278, 298, 18, (255, 205, 130))
    c.circle(838, 284, 64, (255, 166, 66))          # sun
    c.polygon([(702, 338), (974, 338), (974, 352), (702, 352)],
              (255, 205, 130))                        # horizon cut
    for ang in (-2.6, -2.0, -1.57, -1.1, -0.5):     # rays
        c.capsule(838 + 80 * math.cos(ang), 284 + 80 * math.sin(ang),
                  838 + 106 * math.cos(ang), 284 + 106 * math.sin(ang),
                  11, (255, 166, 66))
    c.capsule(838, 52, 838, 340, 12, INK)           # window cross
    c.capsule(704, 196, 972, 196, 12, INK)
    # bird silhouettes outside, chirping away
    for bx, by, s in [(754, 120, 28), (918, 98, 22)]:
        c.bezier([(bx - s, by), (bx - s * 0.4, by - s * 0.7), (bx, by)],
                 7, INK)
        c.bezier([(bx, by), (bx + s * 0.4, by - s * 0.7), (bx + s, by)],
                 6, INK)

    # ---------- floor + rug ----------
    c.polygon([(0, 806), (1024, 806), (1024, 1024), (0, 1024)],
              (92, 64, 96))
    c.capsule(0, 806, 1024, 806, 8, INK)
    c.ellipse(560, 908, 470, 96, INK)
    c.ellipse(560, 902, 462, 90, (66, 150, 150))
    c.ellipse(560, 902, 380, 66, (84, 172, 168))
    c.ellipse(560, 902, 290, 44, (66, 150, 150))

    # soft shadows
    c.ellipse(680, 888, 330, 46, (40, 26, 60), a=0.35)
    c.ellipse(228, 884, 150, 32, (40, 26, 60), a=0.35)

    # ================= THE CAT (huge, belly-up, gone) =================
    # body: one enormous orange mound
    c.outlined_ellipse(696, 716, 308, 194, CAT, rot=-0.05, ow=8)
    # back stripes peeking at the edges
    for sx, sy, rot in [(905, 610, 0.7), (945, 680, 0.9), (420, 640, -0.8)]:
        c.ellipse(sx, sy, 44, 17, CAT_D, rot=rot)
    # belly
    c.ellipse(712, 736, 196, 126, BELLY, rot=-0.05)
    # belly button swirl + rising/falling breath marks
    c.ring(724, 750, 16, 7, CAT_D, a=0.65, a0=0.4, a1=5.4)
    c.bezier([(596, 676), (634, 654), (678, 672)], 8, CAT_D, 0.45)
    c.bezier([(762, 664), (804, 644), (844, 664)], 8, CAT_D, 0.45)

    for bx, by in [(640, 800), (716, 818), (792, 796)]:
        c.bezier([(bx - 26, by), (bx, by + 14), (bx + 26, by)],
                 6, CAT_D, 0.35)
    # front paws flopped up in the air, totally limp
    c.outlined_capsule(648, 614, 618, 488, 70, CAT)
    c.outlined_ellipse(612, 464, 48, 56, CAT, rot=0.3)
    for tx, ty in [(576, 422), (608, 410), (640, 422)]:
        c.circle(tx, ty, 15, CAT)
        c.circle(tx, ty, 8, PINK)
    c.ellipse(612, 470, 20, 16, PINK, rot=0.3)
    c.outlined_capsule(816, 606, 880, 492, 70, CAT)
    c.outlined_ellipse(890, 466, 48, 56, CAT, rot=-0.35)
    for tx, ty in [(854, 424), (886, 412), (918, 426)]:
        c.circle(tx, ty, 15, CAT)
        c.circle(tx, ty, 8, PINK)
    c.ellipse(890, 472, 20, 16, PINK, rot=-0.35)
    # far hind foot kicked up at the right edge
    c.outlined_capsule(916, 716, 962, 632, 76, CAT)
    c.outlined_ellipse(970, 606, 46, 52, CAT, rot=-0.3)
    for tx, ty in [(938, 562), (970, 552), (1000, 566)]:
        c.circle(tx, ty, 14, CAT)
        c.circle(tx, ty, 7, PINK)
    c.ellipse(970, 612, 19, 15, PINK, rot=-0.3)
    # tail draped across the front of the rug, striped
    c.bezier([(928, 806), (972, 884), (856, 934), (706, 922)], 72, INK)
    c.bezier([(928, 806), (972, 884), (856, 934), (706, 922)], 56, CAT)
    for tx, ty, ang in [(944, 862, 0.8), (888, 908, 0.35), (806, 926, 0.05)]:
        c.capsule(tx - 17 * math.sin(ang), ty - 17 * math.cos(ang),
                  tx + 17 * math.sin(ang), ty + 17 * math.cos(ang),
                  16, CAT_D)
    c.circle(700, 921, 28, CAT_L)

    # near hind paw draped over the belly edge
    c.outlined_capsule(520, 820, 452, 872, 80, CAT)
    c.outlined_ellipse(438, 880, 56, 42, CAT, rot=0.5)
    for tx, ty in [(398, 856), (392, 888), (404, 916)]:
        c.circle(tx, ty, 14, CAT)
        c.circle(tx, ty, 7, PINK)

    # pillow squashed under the head
    c.rrect(478, 740, 372, 122, 54, INK, rot=0.08)
    c.rrect(478, 736, 358, 108, 48, (126, 106, 196), rot=0.08)
    for px, py in [(330, 716), (626, 756)]:
        c.circle(px, py, 13, (104, 84, 172))

    # head, tipped back on the pillow, mouth open
    c.outlined_ellipse(498, 608, 150, 130, CAT, rot=0.22, ow=8)
    # ears: one up, one folded flat over the ear canal (deliberately)
    c.outlined_polygon([(404, 528), (376, 420), (486, 476)], CAT)
    c.polygon([(410, 508), (398, 448), (460, 480)], PINK)
    c.outlined_polygon([(572, 498), (676, 452), (618, 576)], CAT)  # folded
    c.polygon([(584, 510), (640, 482), (608, 552)], CAT_D)
    # forehead stripes
    for sx, sy in [(466, 502), (508, 494), (548, 508)]:
        c.capsule(sx, sy - 22, sx + 8, sy + 20, 15, CAT_D)
    # muzzle
    c.ellipse(478, 668, 86, 56, BELLY, rot=0.18)
    # blissfully shut eyes (happy arcs)
    c.bezier([(404, 598), (434, 622), (466, 598)], 11, INK)
    c.bezier([(520, 582), (550, 606), (582, 582)], 11, INK)
    # nose + open snoring mouth
    c.polygon([(464, 638), (500, 634), (482, 660)], PINK)
    c.outlined_ellipse(484, 694, 29, 35, (122, 44, 58), rot=0.12, ow=5)
    c.ellipse(484, 714, 19, 14, PINK)  # tongue
    # drool string + puddle on the pillow
    c.bezier([(510, 720), (526, 762), (518, 800)], 9, (170, 220, 245))
    c.circle(518, 808, 11, (170, 220, 245))
    c.ellipse(512, 856, 48, 12, (170, 220, 245), a=0.65)
    # whiskers, drooping
    for x2, y2 in [(348, 644), (354, 680), (370, 712)]:
        c.bezier([(440, 658), (396, 654), (x2, y2)], 6, WHITE, 0.9)
    for x2, y2 in [(632, 612), (642, 646)]:
        c.bezier([(534, 642), (588, 628), (x2, y2)], 6, WHITE, 0.9)
    # cheek blush
    c.ellipse(400, 658, 29, 16, PINK, a=0.55)
    c.ellipse(590, 632, 29, 16, PINK, a=0.55)
    # snore bubble swelling from the nose, drifting up-left
    c.circle(414, 552, 23, (190, 228, 250), a=0.45)
    c.ring(414, 552, 23, 5, (220, 244, 255), a=0.9)
    c.circle(405, 543, 7, WHITE, a=0.85)
    c.circle(382, 514, 14, (190, 228, 250), a=0.4)
    c.ring(382, 514, 14, 4, (220, 244, 255), a=0.8)
    c.circle(356, 486, 8, (190, 228, 250), a=0.4)
    c.ring(356, 486, 8, 3, (220, 244, 255), a=0.75)

    # ================= THE ALARM CLOCK (losing) =================
    ax, ay = 222, 600  # clock centre
    # legs: one planted, one buckling
    c.outlined_capsule(ax - 66, ay + 118, ax - 96, ay + 216, 30, RED_D)
    c.outlined_capsule(ax + 66, ay + 118, ax + 118, ay + 200, 30, RED_D)
    c.outlined_ellipse(ax - 104, ay + 228, 40, 17, INK, rot=0.1)
    c.outlined_ellipse(ax + 132, ay + 212, 40, 17, INK, rot=-0.35)
    # left arm hanging limp, holding a spent drumstick
    c.outlined_capsule(ax - 118, ay + 30, ax - 178, ay + 128, 34, RED)
    c.circle(ax - 182, ay + 138, 24, CREAM)
    c.capsule(ax - 182, ay + 138, ax - 214, ay + 196, 13, BROWN)
    c.circle(ax - 218, ay + 204, 17, CREAM)
    # bells on top, one dented
    c.capsule(ax - 40, ay - 118, ax - 84, ay - 168, 20, INK)
    c.capsule(ax + 40, ay - 118, ax + 84, ay - 168, 20, INK)
    c.outlined_ellipse(ax - 104, ay - 186, 62, 44, GOLD, rot=-0.55)
    c.ellipse(ax - 122, ay - 200, 26, 13, (255, 226, 140), rot=-0.55)
    c.outlined_ellipse(ax + 104, ay - 186, 62, 44, GOLD, rot=0.55)
    c.ellipse(ax + 122, ay - 200, 26, 13, (255, 226, 140), rot=0.55)
    c.circle(ax + 140, ay - 172, 17, GOLD_D)  # dent
    # hammer between bells, mid-flail, motion arcs
    c.capsule(ax, ay - 128, ax + 26, ay - 196, 15, INK)
    c.circle(ax + 30, ay - 202, 19, INK)
    for r in (58, 84):
        c.ring(ax, ay - 190, r, 7, (255, 220, 150), a=0.8,
               a0=-2.7, a1=-0.45)
    # body + face
    c.outlined_ellipse(ax, ay, 138, 138, RED, ow=8)
    c.ellipse(ax - 52, ay - 66, 52, 30, (240, 110, 105), rot=-0.6)
    c.outlined_ellipse(ax, ay, 112, 112, CREAM, ow=6)
    # hour dots (no numbers, no text)
    for i in range(12):
        t = i * math.tau / 12
        rr = 92 if i % 3 == 0 else 94
        c.circle(ax + rr * math.cos(t), ay + rr * math.sin(t),
                 8 if i % 3 == 0 else 5, INK)
    # hands: long past wake-up time, drooping
    c.capsule(ax, ay - 8, ax + 34, ay - 74, 15, INK)
    c.capsule(ax, ay - 8, ax + 72, ay + 26, 12, INK)
    c.circle(ax, ay - 8, 13, RED)
    # exhausted face ON the dial: droopy lids, bags, wavy mouth
    for ex in (ax - 44, ax + 44):
        c.ellipse(ex, ay + 34, 21, 15, WHITE)
        c.circle(ex + 6, ay + 40, 8, INK)                    # pupil, sideways
        c.polygon([(ex - 22, ay + 20), (ex + 22, ay + 20),
                   (ex + 22, ay + 34), (ex - 22, ay + 38)], CREAM)  # lid
        c.capsule(ex - 22, ay + 36, ex + 22, ay + 32, 7, INK)
        c.bezier([(ex - 16, ay + 56), (ex, ay + 64), (ex + 16, ay + 56)],
                 5, (190, 150, 130))                          # eye bag
    c.outlined_ellipse(ax + 6, ay + 82, 24, 19, (122, 44, 58), ow=4)
    c.ellipse(ax + 6, ay + 92, 15, 9, PINK)  # tongue lolling
    # sweat drops flying off
    for sx, sy, s in [(ax - 168, ay - 96, 17), (ax - 196, ay - 30, 13),
                      (ax + 160, ay - 130, 14), (ax - 150, ay - 170, 12)]:
        c.polygon([(sx, sy - s * 1.5), (sx - s * 0.75, sy + s * 0.4),
                   (sx + s * 0.75, sy + s * 0.4)], (150, 210, 245))
        c.circle(sx, sy + s * 0.35, s * 0.72, (150, 210, 245))
        c.circle(sx - s * 0.25, sy + s * 0.2, s * 0.22, WHITE, a=0.9)

    # right arm thrusting a megaphone at the cat's folded ear
    c.outlined_capsule(ax + 112, ay + 4, 388, 506, 34, RED)
    c.circle(394, 503, 24, CREAM)
    c.outlined_polygon([(402, 476), (402, 530), (502, 564), (502, 442)],
                       TEAL, ow=6)
    c.ellipse(502, 503, 19, 62, INK)
    c.ellipse(502, 503, 12, 50, (24, 92, 98))
    c.capsule(402, 476, 402, 530, 16, GOLD)
    c.bezier([(418, 530), (418, 568), (450, 568)], 13, INK)  # handle
    # sound waves bouncing off the folded ear
    for r in (34, 62, 90):
        c.ring(524, 503, r, 10, (255, 214, 120), a=0.95,
               a0=-0.8, a1=0.8)
    for sx, sy in [(646, 420), (686, 512), (640, 606)]:
        c.polygon([(sx, sy - 20), (sx + 6, sy - 6), (sx + 20, sy),
                   (sx + 6, sy + 6), (sx, sy + 20), (sx - 6, sy + 6),
                   (sx - 20, sy), (sx - 6, sy - 6)], GOLD)

    # ---------- evidence of previous failed attempts ----------
    # spilled coffee cup by the clock's foot
    c.ellipse(120, 934, 92, 18, (96, 56, 34), a=0.9)
    c.ellipse(196, 946, 44, 11, (96, 56, 34), a=0.8)
    c.rrect(88, 898, 78, 58, 12, WHITE, rot=1.25)
    c.ring(120, 876, 20, 10, WHITE, a0=-0.6, a1=2.4)
    c.ellipse(96, 918, 24, 12, (96, 56, 34), rot=0.4)
    # a cymbal, dented and discarded
    c.outlined_ellipse(330, 940, 74, 20, GOLD, rot=-0.08, ow=5)
    c.ellipse(330, 932, 26, 10, GOLD_D)


def write_png(c, path):
    # box-downsample SSxSS -> final
    raw = bytearray()
    for y in range(H):
        raw.append(0)
        for x in range(W):
            r = g = b = 0
            for dy in range(SS):
                base = ((y * SS + dy) * CW + x * SS) * 3
                for dx in range(SS):
                    i = base + dx * 3
                    r += c.px[i]
                    g += c.px[i + 1]
                    b += c.px[i + 2]
            n = SS * SS
            raw += bytes((r // n, g // n, b // n))

    def chunk(tag, data):
        out = struct.pack(">I", len(data)) + tag + data
        return out + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "/output/entry.png"
    c = Canvas()
    draw(c)
    size = write_png(c, out)
    print(f"wrote {out} ({W}x{H}, {size} bytes)")


if __name__ == "__main__":
    main()
