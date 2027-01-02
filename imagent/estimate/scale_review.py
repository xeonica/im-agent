"""규모검토 — 대지에 실제로 올릴 수 있는 규모를 따져 사업수지 입력(용적률·층수)과 맞춘다.

순서
1) 상한: 건폐율(입력 → 고시 → 서울 조례·시행령, 면적 가중), 용적률(모델이 쓰는 값), 최고높이(입력 → 고시)
2) 층별 바닥면적: 층마다 건폐율 한도와 일조 사선(건축법 제61조 제1항) 안쪽 면적 중 작은 값을 용적률이 찰 때까지 쌓는다
3) 대안 비교(건폐율 100%·75%·50% 사용), 주차 대수, 조경·공개공지 면적

원칙
- 필지 윤곽(지적도, deal.meta["site_shape"])이 있을 때만 결과를 모델에 넣는다. 그것도 용적률이 '조례·법정 상한 추정'일 때만 낮춘다.
  사용자·고시 용적률은 바꾸지 않고 검토 메모로 알린다. 윤곽이 없으면 정사각형 대지로 본 참고 계산이다.
- 공동주택 채광방향 높이제한·동간거리, 가로구역별 높이, 건축선·도로 사선, 지구단위계획 지침은 계산하지 않는다(LIMITS_NOTE).
"""
from __future__ import annotations

import copy
import logging
import math

from ..facts import Fact

NUMERIC_OPTIONS = {      # assumptions 에 넣을 수 있는 선택 입력(모델 SPEC 과 별개): 이름 → (단위, 설명)
    "bcr_pct": ("%", "규모검토: 적용 건폐율(비우면 고시 → 조례·시행령 상한)"),
    "height_limit_m": ("m", "규모검토: 최고높이(비우면 고시 값, 둘 다 없으면 높이 제한 없이 계산하고 확인 필요로 표시)"),
    "floor_height_m": ("m", "규모검토: 층고(비우면 용도별 분석 기본값)"),
}
LIMITS_NOTE = ("공동주택 채광방향 높이제한·동간거리, 가로구역별 최고높이, 건축선 후퇴, 지구단위계획 지침, 북쪽 대지의 용도지역은 "
               "반영하지 않은 개략 검토 — 건축사 검토로 확정")
COVERAGE = (("건폐율 최대", 1.0), ("중간", 0.75), ("타워형", 0.5))      # 대안: 건폐율 한도 중 쓰는 비율(분석 기본값)
COLUMNS = 400            # 필지를 남북 방향 띠로 나누는 수
MAX_FLOORS = 150         # 용적률 입력이 터무니없이 커도 계산이 끝나게 하는 안전 한도
EPS = 1e-6


def daylight_setback(z: float) -> float:
    """높이 z(m)인 부분을 정북 인접 대지경계선에서 띄우는 거리(건축법 제61조 제1항, 2026-11-12 시행)."""
    if z <= 10 + EPS:
        return 1.5
    if z <= 17 + EPS:
        return 5.0
    return z / 2


# ---------------------------------------------------------------- 필지 윤곽 → 남북 띠
def _spans(ring, x, rest=()):
    """세로선 x 가 필지 안을 지나는 구간. rest 는 같은 필지의 나머지 고리(구멍, 떨어진 조각)라 구멍 안은 빠진다."""
    ys = []
    for r in (ring, *rest):
        for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1]):
            if (x1 > x) != (x2 > x):
                ys.append(y1 + (x - x1) * (y2 - y1) / (x2 - x1))
    ys.sort()
    return list(zip(ys[::2], ys[1::2]))


def _merge(spans, gap):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1] + gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def strips(rings, open_rings=(), n: int = COLUMNS, housing: bool = False, open_rest=()):
    """[(폭, 남쪽 끝, 북쪽 끝, 일조 기준선)] — 단위 m. 북쪽에 도로·하천·공원 필지가 붙어 있으면 그 건너편 경계가 기준선,
    공동주택(housing)은 그 중심선이 기준선(시행령 제86조 제6항).
    open_rest 는 open_rings 와 같은 순서로 그 필지의 나머지 고리. 도로 필지는 블록을 둘러싼 그물 모양이 많아 구멍을 빼야 한다."""
    pts = [p for r in rings for p in r]
    lon0, lat0 = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110540
    loc = lambda r: [((p[0] - lon0) * kx, (p[1] - lat0) * ky) for p in r]  # noqa: E731
    rs, ops = [loc(r) for r in rings], [loc(r) for r in open_rings]
    rests = [[loc(r) for r in rest] for rest in open_rest] or [[]] * len(ops)
    x0, x1 = min(p[0] for r in rs for p in r), max(p[0] for r in rs for p in r)
    w = (x1 - x0) / n
    out = []
    for i in range(n):
        x = x0 + (i + 0.5) * w
        pub = _merge([s for r, rest in zip(ops, rests) for s in _spans(r, x, rest)], 0.5)
        for a, b in _merge([s for r in rs for s in _spans(r, x)], 0.5):
            far = next((e for s, e in pub if s <= b + 0.5 and e > b), b)
            out.append((w, a, b, (b + far) / 2 if housing else far))
    return out


def square_strips(area: float):
    s = math.sqrt(area)
    return [(s, 0.0, s, s)]


def strip_area(st) -> float:
    return sum(w * (b - a) for w, a, b, _ in st)


def floor_limit(st, z: float, daylight: bool, margin: float) -> float:
    """높이 z 인 층을 놓을 수 있는 최대 바닥면적(대지경계 이격 margin, 일조 사선)."""
    tot = 0.0
    for w, a, b, far in st:
        top = b - margin
        if daylight:
            top = min(top, far - daylight_setback(z))
        tot += w * max(top - (a + margin), 0.0)
    return tot


def stack(st, site: float, bcr_pct: float, far_pct: float, fh: float, height: float | None, daylight: bool,
          margin: float, min_plate: float) -> dict:
    """층을 아래부터 쌓는다. 멈춘 이유(stop): 용적률 | 최고높이 | 일조 사선 | 대지 모양."""
    k_area = site / strip_area(st)
    target, cap = site * far_pct / 100, site * bcr_pct / 100
    plates, gfa, stop = [], 0.0, "용적률"
    while gfa < target - EPS:
        if len(plates) >= MAX_FLOORS:
            stop = f"{MAX_FLOORS}층"
            break
        z = (len(plates) + 1) * fh
        if height and z > height + EPS:
            stop = "최고높이"
            break
        room = floor_limit(st, z, daylight, margin) * k_area
        if min(room, cap) < min_plate:
            stop = "일조 사선" if daylight else "대지 모양"
            break
        a = min(room, cap, target - gfa)
        plates.append(a)
        gfa += a
    return {"plates": plates, "gfa": gfa, "far": gfa / site * 100, "floors": len(plates), "height": len(plates) * fh,
            "stop": stop, "plate": plates[0] if plates else 0.0}


# ---------------------------------------------------------------- 딜에서 입력 읽기
def _v(x):
    return x.value if isinstance(x, Fact) else x


def _zones(deal):
    out = []
    for r in (deal.table("parcels") or {}).get("rows") or []:
        z, a = _v(r.get("zoning")), _v(r.get("area"))
        if z and isinstance(a, (int, float)) and a > 0:
            out.append((str(z).replace(" ", ""), a))
    return out


def _seoul(est) -> bool:
    from .estimator import region_of
    return region_of(est.deal.meta.get("address") or est.deal.val("site.address_input"))["sido"] == "서울"


def _bcr(est, zones, seoul):
    """(건폐율 상한 %, 근거, 입력 경로)."""
    d = est.deal
    for p, why in (("assumptions.bcr_pct", "입력값"), ("planning.bcr_max_pct", "고시·계획 값")):
        if d.val(p):
            return d.val(p), why, [p]
    table = est.SEOUL_BCR if seoul else est.LAW_BCR
    hit = [(a, est._zone_lim(table, z)[1]) for z, a in zones]
    if not hit or any(v is None for _, v in hit):
        return None, None, []
    est._src("SEOUL_BCR_ORDINANCE" if seoul else "LAW_BCR_LIMIT")
    v = sum(a * b for a, b in hit) / sum(a for a, _ in hit)
    return round(v, 2), ("서울시 조례 제44조" if seoul else "국토계획법 시행령 제84조 상한(시·군 조례가 더 낮을 수 있음)"), ["tables.parcels"]


def guarded(est, step) -> bool:
    """규모검토는 부가 기능이다. 계산이 실패하면 고치던 추정값과 표를 되돌리고 검토 메모에 남긴 뒤 IM 제작을 계속한다."""
    d = est.deal
    facts = {k: copy.deepcopy(d.facts[k]) for k in ("estimates", "scale") if k in d.facts}
    tables_, n, scale = dict(d.tables), len(d.review), getattr(est, "scale", None)
    try:
        step(est)
        return True
    except Exception as e:      # noqa: BLE001 — 무엇이 틀렸든 IM 을 멈추지 않는다
        for k in ("estimates", "scale"):
            d.facts.pop(k, None)
        d.facts.update(facts)
        d.tables.clear()
        d.tables.update(tables_)
        del d.review[n:]
        est.scale = scale if step is not envelope else None
        logging.getLogger(__name__).warning("규모검토 실패", exc_info=True)
        d.review.append({"path": "scale", "kind": "규모검토", "reason": f"규모검토 계산이 실패해 빼고 만듦({type(e).__name__}). 연면적과 층수는 용도지역 상한으로 추정한 값이라 확인 필요"})
        return False


def envelope(est):
    """상한과 층별 규모를 계산하고, 조건이 맞으면 추정 용적률·지상 층수를 고친다. 결과는 est.scale 에 남긴다."""
    from .estimator import NOTE, bench
    from .. import sectors
    d = est.deal
    est.scale = None
    for t in ("scale_limits", "scale_options", "scale_floors"):
        d.tables.pop(t, None)
    d.facts.pop("scale", None)
    for t in MASSING_TABLES:
        d.tables.pop(t, None)
    if d.meta.get("massing"):            # 사업 파일에서 고른 배치안이 있으면 개략 계산 대신 그 안을 쓴다
        return
    if "far_pct" not in est.spec or sectors.get(d.meta.get("sector")).track != "development":
        return
    site = est.value("site_area_m2")
    far = est.value("far_pct")
    if far is None and site and est.known("gfa_above_m2"):
        far = est.known("gfa_above_m2") / site * 100
    zones, seoul = _zones(d), _seoul(est)
    bcr, bcr_why, bcr_in = _bcr(est, zones, seoul)
    if not (site and far and bcr):
        return
    c = bench()["scale_review"]
    kind = est.cost_kind if est.cost_kind in c["floor_height_m"] else est.kind
    fh = d.val("assumptions.floor_height_m") or c["floor_height_m"].get(kind)
    if not fh:
        return
    height = d.val("assumptions.height_limit_m") or d.val("planning.height_max_m")
    resi = sum(a for z, a in zones if "전용주거" in z or "일반주거" in z)
    daylight = bool(zones) and resi >= sum(a for _, a in zones) / 2
    shape = d.meta.get("site_shape")
    real = bool(shape) and abs(shape["area_m2"] / site - 1) <= 0.1
    st = strips(shape["rings"], [o["ring"] for o in shape["open"]], housing=kind == "housing",
                open_rest=[o.get("rest") or [] for o in shape["open"]]) if real else square_strips(site)
    opts = [dict(stack(st, site, bcr * r, far, fh, height, daylight, c["boundary_margin_m"], c["min_plate_m2"]),
                 name=n, bcr=bcr * r) for n, r in COVERAGE]
    best = max(opts, key=lambda o: round(o["gfa"], 1))        # 같으면 건폐율을 많이 쓰는 앞쪽 안
    est.scale = {"site": site, "far": far, "bcr": bcr, "bcr_why": bcr_why, "fh": fh, "height": height, "kind": kind,
                 "daylight": daylight, "real": real, "opts": opts, "best": best, "seoul": seoul, "zones": zones,
                 "strips": st, "inputs": [est._path("site_area_m2"), est._path("far_pct"), *bcr_in, "tables.parcels"]}
    if not real or not best["floors"]:
        return
    from ..collect.zone_parcels import zone_flag
    short = best["gfa"] < site * far * 0.995 / 100
    if short and est.known("far_pct") is None and est.known("gfa_above_m2") is None and not zone_flag(d):
        old = d.get("estimates.far_pct")
        new = math.floor(best["far"] * 10) / 10
        row = next(r for r in est.rows if r["name"] == "far_pct")
        basis = (f"규모검토: {best['stop']} 때문에 용적률 상한 {far:,.1f}%를 다 쓰지 못하고 {new:,.1f}%까지 가능"
                 f"(필지 윤곽 기준 개략 계산) — 상한 근거: {row['basis']}")
        f = Fact.model(new, "%", ["site.parcels_area_m2", "tables.parcels"], NOTE + basis)
        f.status = "review"
        d.set("estimates.far_pct", f)
        row.update(value=f, basis=basis, src="MODEL")
        est.scale["fed"] = (old.value, new)
        d.review.append({"path": "estimates.far_pct", "kind": "규모검토",
                         "reason": f"{best['stop']} 때문에 용적률 상한 {far:,.1f}% 대신 {new:,.1f}%를 사업수지에 씀 — "
                                   "용적률을 직접 넣으면 그 값이 우선"})
    elif short:
        d.review.append({"path": est._path("far_pct"), "kind": "규모검토",
                         "reason": f"적용 용적률 {far:,.1f}%는 개략 규모검토로 {best['far']:,.1f}%까지만 들어감(멈춘 이유: {best['stop']}) — "
                                   "입력·고시 값이라 바꾸지 않음, 설계 검토 필요"})
    if "floors_above" in est.spec:
        est.put("floors_above", best["floors"], "층", "MODEL",
                f"규모검토 '{best['name']}' 안: 층당 최대 {best['plate']:,.0f}㎡, 층고 {fh:g}m(층수·층고는 설계안으로 바꿀 것)",
                ["site.parcels_area_m2", "tables.parcels"])


# ---------------------------------------------------------------- 주차·조경·표
def parking(est, gfa_above: float):
    """(대수, 기준 문구, 입력 경로). 근거가 모자라면 대수는 None."""
    from .estimator import bench
    s, c = est.scale, bench()["scale_review"]
    where = "seoul" if s["seoul"] else "law"
    sector = est.deal.meta.get("sector")
    use = "senior" if sector == "dev_senior_housing" else s["kind"]
    rate = c["parking_m2_per_space"].get(use)
    if rate:
        est._src("SEOUL_PARKING_ORDINANCE" if s["seoul"] else "PARKING_ACT_TABLE1")
        m2 = rate[where]
        return math.floor(gfa_above / m2 + 0.5), f"지상 연면적 {m2:g}㎡당 1대({rate['use']})", s["inputs"]
    ns = est.value("units_small") if "units_small" in est.spec else None
    nl = est.value("units_large") if "units_large" in est.spec else None
    if not (ns or nl):
        return None, "세대·호실 수가 있어야 계산", []
    est._src("HOUSING_PARKING_RULE")
    er = 1.0 if sector == "dev_officetel" else bench()["constants"]["housing_excl_ratio_pct"]["value"] / 100
    tot, rates, ins = 0.0, [], []
    for n, k in ((ns, "small"), (nl, "large")):
        if not n:
            continue
        ex = (est.value(f"area_{k}_m2") or 0) * er
        if not ex:
            return None, "세대·호실 면적이 있어야 계산", []
        r = housing_rate(ex, s["seoul"])
        tot += n * r
        rates.append(f"{r:.2f}대")
        ins += [est._path(f"units_{k}"), est._path(f"area_{k}_m2")]
    tail = "" if s["seoul"] else " — 세대당 최소 대수만 적용, 지역별 면적 기준은 확인 필요"
    return math.floor(tot + 0.5), "세대당 " + "·".join(rates) + tail, ins


def housing_rate(excl: float, seoul: bool) -> float:
    """세대당 주차 대수: 서울 = max(전용 75㎡(85㎡ 초과는 65㎡)당 1대, 조례 최소), 그 밖 = 세대당 최소."""
    if not seoul:
        return 0.7 if excl <= 60 else 1.0
    floor = 0.5 if excl <= 30 else 0.8 if excl <= 60 else 1.0
    return max(excl / (75 if excl <= 85 + EPS else 65), floor)


def landscape_pct(site: float, gfa_total: float, zones) -> float:
    """서울시 건축 조례 대지 안의 조경 비율(%)."""
    if site < 200 or any("녹지" in z for z, _ in zones):
        return 0.0
    if site < 300 or gfa_total < 1000:
        return 5.0
    return 10.0 if gfa_total < 2000 else 15.0


def tables(est):
    """규모검토 표·값(scale.*). 주차는 세대수 추정이 끝난 뒤라야 해서 envelope 와 나눠 부른다."""
    from .estimator import bench
    if est.deal.meta.get("massing"):
        massing_tables(est.deal)
        return
    s = getattr(est, "scale", None)
    if not s:
        return
    d, best, c = est.deal, s["best"], bench()["scale_review"]
    ins = s["inputs"]

    def m(v, unit, nd=1, src=None, note=None):
        f = Fact.model(None if v is None else round(v, nd) if nd else int(round(v)), unit, src or ins, note)
        if v is not None:
            f.status = "review"
        return f
    tot, above = est._gfa()
    above = above or best["gfa"]
    n_park, park_why, park_in = parking(est, above)
    park_m2 = n_park * c["parking_area_m2"]["value"] if n_park is not None else None
    put = lambda k, *a, **kw: d.set(f"scale.{k}", m(*a, **kw))  # noqa: E731
    put("bcr_limit_pct", s["bcr"], "%", 2)
    put("far_limit_pct", s["far"], "%", 2)
    put("far_pct", best["far"], "%")
    put("gfa_above_m2", best["gfa"], "㎡")
    put("floors", best["floors"], "층", 0)
    put("height_m", best["height"], "m")
    put("plate_m2", best["plate"], "㎡")
    put("parking_spaces", n_park, "대", 0, park_in or None, None if n_park is not None else park_why)
    d.set("scale.limits_note", Fact.model(LIMITS_NOTE.replace("반영하지 않은", "미반영한"), None, ins))
    d.set("scale.binding", Fact.model(best["stop"], None, ins, "층을 더 쌓지 못한 이유"))
    d.set("scale.basis", Fact.model("필지 윤곽(지적도)" if s["real"] else "정사각형 대지로 가정한 참고 계산", None, ins))

    rows = [
        {"item": "건폐율(%)", "limit": m(s["bcr"], "%", 2), "plan": m(best["plate"] / s["site"] * 100, "%", 2), "verdict": "충족",
         "basis": s["bcr_why"]},
        {"item": "용적률(%)", "limit": m(s["far"], "%", 2), "plan": m(best["far"], "%", 2),
         "verdict": "상한까지 사용" if best["stop"] == "용적률" else f"상한 미달({best['stop']})",
         "basis": "사업수지에 쓰는 상한" + (" — 규모검토 결과로 낮춰 반영" if s.get("fed") else "")},
        {"item": "높이(m)", "limit": m(s["height"], "m", 1, None, "고시·입력 최고높이 없음"), "plan": m(best["height"], "m"),
         "verdict": "충족" if s["height"] else "확인 필요",
         "basis": f"층고 {s['fh']:g}m × 층수" + ("" if s["height"] else ". 가로구역별 최고높이·고도지구 확인 필요")},
        {"item": "일조 사선(정북)", "limit": "-", "plan": "-",
         "verdict": "적용" if s["daylight"] else "해당 없음",
         "basis": "건축법 제61조: 높이 10m까지 1.5m, 17m까지 5m, 그 위는 높이의 절반을 띄움" if s["daylight"]
         else "전용·일반주거지역이 아님" if s["zones"] else "용도지역 확인 필요"},
    ]
    if s["daylight"]:
        est._src("BUILDING_ACT_61")
    if not s["zones"]:
        rows[-1]["verdict"] = "확인 필요"
    below = tot - above if tot else None
    ok_park = None if park_m2 is None or below is None else park_m2 <= below
    rows.append({"item": "주차(대)", "limit": m(n_park, "대", 0, park_in or None, park_why),
                 "plan": "-",
                 "verdict": "확인 필요" if ok_park is None else "지하 면적 이내" if ok_park else "지하 면적 부족",
                 "basis": park_why})
    if ok_park is False:
        d.review.append({"path": "tables.scale_limits", "kind": "규모검토",
                         "reason": f"법정 주차 {n_park:,}대에 필요한 면적 약 {park_m2:,.0f}㎡(대당 {c['parking_area_m2']['value']}㎡ 가정)가 "
                                   f"모델의 지하·용적률 제외 면적 {below:,.0f}㎡보다 큼 — 지하 연면적 비율과 공사비가 적게 잡혔을 수 있음"})
    if s["seoul"]:
        pct = landscape_pct(s["site"], tot or best["gfa"], s["zones"])
        est._src("SEOUL_LANDSCAPE_ORDINANCE")
        rows.append({"item": "조경 면적(㎡)", "limit": m(s["site"] * pct / 100, "㎡"), "plan": "-",
                     "verdict": "확인 필요", "basis": f"대지의 {pct:g}%(서울시 건축 조례, 현행 비율 확인 필요)"})
    if s["kind"] in ("office", "retail", "hotel") and (tot or best["gfa"]) >= 5000:
        rows.append({"item": "공개공지(㎡)", "limit": m(s["site"] * 0.1, "㎡"), "plan": "-",
                     "verdict": "확인 필요", "basis": "대지의 10%로 계산(바닥면적 5,000㎡ 이상 업무·판매·숙박)"})
    d.set_table("scale_limits", "규제별 검토", [
        {"key": "item", "label": "항목", "w": 1.1}, {"key": "limit", "label": "기준", "w": 0.9},
        {"key": "plan", "label": "검토안", "w": 0.9}, {"key": "verdict", "label": "판정", "w": 1.3},
        {"key": "basis", "label": "근거", "w": 2.8}], rows, note=LIMITS_NOTE)
    d.set_table("scale_options", "배치 대안 비교", [
        {"key": "name", "label": "대안", "w": 1.2}, {"key": "bcr", "label": "건폐율(%)", "fmt": ".1f"},
        {"key": "plate", "label": "기준층(㎡)", "fmt": ",.1f"}, {"key": "floors", "label": "층수", "fmt": ",.0f"},
        {"key": "height", "label": "높이(m)", "fmt": ",.1f"}, {"key": "gfa", "label": "지상 연면적(㎡)", "fmt": ",.1f", "w": 1.3},
        {"key": "far", "label": "용적률(%)", "fmt": ",.1f"}, {"key": "stop", "label": "규모를 정한 제한", "w": 1.3}],
        [{"name": o["name"] + (" (채택)" if o is best else ""), "bcr": m(o["plate"] / s["site"] * 100, "%"),
          "plate": m(o["plate"], "㎡"), "floors": m(o["floors"], "층", 0), "height": m(o["height"], "m"),
          "gfa": m(o["gfa"], "㎡"), "far": m(o["far"], "%"), "stop": o["stop"]} for o in s["opts"]])
    groups = []
    for i, a in enumerate(best["plates"], 1):
        if groups and abs(groups[-1][2] - a) < 0.05:
            groups[-1][1] = i
        else:
            groups.append([i, i, a])
    if len(groups) > MAX_FLOOR_ROWS:                       # 층마다 면적이 다르면 뒤쪽은 한 줄로 합친다
        head, tail = groups[:MAX_FLOOR_ROWS - 1], groups[MAX_FLOOR_ROWS - 1:]
        groups = head + [[tail[0][0], tail[-1][1], sum((g[1] - g[0] + 1) * g[2] for g in tail)
                          / (tail[-1][1] - tail[0][0] + 1)]]
    d.set_table("scale_floors", "층별 바닥면적(채택안)", [
        {"key": "zone", "label": "층"}, {"key": "area", "label": "층당 평균(㎡)", "fmt": ",.1f"},
        {"key": "sum", "label": "소계(㎡)", "fmt": ",.1f"}],
        [{"zone": f"{a}층" if a == b else f"{a}~{b}층", "area": m(v, "㎡"), "sum": m(v * (b - a + 1), "㎡")}
         for a, b, v in groups])


MAX_FLOOR_ROWS = 10
MASSING_TABLES = ("scale_uses", "scale_checks")
FORM = {"bar": "일자형", "ell": "ㄱ자형", "tower": "타워형", "box": "큰 한 덩어리", "u": "ㄷ자형", "slab": "편복도형", "mix": "혼합형"}


def massing_tables(d):
    """사업 파일에서 고른 3차원 배치안(meta.massing) → 같은 규모검토 표와 값. 면적·층수·주차는 배치안 그대로다."""
    from .asset_rules import M2_PER_PY, parts, table
    A, g, m = table()["assets"], d.meta["massing"], d.meta["massing"]["metrics"]

    def fact(v, unit, nd=1, note=None):
        if v is None:
            return Fact.blank(unit=unit, note=note)
        return Fact(value=round(v, nd) if nd else int(round(v)), unit=unit, source_id="SCALE_REVIEW", method="human", status="review", note=note)
    put = lambda k, *a, **kw: d.set(f"scale.{k}", fact(*a, **kw))  # noqa: E731
    lim = {k: (v or {}).get("value") or None for k, v in g["limits"].items()}
    cap = lim["far"] or m["limit_far"]
    full = m["far"] >= cap * 0.985
    plate = (m["foot"] if not m.get("base_gfa") else m["tower_gfa"] / max(1, m["floors"] - m["base_floors"]))
    for k, v, u, n in (("bcr_limit_pct", lim["bcr"] or m["limit_bcr"], "%", 2), ("far_limit_pct", cap, "%", 2), ("far_pct", m["far"], "%", 1), ("gfa_above_m2", m["gfa_above"], "㎡", 1), ("floors", m["floors"], "층", 0),
                       ("height_m", m["height"], "m", 1), ("plate_m2", plate, "㎡", 1), ("parking_spaces", m["cars"], "대", 0), ("count", m["count"], "동", 0), ("bcr_pct", m["bcr"], "%", 1), ("floors_below", m["floors_below"], "층", 0), ("gfa_total_m2", m["gfa_total"], "㎡", 1)):
        put(k, v, u, n)
    text = lambda v, why=None: Fact(value=v, source_id="SCALE_REVIEW", method="human", status="review", note=why)  # noqa: E731
    d.set("scale.binding", text("용적률" if full else f"층수 {lim['floors']}층" if lim.get("floors") and m["floors"] >= lim["floors"] else "용적률을 다 쓰지 않은 안", "규모를 정한 제한"))
    d.set("scale.basis", text("면적만 맞춘 대지(실제 윤곽 확인 필요)" if g.get("guess") else "대지 윤곽 기준 3차원 배치"))
    d.set("scale.limits_note", text("가로구역별 최고높이와 지구단위계획 지침 중 사업 파일에 없는 내용은 반영하지 않은 개략 검토. 건축사 검토로 확정 필요" + "".join(". " + n for n in (g.get("notes") or []) if "0원으로 계산" in n)))
    d.set("scale.scheme", text(f"{g['id']}안({FORM.get(m['form'], m['form'])} {m['count']}개 동)" + ("" if g["by"] == "person" else ", 검토자 선택 전")))
    src = lambda k: ((g["limits"].get(k) or {}).get("source") or "용도지역 상한") + ("" if (g["limits"].get(k) or {}).get("status") == "confirmed" else " (원문 확인 전)")  # noqa: E731
    rows = [{"item": "건폐율(%)", "limit": fact(lim["bcr"] or m["limit_bcr"], "%", 2), "plan": fact(m["bcr"], "%", 1), "verdict": "충족", "basis": src("bcr")},
            {"item": "용적률(%)", "limit": fact(cap, "%", 2), "plan": fact(m["far"], "%", 1), "verdict": "상한까지 사용" if full else "여유 있음", "basis": src("far")},
            {"item": "높이(m)", "limit": fact(lim["height"], "m", 1, "최고높이 제한을 받지 않음"), "plan": fact(m["height"], "m", 1), "verdict": "충족" if lim["height"] else "제한 없음" if (g["limits"].get("height") or {}).get("status") == "confirmed" else "확인 필요",
             "basis": src("height") if g["limits"].get("height", {}).get("source") else "최고높이 제한을 찾지 못해 제한 없이 계산"},
            *([{"item": "층수(층)", "limit": fact(lim["floors"], "층", 0), "plan": fact(m["floors"], "층", 0), "verdict": "충족" if m["floors"] <= lim["floors"] else "초과", "basis": src("floors")}] if lim.get("floors") else []),
            {"item": "주차(대)", "limit": fact(m["cars"], "대", 0), "plan": fact(None if m.get("park_short") else (m.get("stalls") or 0) * m["floors_below"], "대", 0, "법정 대수를 도면에 그려 내지 못함"),
             "verdict": "주차 못 채움" if m.get("park_short") else f"지하 {m['floors_below']}개 층" + (", 기계식" if m.get("mech") else ", 자동차용 승강기" if m.get("park_kind") == "lift" else ""), "basis": " · ".join(
                f"{A.get(p['use'], {}).get('label', p['use'])} " + (f"{p['rate']:g}㎡당 1대" if p["unit"] == "㎡" else f"{p['unit']}당 {p['rate']:g}대") for p in g["parking"])},
            *([{"item": "피난", "limit": text("계단 수와 보행거리"), "plan": text("기준 미달"), "verdict": "피난 기준 못 채움", "basis": str(m.get("escape_why") or "계단과 복도를 다시 잡아야 함")[:120]}] if m.get("escape_short") else [])]
    d.set_table("scale_limits", "규제별 검토", [
        {"key": "item", "label": "항목", "w": 1.0}, {"key": "limit", "label": "기준", "w": 0.9}, {"key": "plan", "label": "검토안", "w": 0.9},
        {"key": "verdict", "label": "판정", "w": 1.2}, {"key": "basis", "label": "근거", "w": 2.8}], rows, note="개략 검토. 건축사 검토로 확정", source_id="SCALE_REVIEW")
    opts = [{"name": f"{o['id']}안" + (" (채택)" if o["id"] == g["id"] else ""), "form": f"{FORM.get(q['form'], q['form'])} {q['count']}동", "floors": fact(q["floors"], "층", 0), "gfa": fact(q["gfa_above"], "㎡", 0),
             "far": fact(q["far"], "%", 1), "bcr": fact(q["bcr"], "%", 1), "cars": fact(q["cars"], "대", 0),
             "margin": Fact.model(None if f["margin_pct"] is None else round(f["margin_pct"], 1), "%", ["deal.name"], "단가나 토지비를 몰라 계산하지 못함" if f["margin_pct"] is None else None)}
            for o in g["options"] for q, f in [(o["metrics"], o["feas"])]]
    d.set_table("scale_options", "배치 대안 비교", [
        {"key": "name", "label": "대안", "w": 1.2}, {"key": "form", "label": "배치", "w": 1.3}, {"key": "floors", "label": "층수", "fmt": ",.0f"}, {"key": "gfa", "label": "지상 연면적(㎡)", "fmt": ",.0f", "w": 1.3},
        {"key": "far", "label": "용적률(%)", "fmt": ",.1f"}, {"key": "bcr", "label": "건폐율(%)", "fmt": ",.1f"}, {"key": "cars", "label": "주차(대)", "fmt": ",.0f"}, {"key": "margin", "label": "이익률(%)", "fmt": ",.1f"}], opts, source_id="SCALE_REVIEW")
    uses = [(A[k]["label"], v) for k, v, _low in parts({"split": g["split"], "podium": g.get("podium")}, m)]
    if m["basement"]:
        uses.append(("지하 주차장(어림)", m["basement"]))
    d.set_table("scale_uses", "용도별 면적", [{"key": "use", "label": "용도", "w": 1.4}, {"key": "m2", "label": "면적(㎡)", "fmt": ",.0f"}, {"key": "py", "label": "면적(평)", "fmt": ",.0f"}, {"key": "share", "label": "비율(%)", "fmt": ",.1f"}],
                [{"use": n, "m2": fact(v, "㎡", 0), "py": fact(v / M2_PER_PY, "평", 0), "share": fact(v / m["gfa_total"] * 100, "%", 1)} for n, v in uses], source_id="SCALE_REVIEW")
    level = {"need": "갖춰야 함", "bad": "고쳐야 함"}
    checks = [{"item": c["name"], "state": level[c["level"]], "note": c["text"]} for c in sorted(g["checks"], key=lambda c: c["level"] != "bad") if c["level"] in level] + [{"item": n, "state": "확인 필요", "note": "법규·계획 원문 확인"} for n in g["asks"][:4]]
    if checks:
        d.set_table("scale_checks", "인허가·피난에서 챙길 것", [{"key": "item", "label": "항목", "w": 1.3}, {"key": "state", "label": "상태", "w": 0.8}, {"key": "note", "label": "내용", "w": 3.2}], checks[:6], source_id="SCALE_REVIEW")
    for n in g["notes"]:
        d.review.append({"path": "tables.scale_limits", "kind": "규모검토", "reason": n})
    if g["by"] != "person":
        d.review.append({"path": "scale.scheme", "kind": "규모검토", "reason": f"{g['id']}안은 이익률이 가장 높은 안을 프로그램이 임시로 고른 것임. 사람이 안을 정해야 함"})


def seoul_zone_rule(address, zones) -> str:
    """3차원 규모검토 엔진(massing_engine.js ZONES)에 넘길 서울 조례 제50조 규칙 이름. 해당 없으면 빈 글자."""
    if "서울" not in str(address or ""):
        return ""
    has = lambda *w: any(x in str(z or "") for z in zones or [] for x in w)  # noqa: E731
    return "seoul-ind" if has("준공업") else "seoul-com" if has("중심상업", "일반상업", "근린상업") else ""
