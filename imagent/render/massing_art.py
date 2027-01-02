"""고른 배치안(사업 파일의 geom)으로 IM 에 넣을 3차원 그림과 도면(배치·기준층 평면·단면·입면)을 그린다.

서버에는 한글 글꼴이 없어 그림 안에는 숫자·영문만 쓰고, 한글 설명은 슬라이드 글로 붙인다. 좌표는 m, x=동, y=북.
"""
from __future__ import annotations

import math
from pathlib import Path

INK, GRID, SITE, LINE, ROAD = (38, 43, 51), (205, 209, 214), (238, 240, 236), (196, 74, 48), (222, 224, 227)
FILL = {"officetel": (232, 178, 76), "housing": (226, 160, 98), "office": (110, 150, 184), "datacenter": (120, 134, 156), "hotel": (176, 132, 168), "senior": (128, 172, 142),
        "retail": (214, 116, 92), "community": (140, 178, 168)}
OPEN = (190, 214, 176)       # 저층부가 비운 자리(정원, 마당, 보행길, 광장)
CORE, HALL, UNIT = (96, 104, 116), (226, 229, 232), (246, 240, 226)
SS = 2                       # 크게 그려 줄여 계단 현상을 없앤다
BASE_H = 3.6                 # 지하 한 층 높이(그림용 분석 기본값)
SIZES = {"3d": (1500, 1000), "site": (1200, 1000), "plan": (1200, 900), "section": (1200, 900), "elev": (1200, 900)}


class _Canvas:
    def __init__(self, size):
        from PIL import Image, ImageDraw
        self.size = size
        self.im = Image.new("RGB", (size[0] * SS, size[1] * SS), "white")
        self.d = ImageDraw.Draw(self.im)

    def fit(self, pts, pad=0.09, extra=0.0):
        """점들이 다 들어오게 축척을 맞춘다. 화면 y 는 위쪽이 양수인 좌표를 받는다."""
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        w, h = max(max(xs) - min(xs), 1), max(max(ys) - min(ys), 1)
        W, H = self.im.size
        self.k = min(W * (1 - 2 * pad) / w, H * (1 - 2 * pad - extra) / h)
        self.ox = W / 2 - self.k * (max(xs) + min(xs)) / 2
        self.oy = H * (1 - extra) / 2 + self.k * (max(ys) + min(ys)) / 2

    def p(self, q):
        return self.ox + self.k * q[0], self.oy - self.k * q[1]

    def poly(self, pts, fill=None, line=INK, w=1.5):
        q = [self.p(x) for x in pts]
        if fill:
            self.d.polygon(q, fill=fill)
        if line:
            self.d.line([*q, q[0], q[1]], fill=line, width=round(w * SS), joint="curve")

    def shape(self, pts, fill, line=INK, w=1.5):
        """poly 와 같되, 가운데가 빈 윤곽에서 바깥선과 안쪽 선을 이은 자리에는 선을 긋지 않는다."""
        self.poly(pts, fill, None)
        for a, b in _rim(pts):
            self.line(a, b, line, w)

    def line(self, a, b, color=INK, w=1.5, dash=0):
        a, b = self.p(a), self.p(b)
        if not dash:
            self.d.line([a, b], fill=color, width=round(w * SS))
            return
        n = max(1, int(math.dist(a, b) / (dash * SS)))
        for i in range(0, n, 2):
            f, t = i / n, min(1, (i + 1) / n)
            self.d.line([(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)], fill=color, width=round(w * SS))

    def text(self, q, s, size=22, color=INK, anchor="mm", px=(0, 0), box=False):
        from PIL import ImageFont
        x, y = self.p(q)
        x, y, f = x + px[0] * SS, y + px[1] * SS, ImageFont.load_default(size=size * SS)
        if box:
            b = self.d.textbbox((x, y), s, font=f, anchor=anchor)
            self.d.rectangle([b[0] - 6 * SS, b[1] - 4 * SS, b[2] + 6 * SS, b[3] + 4 * SS], fill="white")
        self.d.text((x, y), s, font=f, fill=color, anchor=anchor)

    def scale_bar(self):
        """왼쪽 아래 축척자."""
        W, H = self.im.size
        m = next((v for v in (100, 50, 20, 10, 5) if v * self.k < W * 0.28), 5)
        x, y, n = 40 * SS, H - 34 * SS, m * self.k
        self.d.rectangle([x, y - 5 * SS, x + n / 2, y], fill=INK)
        self.d.rectangle([x + n / 2, y - 5 * SS, x + n, y], outline=INK, width=SS)
        from PIL import ImageFont
        self.d.text((x + n + 8 * SS, y - 3 * SS), f"{m} m", font=ImageFont.load_default(size=19 * SS), fill=INK, anchor="lm")

    def north(self, ang=0.0):
        """오른쪽 위 방위표. ang: 화면에서 북쪽이 위에서 시계 방향으로 돈 각도(라디안)."""
        W = self.im.size[0]
        c, r = (W - 62 * SS, 66 * SS), 34 * SS
        at = lambda a, k: (c[0] + math.sin(a) * r * k, c[1] - math.cos(a) * r * k)  # noqa: E731
        self.d.polygon([at(ang, 1), at(ang + 2.6, 0.72), at(ang, -0.35), at(ang - 2.6, 0.72)], fill=INK)
        from PIL import ImageFont
        self.d.text(at(ang, 1.45), "N", font=ImageFont.load_default(size=22 * SS), fill=INK, anchor="mm")

    def save(self, path: Path):
        from PIL import Image
        self.im.resize(self.size, Image.LANCZOS).save(path)


def _center(p):
    return sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p)


def _area(p):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1])) / 2


def _roads(g):
    """도로가 접한 변의 바깥 띠."""
    p, out = g["poly"], []
    for i, e in enumerate(g["edges"]):
        if (e.get("road") or 0) <= 0:
            continue
        a, b = p[i], p[(i + 1) % len(p)]
        ln = math.dist(a, b) or 1
        n, w = ((b[1] - a[1]) / ln, -(b[0] - a[0]) / ln), min(e["road"], 30)
        out.append((e["road"], [a, b, [b[0] + n[0] * w, b[1] + n[1] * w], [a[0] + n[0] * w, a[1] + n[1] * w]]))
    return out


def _rim(p):
    """윤곽의 변. 되돌아오는 변이 있는 것(가운데가 빈 저층부의 안팎을 이은 선)은 뺀다."""
    es = [(tuple(a), tuple(b)) for a, b in zip(p, p[1:] + p[:1]) if tuple(a) != tuple(b)]
    return [e for e in es if (e[1], e[0]) not in es]


def _solids(g, use):
    """[(윤곽, 아래 높이, 위 높이, 층고, 용도)]"""
    b, out = g.get("base"), []
    if b:
        i = 0
        for q in b.get("mix") or [{"use": b["use"], "floors": b["floors"]}]:      # 저층부도 층마다 용도가 다를 수 있다
            for p in b.get("parts") or [b["poly"]]:      # 둘로 나눈 저층부
                out.append((p, i * b["fh"], (i + q["floors"]) * b["fh"], b["fh"], q["use"]))
            i += q["floors"]
    for t in g["towers"]:
        for q in t["groups"]:
            out.append((q["poly"], q["z0"], q["z1"], q.get("fh") or g["floor_h"], q.get("use") or use))
    return out


def draw_3d(g, use, path):
    c, az, el = _Canvas(SIZES["3d"]), math.radians(-62), math.radians(32)       # 남동쪽 위에서 본다
    cam, right = (math.cos(az), math.sin(az)), (-math.sin(az), math.cos(az))
    pr = lambda x, y, z=0.0: (x * right[0] + y * right[1], z * math.cos(el) - (x * cam[0] + y * cam[1]) * math.sin(el))  # noqa: E731
    flat = lambda p, z=0.0: [pr(q[0], q[1], z) for q in p]  # noqa: E731
    solids, roads = _solids(g, use), _roads(g)
    c.fit([q for s in solids for z in s[1:3] for q in flat(s[0], z)] + flat(g["poly"]) + [q for _, r in roads for q in flat(r)], pad=0.05)
    for _, r in roads:
        c.poly(flat(r), ROAD, None)
    c.poly(flat(g["poly"]), SITE, INK, 1.5)
    for q in ((g.get("base") or {}).get("open") or []):
        c.poly(flat(q["poly"]), OPEN, None)
    for p, _z0, z1, _f, _u in solids:                    # 그림자(해가 남서쪽 중간 높이)
        s = z1 * 0.35
        c.poly(flat(_hull([*p, *[(q[0] + s * 0.7, q[1] + s * 0.7) for q in p]])), (212, 215, 211), None)
    depth = lambda p: max(q[0] * cam[0] + q[1] * cam[1] for q in p) + min(q[0] * cam[0] + q[1] * cam[1] for q in p)  # noqa: E731
    stacks = {}
    for s in solids:
        stacks.setdefault(round(s[1], 2) > 0 and not any(o is not s and abs(o[1]) < 0.01 and _inside(_center(s[0]), o[0]) for o in solids), []).append(s)
    for s in sorted(solids, key=lambda s: (s[1] > 0.01, s[1] if s[1] > 0.01 else 0, depth(s[0]))) if g.get("base") and g.get("below") else sorted(solids, key=lambda s: (depth(s[0]), s[1])):
        p, z0, z1, fh, u = s
        if _area(p) < 0:
            p = p[::-1]
        col = FILL.get(u, (150, 160, 170))
        for a, b in sorted(_rim(p), key=depth):             # 먼 벽부터. 가운데 정원의 안쪽 벽은 지붕과 앞쪽 벽이 가린다
            ln = math.dist(a, b) or 1
            n = ((b[1] - a[1]) / ln, -(b[0] - a[0]) / ln)
            if n[0] * cam[0] + n[1] * cam[1] <= 0.01:
                continue
            lit = 0.80 + 0.22 * max(0.0, n[0] * -0.5 + n[1] * -0.86)
            c.poly([pr(*a, z0), pr(*b, z0), pr(*b, z1), pr(*a, z1)], tuple(min(255, round(v * lit)) for v in col), INK, 1.1)
            z = z0 + fh
            while z < z1 - 0.1:
                c.line(pr(*a, z), pr(*b, z), tuple(round(v * 0.62) for v in col), 0.9)
                z += fh
        c.shape(flat(p, z1), tuple(min(255, round(v + (255 - v) * 0.3)) for v in col), INK, 1.3)
    nx, ny = pr(0, 1)
    c.north(math.atan2(nx, ny))
    c.save(path)


def _inside(q, p):
    r = False
    for a, b in zip(p, p[1:] + p[:1]):
        if (a[1] > q[1]) != (b[1] > q[1]) and q[0] < (b[0] - a[0]) * (q[1] - a[1]) / (b[1] - a[1]) + a[0]:
            r = not r
    return r


def _hull(pts):
    pts = sorted(set(map(tuple, pts)))
    def half(it):
        h = []
        for p in it:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]
    return half(pts) + half(pts[::-1])


def draw_site(g, use, path):
    c, roads = _Canvas(SIZES["site"]), _roads(g)
    c.fit(g["poly"] + [q for _, r in roads for q in r], pad=0.07)
    for w, r in roads:
        c.poly(r, ROAD, None)
        c.text(_center(r), f"{w:g} m", 21)
    c.poly(g["poly"], SITE, INK, 3)
    if g.get("line"):
        q = g["line"]
        for a, b in zip(q, q[1:] + q[:1]):
            c.line(a, b, LINE, 1.6, dash=9)
    if g.get("base"):
        b, holes = g["base"], g["base"].get("open") or []
        parts = b.get("parts") or [b["poly"]]
        for q in holes:
            c.poly(q["poly"], OPEN, None)
        for p in parts:
            c.shape(p, tuple(round(v + (255 - v) * 0.45) for v in FILL.get(b["use"], (200, 160, 150))), INK, 1.8)
        for p in parts:
            if not g.get("below") and len(_rim(p)) == len(p):      # 가운데가 빈 저층부는 이름 자리가 정원이라 층수를 쓰지 않는다
                c.text(_center(p), f"{b['floors']}F", 26)
    for t in g["towers"]:
        first = [q for q in t["groups"] if q["f0"] == 0]
        for q in t["groups"]:
            c.poly(q["poly"], FILL.get(use, (150, 160, 170)), INK, 2)
        c.text(_center(first[0]["poly"]), f"{t['floors'] + g.get('below', 0)}F", 32, box=True)
    for q in ((g.get("base") or {}).get("open") or []):
        c.text(_center(q["poly"]), f"{q['area']:,.0f} m2", 18)
    for a, b in zip(g["poly"], g["poly"][1:] + g["poly"][:1]):
        ln = math.dist(a, b)
        if ln * c.k > 90 * SS:
            n = ((b[1] - a[1]) / ln, -(b[0] - a[0]) / ln)
            c.text(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), f"{ln:.1f}", 19, px=(-n[0] * 26, n[1] * 26))
    c.north()
    c.scale_bar()
    c.save(path)


def _turn(pts, a):
    s, k = math.sin(a), math.cos(a)
    return [(q[0] * k - q[1] * s, q[0] * s + q[1] * k) for q in pts]


def _typical(t, use):
    """주자산이 처음 나오는 층의 덩어리들. 복합 탑의 아래층은 다른 자산이라 기준층으로 쓰지 않는다."""
    own = [q for q in t["groups"] if (q.get("use") or use) == use] or t["groups"]
    first = min(q["f0"] for q in own)
    return [q for q in own if q["f0"] == first]


def _main_tower(g):
    return max(g["towers"], key=lambda t: sum(abs(_area(q["poly"])) for q in t["groups"] if q["f0"] == 0))


def draw_plan(g, use, path):
    """바닥이 가장 큰 동의 기준층."""
    c, t = _Canvas(SIZES["plan"]), _main_tower(g)
    gs = _typical(t, use)
    a = -math.atan2(gs[0]["poly"][1][1] - gs[0]["poly"][0][1], gs[0]["poly"][1][0] - gs[0]["poly"][0][0])     # 긴 변을 가로로
    if math.cos(a) < -1e-6:                             # 북쪽이 아래로 가지 않게
        a += math.pi
    R = lambda p: _turn(p, a)  # noqa: E731
    c.fit([q for x in gs for q in R(x["poly"])], pad=0.1)
    for x in gs:
        c.poly(R(x["poly"]), "white", INK, 5)
    for x in gs:
        for p in x["halls"]:
            c.poly(R(p), HALL, GRID, 1)
        for p in x["units"]:
            c.poly(R(p), UNIT, INK, 1.6)
        for p in x["cores"]:
            q = R(p)
            c.poly(q, CORE, INK, 1.6)
            c.line(q[0], q[2], "white", 1)
            c.line(q[1], q[3], "white", 1)
        for q in x.get("walls") or []:
            c.poly(R(q), INK, None)
        for q in _columns(x):
            c.poly(R(q), INK, None)
        c.poly(R(x["poly"]), None, INK, 5)
    for x in gs[:1]:                                     # 가로·세로 치수
        q = R(x["poly"])
        x0, x1, y0, y1 = min(p[0] for p in q), max(p[0] for p in q), min(p[1] for p in q), max(p[1] for p in q)
        c.text(((x0 + x1) / 2, y0), f"{x1 - x0:.1f} m", 24, px=(0, 30))
        c.text((x0, (y0 + y1) / 2), f"{y1 - y0:.1f}", 24, px=(-44, 0))
    c.north(-a)
    c.scale_bar()
    c.save(path)


def _columns(group):
    """기둥 네 귀퉁이. 날개 방향(w.a)으로 놓인 sx × sy 사각형. 배치 엔진이 준 것만 그리고, 없으면 그리지 않는다."""
    a = (group.get("w") or {}).get("a") or 0.0
    k, s, out = math.cos(a), math.sin(a), []
    for q in group.get("columns") or []:
        x, y = ((q.get(n) or q.get("size") or 0.8) / 2 for n in ("sx", "sy"))
        out.append([(q["x"] + u * k - v * s, q["y"] + u * s + v * k) for u, v in ((-x, -y), (x, -y), (x, y), (-x, y))])
    return out


def _spans(p, o, d):
    """직선(o + s·d)이 다각형 p 를 지나는 구간 [(s0, s1)]"""
    n, ss = (-d[1], d[0]), []
    k = [(q[0] - o[0]) * n[0] + (q[1] - o[1]) * n[1] for q in p]
    for i, a in enumerate(p):
        b, u, v = p[(i + 1) % len(p)], k[i], k[(i + 1) % len(p)]
        if (u > 0) != (v > 0):
            f = u / (u - v)
            x = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
            ss.append((x[0] - o[0]) * d[0] + (x[1] - o[1]) * d[1])
    ss.sort()
    return list(zip(ss[::2], ss[1::2]))


def _levels(c, x, top):
    c.line((x[0] - 6, 0), (x[1] + 6, 0), INK, 3.5)
    c.line((x[1] + 9, 0), (x[1] + 9, top), INK, 1.2)
    for z in (0, top):
        c.line((x[1] + 7.6, z), (x[1] + 10.4, z), INK, 1.8)
    c.text((x[1] + 9, top / 2), f"{top:.1f} m", 23, anchor="lm", px=(10, 0))


def draw_section(g, use, path, floors_below=0):
    """바닥이 가장 큰 동을 긴 방향으로 자른 단면."""
    c, t = _Canvas(SIZES["section"]), _main_tower(g)
    p = next(q for q in t["groups"] if q["f0"] == 0)["poly"]
    core = next((k for q in t["groups"] if q["f0"] == 0 for k in q["cores"]), None)
    d0 = (p[1][0] - p[0][0], p[1][1] - p[0][1])
    ln = math.hypot(*d0) or 1
    d, o = (d0[0] / ln, d0[1] / ln), _center(core or p)
    if d[0] < -1e-6:
        d = (-d[0], -d[1])
    site, top = _spans(g["poly"], o, d), max(s[2] for s in _solids(g, use))
    x = (min(s[0] for s in site), max(s[1] for s in site))
    low = -floors_below * BASE_H
    c.fit([(x[0] - 8, low - 1), (x[1] + 26, top + 3)], pad=0.03)
    if floors_below and g.get("basement"):
        for a, b in _spans(g["basement"], o, d):
            for i in range(floors_below):
                c.poly([(a, -i * BASE_H), (b, -i * BASE_H), (b, -(i + 1) * BASE_H), (a, -(i + 1) * BASE_H)], (232, 234, 236), INK, 1.4)
                c.text((a, -(i + 0.5) * BASE_H), f"B{i + 1}", 18, anchor="lm", px=(8, 0))
    for poly, z0, z1, fh, u in _solids(g, use):
        for a, b in _spans(poly, o, d):
            n = max(1, round((z1 - z0) / fh))
            for i in range(n):
                y0, y1 = z0 + (z1 - z0) * i / n, z0 + (z1 - z0) * (i + 1) / n
                c.poly([(a, y0), (b, y0), (b, y1), (a, y1)], tuple(round(v + (255 - v) * 0.62) for v in FILL.get(u, (150, 160, 170))), INK, 1.6)
    for w in g["towers"]:
        for q in w["groups"]:
            for k in q["cores"]:
                for a, b in _spans(k, o, d):
                    c.poly([(a, q["z0"]), (b, q["z0"]), (b, q["z1"]), (a, q["z1"])], CORE, INK, 1.2)
    b = g.get("base")
    for i in range(g.get("below", 0) + t["floors"]):       # 층 번호는 두 층 걸러
        if i % 2 == 0:
            up = i - g.get("below", 0)
            q = next((q for q in t["groups"] if q["f0"] <= up < q["f0"] + q["n"]), None)
            z = (i + 0.5) * b["fh"] if b and up < 0 else q["z0"] + (up - q["f0"] + 0.5) * (q.get("fh") or g["floor_h"]) if q else t["z0"] + (up + 0.5) * g["floor_h"]
            c.text((_spans(p, o, d)[0][0], z), f"{i + 1}F", 17, anchor="rm", px=(-8, 0))
    _levels(c, x, top)
    c.save(path)


def draw_elev(g, use, path):
    """남쪽에서 본 입면."""
    c, solids = _Canvas(SIZES["elev"]), _solids(g, use)
    xs, top = [q[0] for q in g["poly"]], max(s[2] for s in solids)
    c.fit([(min(xs) - 8, -2), (max(xs) + 26, top + 3)], pad=0.03)
    for p, z0, z1, fh, u in sorted(solids, key=lambda s: -min(q[1] for q in s[0])):
        if _area(p) < 0:
            p = p[::-1]
        col = FILL.get(u, (150, 160, 170))
        for a, b in sorted(zip(p, p[1:] + p[:1]), key=lambda e: -(e[0][1] + e[1][1])):
            if b[0] - a[0] <= 0.05:                    # 남쪽을 보는 면만(반시계 윤곽에서 x 가 커지는 변)
                continue
            c.poly([(a[0], z0), (b[0], z0), (b[0], z1), (a[0], z1)], tuple(round(v + (255 - v) * 0.35) for v in col), INK, 2)
            bay = {"housing": 4.0, "officetel": 3.6, "hotel": 3.6, "senior": 4.0, "datacenter": 6.0}.get(u, 3.0)
            n, m = max(1, round((z1 - z0) / fh)), max(1, round((b[0] - a[0]) / bay))
            for i in range(n):
                y0 = z0 + (z1 - z0) * i / n
                c.line((a[0], y0), (b[0], y0), INK, 0.8)
                sill, head = (0.35, 0.62) if u == "datacenter" else (0.24, 0.84)
                for j in range(m):
                    x0, w = a[0] + (b[0] - a[0]) * j / m, (b[0] - a[0]) / m
                    c.poly([(x0 + w * 0.14, y0 + fh * sill), (x0 + w * 0.86, y0 + fh * sill), (x0 + w * 0.86, y0 + fh * head), (x0 + w * 0.14, y0 + fh * head)], (226, 235, 241), (120, 128, 138), 0.7)
    _levels(c, (min(xs), max(xs)), top)
    c.save(path)


def render(m: dict, folder: Path) -> dict[str, str]:
    """배치안(im_inputs 의 massing)의 그림을 folder 에 만들고 {종류: 파일 이름}."""
    folder.mkdir(parents=True, exist_ok=True)
    g, use, out = m["geom"], m["metrics"]["use"], {}
    for k, fn in (("3d", draw_3d), ("site", draw_site), ("plan", draw_plan), ("section", draw_section), ("elev", draw_elev)):
        p = folder / f"massing_{k}.png"
        fn(g, use, p, **({"floors_below": m["metrics"]["floors_below"]} if k == "section" else {}))
        out[k] = p.name
    return out
