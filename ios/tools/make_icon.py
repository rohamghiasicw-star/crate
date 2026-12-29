#!/usr/bin/env python3
"""Addify app icon, "1 Electric" (Konnor, Mon 28 Dec 2026): a thick white wave on electric violet.

One drawing, every file. The wave is the waveGlyph path from crate.html, with the weight and size measured in
Konnor's picture (stroke 4.0 on the 30 x 20 glyph, his 3.97; fitted to his pixels, mean error 0.3%). The ground
is his gradient read off the same picture: #8558F5 at the top to #481ED6 at the bottom.

    /usr/bin/python3 ios/tools/make_icon.py all              # writes every icon file in the repo
    /usr/bin/python3 ios/tools/make_icon.py out.png [size]   # one picture
    /usr/bin/python3 ios/tools/make_icon.py glass            # swap the iOS 26 icon to the "subtle glass" option

What "all" writes:
  ios/Addify/AppIcon.icon/            the vector icon for iOS 26 and later (Icon Composer format). iOS 26 frosts a
                                      flat PNG icon by itself: Konnor's screenshot of the 1.1 icon shows a grey, see
                                      through wave where the PNG is pure white. "glass": false keeps the wave solid.
  ios/.../AppIcon.appiconset/         1024 px PNGs: default, dark and tinted (iOS 18; iOS 16 and 17 use the default)
  android/.../mipmap-*, drawable      the adaptive icon (ground, wave, one-colour wave) and the old square and round ones
  android/store/play-icon-512.png     the Play listing
  engine/icon.svg, apple-touch-icon.png, pages/og-icon.png    the web icons (server.py /icon.svg reads the file)

PNG icons are RGB with no alpha and no rounded corners: the phone cuts the corners itself. The wave is rasterised
from its distance field, antialiased over one pixel, so the edges stay sharp at any size. numpy + Pillow only.
"""
import json
import os
import sys

import numpy as np
from PIL import Image

TOP, BOTTOM = (0x85, 0x58, 0xF5), (0x48, 0x1E, 0xD6)
WAVE = (255, 255, 255)
# dark home screens (iOS 18 and later): the same violet with the light turned down, the wave stays white
DARK_TOP, DARK_BOTTOM = (0x2E, 0x18, 0x6B), (0x14, 0x08, 0x38)
# tinted home screens: iOS reads this one as grey and puts the person's own colour on it
TINT_TOP, TINT_BOTTOM = (0x2A, 0x2A, 0x2A), (0x10, 0x10, 0x10)

# waveGlyph(), viewBox 0 0 30 20, as absolute cubic segments
SEGMENTS = [
    ((3.4, 10.0), (5.6, 1.4), (8.9, 1.4), (11.1, 10.0)),
    ((11.1, 10.0), (13.3, 18.6), (16.6, 18.6), (18.8, 10.0)),
    ((18.8, 10.0), (21.0, 1.4), (24.3, 1.4), (26.5, 10.0)),
]
STROKE = 4.0
CX, CY = 14.95, 10.0                    # the middle of the wave's own box
INK_W = (26.5 - 3.4) + STROKE           # 27.1, round ends included
WIDTH_FRAC = 0.766                      # share of the tile the wave spans: 11.7% of clear violet on each side
# Centred by eye: two humps sit above the middle and one dip below it, so a wave centred on its box looks high.
DROP_FRAC = 0.012

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))


def _at(seg, t):
    """Point and unit direction of a cubic at t (arrays)."""
    p0, p1, p2, p3 = map(np.array, seg)
    m = 1 - t
    p = (m**3)[:, None] * p0 + (3 * m * m * t)[:, None] * p1 + (3 * m * t * t)[:, None] * p2 + (t**3)[:, None] * p3
    v = (m * m)[:, None] * (p1 - p0) + (2 * m * t)[:, None] * (p2 - p1) + (t * t)[:, None] * (p3 - p2)
    return p, v / np.hypot(v[:, 0], v[:, 1])[:, None]


def _fit(p, v, tol):
    """Cubics through the points p with end directions v, split until every point is within tol."""
    n = len(p)
    arc = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    u = arc / arc[-1]
    v0, v1 = v[0], -v[-1]
    best = None
    for _ in range(12):
        m = 1 - u
        b1, b2 = 3 * m * m * u, 3 * m * u * u
        base = (m**3 + b1)[:, None] * p[0] + (b2 + u**3)[:, None] * p[-1]
        A = np.c_[(b1[:, None] * v0).ravel(), (b2[:, None] * v1).ravel()]
        k = np.linalg.lstsq(A, (p - base).ravel(), rcond=None)[0]
        c = (p[0], p[0] + k[0] * v0, p[-1] + k[1] * v1, p[-1])
        q, _d = _at(c, u)
        e = np.hypot(*(q - p).T).max()
        if best is None or e < best[0]:
            best = (e, c)
        dv = 3 * ((m * m)[:, None] * (c[1] - c[0]) + (2 * m * u)[:, None] * (c[2] - c[1]) + (u * u)[:, None] * (c[3] - c[2]))
        u = np.clip(u - ((q - p) * dv).sum(1) / np.maximum((dv * dv).sum(1), 1e-9), 0, 1)
    if best[0] <= tol or n < 12:
        return [best[1]]
    h = n // 2
    return _fit(p[:h + 1], v[:h + 1], tol) + _fit(p[h:], v[h:], tol)


def outline(r=STROKE / 2.0, tol=0.002):
    """The wave as one closed shape. A stroke with "fill" set is filled in solid by iOS 26 (ictool
    --design-generation 26, 28 Dec 2026), so the icon file carries the edge itself, never a stroke.
    Inside each bend the two edges meet in a point on the bend's own axis; what crosses it is cut off."""
    t = np.linspace(0, 1, 2001)
    up, down = [], []
    for i, seg in enumerate(SEGMENTS):
        p, v = _at(seg, t)
        nrm = np.c_[-v[:, 1], v[:, 0]]                      # points down on a wave drawn left to right
        axis = (seg[0][0] + seg[3][0]) / 2.0
        for side, out in ((-1, up), (1, down)):
            q = p + side * r * nrm
            if (side == 1) == (i % 2 == 0):                 # the inner edge: under a hump, over the dip
                a = int(np.argmax(q[:, 0] >= axis))
                mid = q[a - 1] + (q[a] - q[a - 1]) * (axis - q[a - 1][0]) / (q[a][0] - q[a - 1][0])
                left, lv = np.r_[q[:a], [mid]], v[:a + 1]
                right, rv = np.r_[[mid], q[:a][::-1] * [-1, 1] + [2 * axis, 0]], np.r_[v[:a + 1]][::-1] * [1, -1]
                out.append(_fit(left, lv, tol) + _fit(right, rv, tol))
            else:
                out.append(_fit(q, v, tol))

    def cap(c, frm, d):                                     # half a circle, from one edge round to the other
        k = 0.5522847498 * r
        c, d = np.array(c), np.array(d)
        o = (np.array(frm) - c) / r
        tip = c + d * r
        return [(c + o * r, c + o * r + d * k, tip + o * k, tip), (tip, tip - o * k, c - o * r + d * k, c - o * r)]
    first, last = _at(SEGMENTS[0], np.array([0.0]))[1][0], _at(SEGMENTS[-1], np.array([1.0]))[1][0]
    top = [c for s in up for c in s]
    bot = [tuple(c[::-1]) for s in reversed(down) for c in reversed(s)]
    return top + cap(SEGMENTS[-1][3], top[-1][3], last) + bot + cap(SEGMENTS[0][0], bot[-1][3], -first)


def path_d():
    f = lambda v: ("%.3f" % (v + 0.0)).rstrip("0").rstrip(".")
    cs = outline()
    return "M%s %s" % (f(cs[0][0][0]), f(cs[0][0][1])) + "".join(
        "C" + " ".join("%s %s" % (f(x), f(y)) for x, y in c[1:]) for c in cs) + "Z"


def polyline(n_per_seg=600):
    t = np.linspace(0.0, 1.0, n_per_seg)
    out = []
    for seg in SEGMENTS:
        p0, p1, p2, p3 = map(np.array, seg)
        m = 1 - t
        c = (m**3)[:, None] * p0 + (3 * m * m * t)[:, None] * p1 + (3 * m * t * t)[:, None] * p2 + (t**3)[:, None] * p3
        out.append(c if not out else c[1:])
    return np.concatenate(out)


def wave_alpha(n, width_frac=WIDTH_FRAC, drop_frac=DROP_FRAC):
    """Coverage (0..1) of the wave on an n x n canvas."""
    s = width_frac * n / INK_W
    r = STROKE * s / 2.0
    pts = (polyline() - [CX, CY]) * s + [n / 2.0, n / 2.0 + drop_frac * n]
    dist = np.full((n, n), np.inf)
    pad = r + 2
    for (ax, ay), (bx, by) in zip(pts[:-1], pts[1:]):
        x0, x1 = max(int(min(ax, bx) - pad), 0), min(int(max(ax, bx) + pad) + 2, n)
        y0, y1 = max(int(min(ay, by) - pad), 0), min(int(max(ay, by) + pad) + 2, n)
        if x0 >= x1 or y0 >= y1:
            continue
        ys, xs = np.mgrid[y0:y1, x0:x1]
        px, py = xs + 0.5, ys + 0.5
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = np.clip(((px - ax) * dx + (py - ay) * dy) / l2, 0.0, 1.0) if l2 else 0.0
        d = np.hypot(px - (ax + t * dx), py - (ay + t * dy))
        np.minimum(dist[y0:y1, x0:x1], d, out=dist[y0:y1, x0:x1])
    return np.clip(r - dist + 0.5, 0.0, 1.0)


def ground(n, top, bottom):
    y = ((np.arange(n) + 0.5) / n)[:, None]
    g = np.array(top, float)[None, :] * (1 - y) + np.array(bottom, float)[None, :] * y
    return np.broadcast_to(g[:, None, :], (n, n, 3))


def render(n, top=TOP, bottom=BOTTOM, width_frac=WIDTH_FRAC, drop_frac=DROP_FRAC):
    if n < 256:                                     # small sizes: drawn big, then brought down once
        k = 8
        return render(n * k, top, bottom, width_frac, drop_frac).resize((n, n), Image.LANCZOS)
    a = wave_alpha(n, width_frac, drop_frac)[:, :, None]
    out = ground(n, top, bottom) * (1 - a) + np.array(WAVE, float) * a
    return Image.fromarray(np.round(out).astype(np.uint8))      # RGB, no alpha


def wave_only(n, width_frac, drop_frac):
    """The white wave on nothing (Android's foreground layer)."""
    k = 1 if n >= 256 else 4
    a = wave_alpha(n * k, width_frac, drop_frac)
    im = np.full((n * k, n * k, 4), 255, np.uint8)
    im[:, :, 3] = np.round(a * 255).astype(np.uint8)
    im = Image.fromarray(im)                        # HxWx4 uint8 -> RGBA
    return im if k == 1 else im.resize((n, n), Image.LANCZOS)


def round_cut(im):
    n = im.size[0]
    y, x = np.mgrid[0:n, 0:n] + 0.5
    a = np.clip(n / 2.0 - np.hypot(x - n / 2.0, y - n / 2.0) + 0.5, 0, 1)
    im = im.convert("RGBA")
    im.putalpha(Image.fromarray(np.round(a * 255).astype(np.uint8)))
    return im


def hexa(c):
    return "#%02X%02X%02X" % tuple(c)


def wave_svg(size):
    s = WIDTH_FRAC * size / INK_W
    return ('<path transform="translate(%g %g) scale(%.5f) translate(%g %g)" d="%s" fill="#fff"/>'
            % (size / 2.0, size / 2.0 + DROP_FRAC * size, s, -CX, -CY, path_d()))


def full_svg(size=1024, rx=0):
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d"><defs><linearGradient id="g" x1="0" y1="0" '
            'x2="0" y2="1"><stop offset="0" stop-color="%s"/><stop offset="1" stop-color="%s"/></linearGradient></defs>'
            '<rect width="%d" height="%d"%s fill="url(#g)"/>%s</svg>\n'
            % (size, size, hexa(TOP), hexa(BOTTOM), size, size, ' rx="%g"' % rx if rx else "", wave_svg(size)))


def icon_json(glass=False):
    col = lambda c: "srgb:%.5f,%.5f,%.5f,1.00000" % tuple(v / 255.0 for v in c)
    grad = lambda t, b: {"linear-gradient": [col(t), col(b)],
                         "orientation": {"start": {"x": 0.5, "y": 0}, "stop": {"x": 0.5, "y": 1}}}
    group = {"layers": [{"fill": {"solid": "srgb:1.00000,1.00000,1.00000,1.00000"}, "glass": bool(glass),
                         "image-name": "wave.svg", "name": "wave"}],
             "shadow": {"kind": "neutral" if glass else "none", "opacity": 0.5 if glass else 0},
             "specular": bool(glass),
             "translucency": {"enabled": bool(glass), "value": 0.3 if glass else 0}}
    return {"fill-specializations": [{"value": grad(TOP, BOTTOM)},
                                     {"appearance": "dark", "value": grad(DARK_TOP, DARK_BOTTOM)}],
            "groups": [group], "supported-platforms": {"squares": ["iOS"]}}


ICON = os.path.join(REPO, "ios", "Addify", "AppIcon.icon")


def write_icon_bundle(dest=ICON, glass=False):
    os.makedirs(os.path.join(dest, "Assets"), exist_ok=True)
    with open(os.path.join(dest, "icon.json"), "w") as fh:
        json.dump(icon_json(glass), fh, indent=2, sort_keys=True)
        fh.write("\n")
    with open(os.path.join(dest, "Assets", "wave.svg"), "w") as fh:
        fh.write('<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">%s</svg>\n'
                 % wave_svg(1024))
    print("wrote", os.path.relpath(dest, REPO) if dest.startswith(REPO) else dest)


def write_all():
    def save(im, *rel):
        p = os.path.join(REPO, *rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        im.save(p, "PNG", optimize=True)
        print("wrote", os.path.relpath(p, REPO), im.size[0], im.mode)

    # iPhone
    write_icon_bundle()
    s = ("ios", "Addify", "Assets.xcassets", "AppIcon.appiconset")
    save(render(1024), *s, "AppIcon-1024.png")
    save(render(1024, DARK_TOP, DARK_BOTTOM), *s, "AppIcon-1024-dark.png")
    save(render(1024, TINT_TOP, TINT_BOTTOM), *s, "AppIcon-1024-tinted.png")
    img = lambda name, look=None: dict({"filename": name, "idiom": "universal", "platform": "ios", "size": "1024x1024"},
                                       **({"appearances": [{"appearance": "luminosity", "value": look}]} if look else {}))
    with open(os.path.join(REPO, *s, "Contents.json"), "w") as fh:
        json.dump({"images": [img("AppIcon-1024.png"), img("AppIcon-1024-dark.png", "dark"),
                              img("AppIcon-1024-tinted.png", "tinted")],
                   "info": {"author": "xcode", "version": 1}}, fh, indent=2, sort_keys=True)
        fh.write("\n")

    # Android: the launcher shows the middle 72 of the 108 dp, so the wave is 72/108 of its size on the tile
    res = ("android", "app", "src", "main", "res")
    for name, k in (("mdpi", 1), ("hdpi", 1.5), ("xhdpi", 2), ("xxhdpi", 3), ("xxxhdpi", 4)):
        save(wave_only(int(108 * k), WIDTH_FRAC * 72 / 108, DROP_FRAC * 72 / 108), *res, "mipmap-" + name, "ic_launcher_foreground.png")
        sq = render(int(48 * k))
        save(sq, *res, "mipmap-" + name, "ic_launcher.png")
        save(round_cut(render(int(48 * k), width_frac=WIDTH_FRAC * 0.94)), *res, "mipmap-" + name, "ic_launcher_round.png")
    save(render(512), "android", "store", "play-icon-512.png")

    # the web page: browser tab, Add to Home Screen, shared links
    with open(os.path.join(REPO, "engine", "icon.svg"), "w") as fh:
        fh.write(full_svg(512, rx=112))
    print("wrote engine/icon.svg")
    save(render(180), "engine", "apple-touch-icon.png")
    save(render(256), "engine", "pages", "og-icon.png")


if __name__ == "__main__":
    dest = sys.argv[1] if len(sys.argv) > 1 else "all"
    if dest == "all":
        write_all()
    elif dest == "glass":
        write_icon_bundle(glass=True)
    else:
        size = int(sys.argv[2]) if len(sys.argv) > 2 else 1024
        render(size).save(dest, "PNG", optimize=True)
        print("wrote", dest, size)
