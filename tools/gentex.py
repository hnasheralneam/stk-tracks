#!/usr/bin/env python3
"""Generate deterministic campus textures for the UMBC track.

Blender materials only use an image's Base Color, so every surface detail the
game shows has to be baked into a tileable PNG.  This script draws the whole
set with numpy + PIL (fast, no Blender needed):

  fac_*.png        one storey = 8 m x 4 m (windows, brick, curtain walls)
  roof_*.png       flat roofs, green roofs, standing-seam metal
  pav_*.png        sidewalks, brick plazas, parking asphalt
  leaf_*.png       tree canopy colours (green / autumn / gold / blossom / needles)
  sign_names.png   8 x 4 atlas of building name plates
  sign_sheet.png   4 x 4 atlas of small campus signs (stop, 25, P, ...)
  car_*.png        parked-car body colours
  bronze.png       the True Grit statue

Writes into tracks/umbc_campus/textures/.  Re-running overwrites, so the build
is deterministic.
"""
import math
import os
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "tracks", "umbc_campus", "textures")
os.makedirs(OUT, exist_ok=True)

FONT_DIRS = ["/usr/share/fonts/open-sans", "/usr/share/fonts/liberation-sans-fonts",
             "/usr/share/fonts/google-droid-sans-fonts"]


def font(sz, bold=True):
    names = ["OpenSans-Bold.ttf", "OpenSans-Semibold.ttf"] if bold else \
            ["OpenSans-Regular.ttf"]
    for d in FONT_DIRS:
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return ImageFont.truetype(p, sz)
    for root, _, files in os.walk("/usr/share/fonts"):
        for f in files:
            if f.endswith(".ttf"):
                try:
                    return ImageFont.truetype(os.path.join(root, f), sz)
                except Exception:
                    pass
    return ImageFont.load_default()


def save(name, arr):
    a = np.asarray(arr, dtype=float)
    if a.max() <= 1.001:              # colour helpers work in 0..1
        a = a * 255.0
    a = np.clip(a, 0, 255).astype(np.uint8)
    Image.fromarray(a).save(os.path.join(OUT, name))
    print("  %-24s %dx%d" % (name, a.shape[1], a.shape[0]))


def rnd(seed):
    return np.random.default_rng(seed)


def tile_noise(n, cells, seed):
    """Seamless smooth value noise on an n x n grid (bilinear, wrap)."""
    r = rnd(seed)
    g = r.random((cells + 1, cells + 1))
    g[-1, :] = g[0, :]
    g[:, -1] = g[:, 0]
    xs = np.linspace(0, cells, n, endpoint=False)
    i = np.floor(xs).astype(int)
    f = xs - i
    f = f * f * (3.0 - 2.0 * f)
    g00 = g[np.ix_(i, i)]
    g10 = g[np.ix_(i, (i + 1) % (cells + 1))]
    g01 = g[np.ix_((i + 1) % (cells + 1), i)]
    g11 = g[np.ix_((i + 1) % (cells + 1), (i + 1) % (cells + 1))]
    fx, fy = f[None, :], f[:, None]
    return ((g00 * (1 - fx) + g10 * fx) * (1 - fy) +
            (g01 * (1 - fx) + g11 * fx) * fy)


def brick_bg(w, h, base, mortar=(0.80, 0.77, 0.70), course=0.20, length=0.42,
             ppm=64.0, seed=1):
    """Brick courses with per-brick colour noise, in metres."""
    r = rnd(seed)
    ch = max(2, int(course * ppm))
    lw = max(3, int(length * ppm))
    ink = np.array(mortar)
    a = np.zeros((h, w, 3), float)
    for row, y in enumerate(range(0, h, ch)):
        off = (lw // 2) if row % 2 else 0
        for x in range(-lw, w + lw, lw):
            x0 = x + off
            j = r.normal(0, 0.030)
            c = np.array(base) * (1.0 + j)
            a[max(0, y):min(h, y + ch - 1),
              max(0, x0):min(w, x0 + lw - 1)] = c
    # mortar was the background, then bricks were painted on top
    a[a.sum(2) == 0] = ink
    # grime / weathering
    yy, xx = np.mgrid[0:h, 0:w]
    n = (r.normal(0, 1, (h // 8 + 2, w // 8 + 2)))
    n = np.kron(n, np.ones((8, 8)))[:h, :w]
    a *= (1.0 + 0.045 * n)[:, :, None]
    return np.clip(a, 0, 1)


def window_floor(w, h, bg, win=(0.10, 0.16, 0.22), frame=(0.93, 0.93, 0.91),
                 nwin=4, wfrac=0.34, y0=0.20, y1=0.74, seed=5, lit=0.18,
                 mullion=True, shade=True):
    """Punch `nwin` windows into a storey texture (fractions of the tile)."""
    r = rnd(seed)
    a = bg.copy()
    cw = w / nwin
    ww = int(cw * wfrac)
    ya, yb = int(h * y0), int(h * y1)
    for k in range(nwin):
        cx = int((k + 0.5) * cw)
        x0, x1 = cx - ww // 2, cx + ww // 2
        # frame
        a[max(0, ya - 3):yb + 3, max(0, x0 - 3):x1 + 3] = frame
        # glass: vertical gradient + random interior
        g = np.linspace(0.0, 1.0, yb - ya)[:, None]
        base = np.array(win) * (1.0 + 0.22 * (g - 0.5))
        base = np.repeat(base[:, None, :], x1 - x0, 1)
        var = r.normal(1.0, 0.035, (yb - ya, x1 - x0, 1))
        gl = np.clip(base * var, 0, 1)
        # sky reflection in the top third
        gl[: (yb - ya) // 3] = gl[: (yb - ya) // 3] * 0.75 + \
            np.array([0.30, 0.42, 0.55]) * 0.25
        if shade and r.random() < 0.30:
            gl[-int((yb - ya) * (0.25 + 0.4 * r.random())):] *= 0.55
        if r.random() < lit:
            gl = gl * 0.35 + np.array([0.85, 0.72, 0.42]) * 0.65
        a[ya:yb, x0:x1] = gl
        if mullion:
            a[ya:yb, cx - 1:cx + 1] = np.array(win) * 0.5
        # sill
        a[yb + 3:yb + 6, x0 - 3:x1 + 3] = np.array(frame) * 0.82
    return np.clip(a, 0, 1)


# --------------------------------------------------------------------- facades
def facades():
    W, H = 512, 256                       # 8 m x 4 m at 64 px/m

    red = brick_bg(W, H, (0.56, 0.26, 0.20), seed=11)
    save("fac_brick_red.png", window_floor(W, H, red, win=(0.12, 0.17, 0.22),
                                           seed=12))

    tan = brick_bg(W, H, (0.72, 0.63, 0.49), mortar=(0.86, 0.84, 0.78),
                   seed=21)
    save("fac_brick_tan.png", window_floor(W, H, tan, win=(0.14, 0.19, 0.23),
                                           seed=22, y0=0.14, y1=0.70))

    dark = brick_bg(W, H, (0.40, 0.21, 0.16), mortar=(0.62, 0.58, 0.52),
                    seed=31)
    save("fac_brick_dark.png", window_floor(W, H, dark, win=(0.11, 0.15, 0.19),
                                            seed=32, wfrac=0.30))

    # brutalist limestone / concrete: vertical piers + recessed strip windows
    a = np.zeros((H, W, 3))
    r = rnd(41)
    a[:, :] = (0.80, 0.78, 0.72)
    pier = int(0.9 * 64)
    for x in range(0, W, pier * 2):
        a[:, x:x + pier] = (0.84, 0.82, 0.76)
        a[:, x + pier:x + 2 * pier] = (0.16, 0.19, 0.22)
        # glazing bars
        a[int(H * 0.18):int(H * 0.22), x + pier:x + 2 * pier] = (0.55, 0.55, 0.54)
        a[int(H * 0.62):int(H * 0.66), x + pier:x + 2 * pier] = (0.55, 0.55, 0.54)
    yy, xx = np.mgrid[0:H, 0:W]
    n = r.normal(0, 1, (H // 4 + 2, W // 4 + 2))
    n = np.kron(n, np.ones((4, 4)))[:H, :W]
    a = np.clip(a * (1.0 + 0.05 * n)[:, :, None], 0, 1)
    # warm interior lights
    for x in range(pier, W, pier * 2):
        if r.random() < 0.5:
            a[int(H * 0.25):int(H * 0.55), x + 4:x + pier - 4] = (0.72, 0.66, 0.48)
    save("fac_concrete.png", a)

    # glass curtain wall: spandrel at the slab, vision glass above
    a = np.zeros((H, W, 3))
    r = rnd(51)
    a[:, :] = (0.20, 0.27, 0.31)
    a[:int(H * 0.24), :] = (0.26, 0.28, 0.30)       # spandrel
    # vision glass gradient with sky reflection
    vg = np.linspace(0, 1, H - int(H * 0.24))[:, None, None]
    a[int(H * 0.24):] = np.array([0.20, 0.34, 0.40]) * (0.8 + 0.6 * vg)
    bay = int(1.2 * 64)
    for x in range(0, W, bay):
        if r.random() < 0.22:                        # lit office
            a[int(H * 0.30):int(H * 0.92), x + 4:x + bay - 3] = \
                np.array([0.82, 0.72, 0.46])
    # mullions on top (vertical + one transom per floor)
    for x in range(0, W, bay):
        a[:, x:x + 4] = (0.10, 0.11, 0.12)
    a[int(H * 0.24):int(H * 0.28), :] = (0.10, 0.11, 0.12)
    a[int(H * 0.60):int(H * 0.62), :] = (0.24, 0.26, 0.27)
    a[int(H * 0.94):, :] = (0.10, 0.11, 0.12)
    save("fac_glass.png", a)

    # dimpled stainless steel shingles (Performing Arts concert hall)
    a = np.zeros((H, W, 3))
    r = rnd(61)
    for y in range(0, H, 24):
        off = (12 if (y // 24) % 2 else 0)
        for x in range(-24, W + 24, 48):
            c = 0.58 + 0.10 * math.sin((x + y) * 0.05) + 0.05 * r.random()
            a[y:y + 22, max(0, x + off):min(W, x + off + 46)] = (c, c + 0.015, c + 0.04)
    # rivets
    for y in range(6, H, 24):
        for x in range(12, W, 24):
            a[y:y + 3, x:x + 3] = (0.42, 0.43, 0.46)
    save("fac_panel.png", a)

    # white precast panels
    a = np.zeros((H, W, 3))
    r = rnd(71)
    a[:, :] = (0.88, 0.88, 0.85)
    for x in range(0, W, int(2.0 * 64)):
        a[:, x:x + 2] = (0.72, 0.72, 0.70)
    for y in range(0, H, int(1.0 * 64)):
        a[y:y + 2, :] = (0.74, 0.74, 0.72)
    a = window_floor(W, H, a, win=(0.10, 0.14, 0.18),
                     frame=(0.96, 0.96, 0.94), wfrac=0.26, y0=0.22, y1=0.68,
                     seed=72)
    save("fac_white.png", a)

    # ribbed metal (arena / stadium)
    a = np.zeros((H, W, 3))
    r = rnd(81)
    for x in range(W):
        v = 0.60 + 0.16 * math.sin(x * math.pi / 6.0) + 0.02 * r.random()
        a[:, x] = (v, v + 0.01, v + 0.03)
    for y in range(0, H, int(1.5 * 64)):
        a[y:y + 3, :] *= 0.75
    save("fac_metal_rib.png", a)

    # ground floor: storefront glass, doors, brick piers, canopy band
    a = np.zeros((H, W, 3))
    r = rnd(91)
    a[:, :] = (0.30, 0.24, 0.20)
    for x in range(0, W, int(2.0 * 64)):
        a[:, x:x + int(0.55 * 64)] = brick_bg(int(0.55 * 64), H,
                                              (0.52, 0.25, 0.19), seed=92)
    for x in range(0, W, int(2.0 * 64)):
        x0 = x + int(0.55 * 64)
        a[int(H * 0.18):int(H * 0.95), x0:x + int(2.0 * 64) - 2] = (0.13, 0.19, 0.22)
        # door in every other bay
        if (x // int(2.0 * 64)) % 2 == 0:
            a[int(H * 0.30):int(H * 0.95), x0 + 8:x0 + 40] = (0.20, 0.26, 0.28)
            a[int(H * 0.30):int(H * 0.95), x0 + 8:x0 + 10] = (0.55, 0.56, 0.57)
    # canopy band
    a[:int(H * 0.10), :] = (0.20, 0.21, 0.22)
    a[int(H * 0.10):int(H * 0.14), :] = (0.72, 0.72, 0.70)
    save("fac_ground.png", a)

    # dark plinth
    a = np.zeros((H, W, 3))
    r = rnd(101)
    a[:, :] = (0.22, 0.21, 0.20)
    n = r.normal(0, 1, (H // 4 + 1, W // 4 + 1))
    n = np.kron(n, np.ones((4, 4)))[:H, :W]
    a = np.clip(a * (1 + 0.10 * n)[:, :, None], 0, 1)
    for y in range(0, H, 32):
        a[y:y + 2, :] = (0.30, 0.29, 0.28)
    save("base_dark.png", a)


def roofs():
    W = H = 256
    r = rnd(111)
    yy, xx = np.mgrid[0:H, 0:W]
    g = 0.50 + 0.07 * r.normal(0, 1, (H, W))
    a = np.dstack([g, g * 0.99, g * 0.96])
    for k in range(0, H, 64):                    # membrane seams
        a[k:k + 2, :] *= 0.78
    save("roof_membrane.png", np.clip(a, 0, 1))
    # green roof
    g = 0.30 + 0.10 * r.normal(0, 1, (H, W))
    a = np.dstack([0.10 + 0.20 * np.abs(g), 0.30 + 0.24 * np.abs(g),
                   0.10 + 0.10 * np.abs(g)])
    save("roof_green.png", np.clip(a, 0, 1))
    # standing-seam metal
    a = np.zeros((H, W, 3))
    for x in range(W):
        v = 0.52 + 0.10 * math.sin(x * math.pi / 16.0)
        a[:, x] = (v, v + 0.01, v + 0.02)
    for x in range(0, W, 32):
        a[:, x:x + 3] = (0.35, 0.36, 0.38)
    save("roof_metal.png", a)


def grass_tile(n, seed, base, light, dry, dry_amt=0.30, flower=0.0,
               stripes=False):
    """Seamless, high-detail lawn texture.

    Four independent tileable noise octaves (broad patches, clumps, mottling,
    blade grain) plus a stretched grain pass for the individual blades.  The
    256 px / 12 m grass the ground used to get from the stock texture was a
    single soft green blur in the game; at 1024 px and ~7 m per tile the same
    surface shows clumps, blade contrast and dry patches.
    """
    r = rnd(seed)
    patch = tile_noise(n, 5, seed + 1)       # ~ broad lawn patches
    clump = tile_noise(n, 18, seed + 2)      # clumps of taller grass
    mottle = tile_noise(n, 47, seed + 3)     # medium-scale mottling
    grain = tile_noise(n, 208, seed + 4)     # fine blade grain
    # stretch the grain along +y so it reads as upright blades, not sand
    for _ in range(2):
        grain = (np.roll(grain, 1, 1) + grain + np.roll(grain, -1, 1)) / 3.0
    blade = np.clip((grain - 0.44) * 3.0, 0.0, 1.0)
    shade = np.clip((0.46 - grain) * 2.2, 0.0, 1.0)

    t = np.clip(0.34 + 0.46 * (clump - 0.5) + 0.34 * (mottle - 0.5)
                + 0.30 * (patch - 0.5), 0.0, 1.0)
    a = (np.array(base)[None, None, :] * (1.0 - t)[:, :, None] +
         np.array(light)[None, None, :] * t[:, :, None])
    cl = np.clip((clump - 0.56) * 2.4, 0.0, 1.0)      # tufty clump tops
    a *= (1.0 + 0.13 * blade - 0.16 * shade)[:, :, None]
    a *= (1.0 + 0.18 * cl)[:, :, None]
    # straw / dry patches, irregular (broad patch mask x mottle erosion)
    d = np.clip((patch - (1.02 - dry_amt * 1.5)) * 2.4, 0.0, 1.0)
    d = d * np.clip(0.30 + 1.3 * (mottle - 0.45), 0.0, 1.0)
    a = a * (1.0 - d[:, :, None]) + np.array(dry)[None, None, :] * d[:, :, None]
    if stripes:
        yy, xx = np.mgrid[0:n, 0:n]
        a *= (0.955 + 0.045 * np.sin(xx * math.pi * 12.0 / n))[:, :, None]
        for k in range(0, n, n // 8):
            a[k:k + 2, :] *= 0.90
    if flower > 0.0:
        dots = r.random((n, n)) < flower
        for dy in (0, 1):
            dots = dots | (np.roll(dots, 1, 0) & (r.random((n, n)) < 0.4))
        a[dots] = (0.80, 0.82, 0.68)
    return np.clip(a, 0.0, 1.0)


def grasses():
    N = 1024
    save("grass_lawn.png", grass_tile(
        N, 115, (0.150, 0.290, 0.082), (0.415, 0.560, 0.190),
        (0.500, 0.470, 0.215), dry_amt=0.26))
    # rough meadow: deeper green, clover/weed flowers, wider dry patches
    save("grass_meadow.png", grass_tile(
        N, 118, (0.105, 0.235, 0.068), (0.300, 0.455, 0.145),
        (0.395, 0.370, 0.160), dry_amt=0.17, flower=0.0012))
    # dry banks / south-facing slopes
    save("grass_dry.png", grass_tile(
        N, 121, (0.285, 0.330, 0.120), (0.530, 0.500, 0.235),
        (0.610, 0.550, 0.270), dry_amt=0.55))
    # mown sports turf with faint mow stripes
    save("grass_field.png", grass_tile(
        N, 124, (0.160, 0.320, 0.085), (0.375, 0.545, 0.175),
        (0.470, 0.470, 0.200), dry_amt=0.16, stripes=True))


def leaf_litter(n=512, seed=131):
    """Seamless fallen-leaf drift for the grass under the autumn trees."""
    r = rnd(seed)
    a = np.zeros((n, n, 3), float)
    a[:, :] = (0.255, 0.205, 0.120)
    a *= (0.82 + 0.36 * tile_noise(n, 24, seed + 1))[:, :, None]
    palette = ((0.560, 0.320, 0.115), (0.660, 0.395, 0.110),
               (0.480, 0.265, 0.105), (0.600, 0.465, 0.145),
               (0.700, 0.560, 0.190), (0.430, 0.300, 0.130))
    yy, xx = np.mgrid[0:32, 0:32]
    for k in range(1500):
        cx, cy = int(r.integers(0, n)), int(r.integers(0, n))
        rx = 2.0 + r.random() * 5.0
        ry = rx * (0.45 + 0.45 * r.random())
        ang = r.random() * math.pi
        ca, sa = math.cos(ang), math.sin(ang)
        u = (xx - 16) * ca + (yy - 16) * sa
        v = -(xx - 16) * sa + (yy - 16) * ca
        m = (u / max(rx, 0.1)) ** 2 + (v / max(ry, 0.1)) ** 2 <= 1.0
        col = np.array(palette[int(r.random() * len(palette))])
        col = col * (0.82 + 0.36 * r.random())
        yv = (cy - 16 + yy) % n
        xv = (cx - 16 + xx) % n
        a[yv[m], xv[m]] = col
    return np.clip(a, 0.0, 1.0)


def paving():
    W = H = 256                       # 4 m x 4 m tile at 64 px/m
    r = rnd(121)
    # concrete sidewalk with joints
    a = np.dstack([0.72 + 0.05 * r.normal(0, 1, (H, W)),
                   0.71 + 0.05 * r.normal(0, 1, (H, W)),
                   0.68 + 0.05 * r.normal(0, 1, (H, W))])
    for k in range(0, W, 64):
        a[k:k + 3, :] = (0.50, 0.49, 0.47)
        a[:, k:k + 3] = (0.50, 0.49, 0.47)
    save("pav_concrete.png", np.clip(a, 0, 1))
    # brick pavers
    a = brick_bg(W, H, (0.55, 0.27, 0.20), mortar=(0.72, 0.69, 0.63),
                 course=0.10, length=0.22, ppm=64, seed=122)
    save("pav_brick.png", a)
    # asphalt parking
    g = 0.24 + 0.035 * r.normal(0, 1, (H, W))
    a = np.dstack([g, g, g * 1.02])
    for k in range(200):
        x, y = r.integers(0, W), r.integers(0, H)
        a[y:y + 3, x:x + 3] *= 0.8
    save("pav_asphalt.png", np.clip(a, 0, 1))
    # tennis / sport court
    a = np.dstack([0.20 + 0.02 * r.normal(0, 1, (H, W)),
                   0.36 + 0.03 * r.normal(0, 1, (H, W)),
                   0.32 + 0.03 * r.normal(0, 1, (H, W))])
    save("pav_court.png", np.clip(a, 0, 1))
    # ---- racing asphalt: seamless aggregate.  The stock racetrack_asphalt
    # image has white lane lines baked into its top and bottom rows, so tiling
    # it across the road painted ghost stripes over the tarmac.
    N = 512
    r = rnd(1317)
    n = (0.30 * tile_noise(N, 7, 911) + 0.30 * tile_noise(N, 24, 912) +
         0.24 * tile_noise(N, 90, 913) + 0.16 * tile_noise(N, 256, 914))
    g = 0.235 + 0.140 * (n - 0.5)
    g += 0.018 * r.normal(0, 1, (N, N))
    a = np.dstack([g * 0.95, g * 0.99, g * 1.04])
    fleck = r.random((N, N))
    a[fleck > 0.9955] *= 1.45
    a[fleck < 0.004] *= 0.62
    for k in range(6):                # hairline tar cracks
        x0, y0 = int(r.integers(0, N)), int(r.integers(0, N))
        for t in range(80):
            x = (x0 + t) % N
            y = (y0 + int(5 * math.sin(t * 0.23 + k * 1.7))) % N
            a[y, x] = a[y, x] * 0.72
    save("asphalt.png", np.clip(a, 0, 1))


def leaves():
    # mid tones sit a little brighter than the old set: the canopies were
    # reading as black clumps once the low-poly lobes started self-shading
    names = {
        "leaf_green.png":  [(0.27, 0.50, 0.16), (0.44, 0.68, 0.24), (0.18, 0.35, 0.11)],
        "leaf_dark.png":   [(0.18, 0.34, 0.14), (0.28, 0.49, 0.19), (0.11, 0.22, 0.10)],
        "leaf_autumn.png": [(0.68, 0.29, 0.09), (0.88, 0.47, 0.11), (0.50, 0.18, 0.06)],
        "leaf_gold.png":   [(0.75, 0.59, 0.11), (0.92, 0.77, 0.20), (0.58, 0.43, 0.07)],
        "leaf_blossom.png": [(0.86, 0.53, 0.61), (0.97, 0.73, 0.79), (0.69, 0.36, 0.46)],
        "needles.png":     [(0.22, 0.44, 0.24), (0.33, 0.58, 0.31), (0.13, 0.28, 0.15)],
    }
    N = 512

    def vnoise(cells, seed):
        """Tileable smooth value noise on an N x N grid."""
        r = rnd(seed)
        g = r.random((cells + 1, cells + 1))
        g[-1, :] = g[0, :]
        g[:, -1] = g[:, 0]
        xs = np.linspace(0, cells, N, endpoint=False)
        i = np.floor(xs).astype(int)
        f = xs - i
        f = f * f * (3.0 - 2.0 * f)
        g00 = g[np.ix_(i, i)]
        g10 = g[np.ix_((i + 1) % (cells + 1), i)]
        g01 = g[np.ix_(i, (i + 1) % (cells + 1))]
        g11 = g[np.ix_((i + 1) % (cells + 1), (i + 1) % (cells + 1))]
        fx, fy = f[None, :], f[:, None]
        return ((g00 * (1 - fx) + g10 * fx) * (1 - fy) +
                (g01 * (1 - fx) + g11 * fx) * fy)

    # three scales of clumpy shade plus an explicit *leaf* layer: a few
    # thousand tiny elliptical leaves drawn on a tileable mask (wrapped at the
    # edges), softened once so they read as overlapping foliage instead of
    # digital speckle.  512 px over a 3.3 m canopy tile ~= 6 mm per texel, so
    # individual leaves are visible from a kart.
    big = 0.65 * vnoise(4, 1117) + 0.35 * vnoise(7, 2213)
    mid = 0.60 * vnoise(14, 3319) + 0.40 * vnoise(21, 4421)
    fine = 0.55 * vnoise(44, 5527) + 0.45 * vnoise(29, 6637)

    def leaf_mask(seed, count=4200):
        r = rnd(seed)
        m = np.zeros((N, N))
        for _ in range(count):
            cx, cy = int(r.integers(0, N)), int(r.integers(0, N))
            ang = float(r.random()) * math.pi
            L = 2.6 + 4.2 * float(r.random())      # leaf half length
            W = 1.3 + 1.7 * float(r.random())      # leaf half width
            val = 0.30 + 0.70 * float(r.random())
            rad = int(L + 2.0)
            dy, dx = np.mgrid[-rad:rad + 1, -rad:rad + 1]
            yy = (np.arange(-rad, rad + 1) + cy) % N
            xx = (np.arange(-rad, rad + 1) + cx) % N
            ca, sa = math.cos(ang), math.sin(ang)
            u = dx * ca + dy * sa
            v = -dx * sa + dy * ca
            ell = ((u / L) ** 2 + (v / W) ** 2) <= 1.0
            blk = m[np.ix_(yy, xx)]
            m[np.ix_(yy, xx)] = np.where(ell, np.maximum(blk, val), blk)
        # one soft pass: overlapping leaves blend into clumps
        k = np.array([0.25, 0.5, 0.25])
        m = np.apply_along_axis(lambda v: np.convolve(np.r_[v[-1], v, v[0]], k, "valid"), 0, m)
        m = np.apply_along_axis(lambda v: np.convolve(np.r_[v[-1], v, v[0]], k, "valid"), 1, m)
        return m

    lmask = leaf_mask(7741)
    lmask2 = leaf_mask(8837, 2400)

    for name, cols in names.items():
        r = rnd(len(name) * 13)
        c_dark = np.array(cols[2])
        c_mid = np.array(cols[0])
        c_light = np.array(cols[1])
        h = np.clip(0.34 * big + 0.22 * mid + 0.14 * fine + 0.30 * lmask, 0, 1)
        a = c_dark + (c_mid - c_dark) * np.clip(h * 1.45, 0, 1)[..., None]
        lit = ((lmask > 0.62) & (fine > 0.42))[..., None]
        a = np.where(lit, a * 0.30 + c_light * 0.70, a)
        shade = ((mid < 0.30) | (lmask2 < 0.10))[..., None]
        a = np.where(shade, a * 0.68, a)
        # a scatter of sunlit leaf tips, not a uniform film
        spec = ((lmask > 0.86) & (lmask2 > 0.55))[..., None]
        a = np.where(spec, a * 0.45 + c_light * 0.55, a)
        a *= (1.0 + 0.05 * r.normal(0, 1, (N, N, 1)))
        save(name, np.clip(a, 0, 1))
    # birch bark
    r = rnd(131)
    a = np.zeros((128, 128, 3))
    a[:, :] = (0.82, 0.80, 0.74)
    for k in range(26):
        y = r.integers(0, 128)
        h = r.integers(2, 7)
        x = r.integers(0, 128)
        w = r.integers(3, 18)
        a[y:y + h, x:x + w] = (0.20, 0.19, 0.17)
    n = r.normal(0, 0.03, (128, 128, 1))
    save("bark_birch.png", np.clip(a + n, 0, 1))
    # pond water (blue-green, used by the <reset/> water material)
    r = rnd(143)
    yy, xx = np.mgrid[0:256, 0:256]
    w = 0.5 + 0.5 * np.sin(xx * 0.09 + 3.0 * np.sin(yy * 0.05)) * np.sin(yy * 0.07)
    a = np.dstack([0.06 + 0.05 * w, 0.24 + 0.12 * w, 0.30 + 0.12 * w])
    a *= (1.0 + 0.03 * r.normal(0, 1, (256, 256, 1)))
    save("water_pond.png", np.clip(a, 0, 1))
    # zipper / booster pad: opaque chevrons on asphalt
    W, H = 256, 512
    a = np.zeros((H, W, 3))
    a[:, :] = (0.16, 0.16, 0.17)
    yy, xx = np.mgrid[0:H, 0:W]
    for k, y0 in enumerate((40, 180, 320)):
        band = (yy >= y0) & (yy < y0 + 110)
        chev = (np.abs(xx - W / 2) * 0.9 < (1.0 - (yy - y0) / 110.0) * (W * 0.42))
        m = band & chev
        a[m] = (0.94, 0.52, 0.08)
        inner = band & (np.abs(xx - W / 2) * 0.9 <
                        (1.0 - (yy - y0) / 110.0) * (W * 0.42) - 26)
        a[inner] = (0.99, 0.86, 0.22)
    a = a[::-1].copy()            # chevrons point along +v (travel direction)
    save("zipper_pad.png", np.clip(a, 0, 1))
    # bronze (True Grit statue)
    r = rnd(141)
    g = 0.34 + 0.06 * r.normal(0, 1, (128, 128))
    save("bronze.png", np.clip(np.dstack([g * 1.2, g * 0.85, g * 0.45]), 0, 1))


NAMES = [
    "ALBIN O. KUHN LIBRARY", "THE COMMONS", "TRUE GRIT'S",
    "UNIVERSITY CENTER", "ADMINISTRATION", "RETRIEVER ACTIVITIES CENTER",
    "PERFORMING ARTS & HUMANITIES", "FINE ARTS", "PHYSICS",
    "MEYERHOFF CHEMISTRY", "MATH & PSYCHOLOGY", "ENGINEERING",
    "INFORMATION TECHNOLOGY", "INTERDISCIPLINARY SCIENCES",
    "PUBLIC POLICY", "SHERMAN HALL", "SONDHEIM HALL", "CHESAPEAKE HALL",
    "SUSQUEHANNA HALL", "PATAPSCO HALL", "HARBOR HALL", "ERICKSON HALL",
    "CHESAPEAKE ARENA", "STADIUM", "WALKER APARTMENTS", "CENTRAL PLANT",
    "CAMPUS POLICE", "FACILITIES", "ALUMNI HOUSE", "PARKING",
    "UMBC EVENTS CENTER", "BIOLOGICAL SCIENCES",
]


def sign_names():
    cols, rows = 4, 8
    cw, ch = 512, 256
    im = Image.new("RGB", (cw * cols, ch * rows), (18, 34, 62))
    d = ImageDraw.Draw(im)
    for k, name in enumerate(NAMES):
        cx, cy = (k % cols) * cw, (k // cols) * ch
        d.rectangle([cx + 6, cy + 6, cx + cw - 6, cy + ch - 6],
                    fill=(24, 44, 78), outline=(214, 178, 74), width=5)
        d.rectangle([cx + 20, cy + 20, cx + cw - 20, cy + ch - 20],
                    outline=(214, 178, 74), width=2)
        f = font(56 if len(name) < 20 else 42)
        bb = d.textbbox((0, 0), name, font=f)
        while bb[2] - bb[0] > cw - 70 and f.size > 20:
            f = font(f.size - 4)
            bb = d.textbbox((0, 0), name, font=f)
        d.text((cx + (cw - (bb[2] - bb[0])) / 2,
                cy + (ch - (bb[3] - bb[1])) / 2 - bb[1]), name,
               font=f, fill=(246, 240, 222))
    im.save(os.path.join(OUT, "sign_names.png"))
    print("  sign_names.png          %dx%d" % im.size)


def sign_sheet():
    cells = 4
    cs = 256
    im = Image.new("RGB", (cs * cells, cs * cells), (245, 245, 242))
    d = ImageDraw.Draw(im)

    def cell(k):
        return (k % cells) * cs, (k // cells) * cs

    # 0 STOP
    x, y = cell(0)
    d.rectangle([x, y, x + cs, y + cs], fill=(180, 30, 30))
    d.polygon([(x + 128, y + 30), (x + 226, y + 128), (x + 128, y + 226),
               (x + 30, y + 128)], fill=(196, 32, 32), outline=(250, 250, 250))
    d.polygon([(x + 128, y + 44), (x + 212, y + 128), (x + 128, y + 212),
               (x + 44, y + 128)], outline=(250, 250, 250), width=4)
    f = font(64)
    bb = d.textbbox((0, 0), "STOP", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 128 - (bb[3] - bb[1]) / 2 - bb[1]),
           "STOP", font=f, fill=(250, 250, 250))
    # 1 speed 25
    x, y = cell(1)
    d.rectangle([x, y, x + cs, y + cs], fill=(250, 250, 248))
    d.rectangle([x + 16, y + 16, x + cs - 16, y + cs - 16], outline=(30, 30, 30), width=6)
    f = font(64); bb = d.textbbox((0, 0), "SPEED", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 40), "SPEED", font=f, fill=(20, 20, 20))
    f = font(110); bb = d.textbbox((0, 0), "25", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 108), "25", font=f, fill=(20, 20, 20))
    # 2 parking P
    x, y = cell(2)
    d.rectangle([x, y, x + cs, y + cs], fill=(20, 100, 175))
    f = font(170); bb = d.textbbox((0, 0), "P", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 128 - (bb[3] - bb[1]) / 2 - bb[1]),
           "P", font=f, fill=(250, 250, 250))
    # 3 no parking
    x, y = cell(3)
    d.rectangle([x, y, x + cs, y + cs], fill=(250, 250, 250))
    d.rectangle([x + 16, y + 16, x + cs - 16, y + cs - 16], outline=(190, 30, 30), width=12)
    f = font(90); bb = d.textbbox((0, 0), "NO", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 30), "NO", font=f, fill=(190, 30, 30))
    f = font(52); bb = d.textbbox((0, 0), "PARKING", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 172), "PARKING", font=f, fill=(30, 30, 30))
    d.line([(x + 30, y + 226), (x + 226, y + 30)], fill=(190, 30, 30), width=10)
    # 4 bus
    x, y = cell(4)
    d.rectangle([x, y, x + cs, y + cs], fill=(250, 250, 248))
    d.rectangle([x + 22, y + 60, x + 234, y + 190], fill=(30, 90, 170), outline=(20, 20, 20), width=4)
    d.rectangle([x + 40, y + 80, x + 210, y + 130], fill=(200, 225, 240))
    d.ellipse([x + 50, y + 176, x + 90, y + 212], fill=(30, 30, 30))
    d.ellipse([x + 166, y + 176, x + 206, y + 212], fill=(30, 30, 30))
    f = font(44); bb = d.textbbox((0, 0), "SHUTTLE", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 18), "SHUTTLE", font=f, fill=(20, 20, 20))
    # 5 UMBC
    x, y = cell(5)
    d.rectangle([x, y, x + cs, y + cs], fill=(12, 12, 14))
    f = font(96)
    bb = d.textbbox((0, 0), "UMBC", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 70), "UMBC", font=f, fill=(220, 184, 82))
    f = font(26)
    bb = d.textbbox((0, 0), "AN HONORS UNIVERSITY", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 172), "AN HONORS UNIVERSITY", font=f,
           fill=(235, 235, 235))
    # 6 accessible
    x, y = cell(6)
    d.rectangle([x, y, x + cs, y + cs], fill=(20, 90, 170))
    f = font(150); bb = d.textbbox((0, 0), "P", font=f)
    d.text((x + 96 - (bb[2] - bb[0]) / 2, y + 50), "P", font=f, fill=(250, 250, 250))
    d.ellipse([x + 150, y + 70, x + 200, y + 120], outline=(250, 250, 250), width=10)
    # 7 crosswalk
    x, y = cell(7)
    d.rectangle([x, y, x + cs, y + cs], fill=(250, 250, 248))
    d.rectangle([x + 14, y + 14, x + cs - 14, y + cs - 14], fill=(30, 100, 180))
    d.polygon([(x + 128, y + 34), (x + 216, y + 200), (x + 40, y + 200)],
              fill=(250, 250, 248))
    for k in range(4):
        d.rectangle([x + 70 + k * 24, y + 160, x + 82 + k * 24, y + 200], fill=(30, 100, 180))
    # 8 one way
    x, y = cell(8)
    d.rectangle([x, y, x + cs, y + cs], fill=(20, 20, 20))
    d.rectangle([x + 20, y + 90, x + 236, y + 166], fill=(250, 250, 250))
    d.polygon([(x + 200, y + 60), (x + 240, y + 128), (x + 200, y + 196)],
              fill=(250, 250, 250))
    f = font(34); bb = d.textbbox((0, 0), "ONE WAY", font=f)
    d.text((x + 96 - (bb[2] - bb[0]) / 2, y + 108), "ONE WAY", font=f, fill=(20, 20, 20))
    # 9 yield
    x, y = cell(9)
    d.rectangle([x, y, x + cs, y + cs], fill=(250, 250, 248))
    d.polygon([(x + 24, y + 40), (x + 232, y + 40), (x + 128, y + 220)],
              fill=(250, 250, 250), outline=(190, 30, 30))
    d.polygon([(x + 44, y + 60), (x + 212, y + 60), (x + 128, y + 196)],
              outline=(190, 30, 30), width=10)
    # 10 geese
    x, y = cell(10)
    d.rectangle([x, y, x + cs, y + cs], fill=(214, 164, 4))
    f = font(34); bb = d.textbbox((0, 0), "CAUTION", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 44), "CAUTION", font=f, fill=(20, 20, 20))
    f = font(46); bb = d.textbbox((0, 0), "GEESE", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 104), "GEESE", font=f, fill=(20, 20, 20))
    d.polygon([(x + 128, y + 170), (x + 190, y + 220), (x + 66, y + 220)],
              fill=(20, 20, 20))
    # 11 dining
    x, y = cell(11)
    d.rectangle([x, y, x + cs, y + cs], fill=(140, 30, 40))
    f = font(46); bb = d.textbbox((0, 0), "DINING", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 40), "DINING", font=f, fill=(250, 240, 220))
    f = font(60); bb = d.textbbox((0, 0), "TRUE", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 104), "TRUE", font=f, fill=(250, 240, 220))
    f = font(60); bb = d.textbbox((0, 0), "GRIT'S", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 170), "GRIT'S", font=f, fill=(250, 240, 220))
    # 12 bike
    x, y = cell(12)
    d.rectangle([x, y, x + cs, y + cs], fill=(250, 250, 248))
    d.ellipse([x + 30, y + 120, x + 110, y + 200], outline=(20, 20, 20), width=9)
    d.ellipse([x + 146, y + 120, x + 226, y + 200], outline=(20, 20, 20), width=9)
    d.line([(x + 70, y + 160), (x + 128, y + 90), (x + 186, y + 160)], fill=(20, 20, 20), width=9)
    d.line([(x + 128, y + 90), (x + 110, y + 160)], fill=(20, 20, 20), width=9)
    # 13 no trucks
    x, y = cell(13)
    d.rectangle([x, y, x + cs, y + cs], fill=(250, 250, 250))
    d.rectangle([x + 16, y + 16, x + cs - 16, y + cs - 16], outline=(190, 30, 30), width=10)
    f = font(28); bb = d.textbbox((0, 0), "NO TRUCKS", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 40), "NO TRUCKS", font=f, fill=(30, 30, 30))
    d.rectangle([x + 60, y + 100, x + 196, y + 176], outline=(30, 30, 30), width=6)
    d.line([(x + 30, y + 220), (x + 226, y + 40)], fill=(190, 30, 30), width=9)
    # 14 event parking
    x, y = cell(14)
    d.rectangle([x, y, x + cs, y + cs], fill=(200, 160, 20))
    f = font(40); bb = d.textbbox((0, 0), "EVENT", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 40), "EVENT", font=f, fill=(20, 20, 20))
    f = font(56); bb = d.textbbox((0, 0), "PARKING", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 110), "PARKING", font=f, fill=(20, 20, 20))
    d.polygon([(x + 128, y + 176), (x + 190, y + 224), (x + 66, y + 224)], fill=(20, 20, 20))
    # 15 library
    x, y = cell(15)
    d.rectangle([x, y, x + cs, y + cs], fill=(24, 44, 78))
    f = font(36); bb = d.textbbox((0, 0), "LIBRARY", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 90), "LIBRARY", font=f, fill=(246, 240, 222))
    f = font(22); bb = d.textbbox((0, 0), "ALBIN O. KUHN", font=f)
    d.text((x + 128 - (bb[2] - bb[0]) / 2, y + 150), "ALBIN O. KUHN", font=f,
           fill=(214, 178, 74))
    im.save(os.path.join(OUT, "sign_sheet.png"))
    print("  sign_sheet.png          %dx%d" % im.size)


def cars():
    cols = {
        "car_white.png": (0.88, 0.89, 0.88),
        "car_silver.png": (0.62, 0.64, 0.66),
        "car_dark.png": (0.14, 0.15, 0.17),
        "car_red.png": (0.55, 0.10, 0.10),
        "car_blue.png": (0.12, 0.24, 0.48),
    }
    for name, c in cols.items():
        a = np.zeros((64, 64, 3))
        a[:, :] = c
        # a little panel shading so the box reads as a car
        a[:20, :] *= 0.82
        a[52:, :] *= 0.70
        save(name, a)


def main():
    print("[gentex] writing to %s" % OUT)
    facades()
    roofs()
    paving()
    grasses()
    save("grass_litter.png", leaf_litter())
    leaves()
    sign_names()
    sign_sheet()
    cars()
    print("[gentex] done")


if __name__ == "__main__":
    main()
