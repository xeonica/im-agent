"""자산별 규칙표(asset_rules.yaml)를 읽고, 복합개발이면 조합한다. 계산만 하고 통신은 하지 않는다."""
from __future__ import annotations

import functools
from pathlib import Path

import yaml

M2_PER_PY = 3.305785


@functools.lru_cache(maxsize=1)
def table() -> dict:
    return yaml.safe_load((Path(__file__).parent / "asset_rules.yaml").read_text(encoding="utf-8"))


def asset_key(name) -> str:
    k = str(name or "").strip().replace(" ", "")
    k = table()["aliases"].get(k, k)
    if k not in table()["assets"]:
        raise ValueError(f"모르는 자산유형입니다: {name}. 쓸 수 있는 값: {', '.join(table()['assets'])}")
    return k


def normalize(uses) -> list[dict]:
    """'오피스텔+상업시설' · ['office', {asset, share_pct, floors}] → [{asset, main?, share_pct?, floors?}]. main 은 주자산 표시(하나만)"""
    if isinstance(uses, str):
        uses = [u for u in uses.replace("·", "+").replace(",", "+").split("+") if u.strip()]
    out = []
    for u in uses or []:
        u = dict(u) if isinstance(u, dict) else {"asset": u}
        row = {"asset": asset_key(u.get("asset")), **({"main": True} if u.get("main") else {})}
        for k, hi in (("share_pct", 100), ("floors", 60)):
            if u.get(k) not in (None, ""):
                v = float(u[k])
                if not 0 < v <= hi:
                    raise ValueError(f"{k} 는 0보다 크고 {hi} 이하여야 합니다: {u[k]}")
                row[k] = v
        if any(r["asset"] == row["asset"] for r in out):
            raise ValueError(f"같은 자산유형이 두 번 들어갔습니다: {row['asset']}")
        out.append(row)
    if not out:
        raise ValueError("자산유형을 하나 이상 넣어 주세요")
    if sum(1 for r in out if r.get("main")) > 1:
        raise ValueError("주자산은 하나만 정할 수 있습니다")
    out.sort(key=lambda r: not r.get("main"))
    return out


def compose(uses) -> dict:
    """자산 목록 → 배치·법규·사업수지에 쓸 하나의 구성.
    tower 본 용도, podium 저층부, split 탑을 나눠 쓰는 다른 용도의 비율(%), sector, notes(조합하면서 단순화한 것)."""
    t, uses = table(), normalize(uses)
    A = t["assets"]
    head = next((u["asset"] for u in uses if u.get("main")), None)
    low = lambda u: A[u["asset"]].get("base") or u["asset"] in t["mixed"]["podium"].get(head, [])  # noqa: E731 — 벽식 주거동·전산실 층은 나누지 않고 저층부에 둔다
    mains, bases = [u for u in uses if not low(u)], [u for u in uses if low(u)]
    if not mains:                              # 상업시설만 짓는 경우
        mains, bases = bases[:1], bases[1:]
        if not A[mains[0]["asset"]].get("sector"):
            raise ValueError(f"{A[mains[0]['asset']]['label']}만으로는 사업수지 모델이 없습니다")
    notes, label = [], " + ".join(A[u["asset"]]["label"] for u in uses)
    given = sum(u.get("share_pct", 0) for u in mains)
    free = [u for u in mains if "share_pct" not in u]
    if len(mains) > 1:
        if given > 100 or (given == 100 and free) or (not free and abs(given - 100) > 0.5):
            raise ValueError("탑을 나눠 쓰는 용도의 비율(share_pct) 합이 100이어야 합니다")
        for u in free:
            u["share_pct"] = (100 - given) / len(free)
        if len([u for u in free if "floors" not in u]) > 1:
            notes.append("탑을 나눠 쓰는 비율을 받지 않아 고르게 나눔")
        mains.sort(key=lambda u: (not u.get("main"), -u["share_pct"]))
        notes.append("탑 모양은 주자산(정하지 않으면 비율이 가장 큰 용도) 기준이고, 다른 용도는 탑의 아래층부터 층 단위로 둠. 층을 반올림해 비율이 조금 다를 수 있음")
        bad = [A[u["asset"]]["label"] for u in mains if u["asset"] in t["mixed"]["cannot"]]
        if bad:
            raise ValueError(f"{', '.join(bad)}는 다른 본 용도와 한 사업수지로 묶을 수 없습니다. 사업 파일을 나눠 주세요")
    main = A[mains[0]["asset"]]
    bases = bases or ([{"asset": main["podium"]}] if main.get("podium") else [])
    mix = [{"use": b["asset"], "floors": int(b.get("floors") or A[b["asset"]].get("floors") or 1)} for b in bases]
    mix.sort(key=lambda b: b["use"] != "retail")            # 상업시설이 아래층
    podium = {"use": mix[0]["use"], "floors": sum(b["floors"] for b in mix), "mix": mix} if mix else None
    split = [{"asset": u["asset"], "share_pct": u["share_pct"], **({"floors": int(u["floors"])} if u.get("floors") else {})} for u in mains] if len(mains) > 1 else []
    sector = main["sector"]
    if any(A[b["use"]].get("deal") == "lease" and b["use"] != "retail" for b in mix):
        if main.get("deal") == "mw":
            notes.append("저층부 오피스 매출은 데이터센터 사업수지에 들어가지 않음(면적과 공사비만 반영)")
        else:
            sector = t["mixed"]["sector"]
    if split or (podium and podium["use"] == "retail" and main.get("deal") == "lease" and mains[0]["asset"] != "retail"):
        sector = t["mixed"]["sector"]
    if podium and podium["use"] == "retail" and main.get("deal") == "mw":
        notes.append("상업시설 매출은 데이터센터 사업수지에 들어가지 않음(면적과 공사비만 반영)")
    if sector == t["mixed"]["sector"] and mains[0]["asset"] == "hotel":
        notes.append("복합 수지는 오피스형 임대 구조라 호텔의 객실 매출 구조와 공사비가 다를 수 있음")
    defaults = dict(main.get("defaults") or {})
    if sector == t["mixed"]["sector"]:
        defaults = {**A["officetel"]["defaults"], **defaults}
    return {"label": label, "uses": uses, "main": mains[0]["asset"], "tower": main.get("tower"), "max_floors": main.get("max_floors"), "podium": podium,
            "split": split, "sector": sector, "assets": [u["asset"] for u in mains] + [b["use"] for b in mix], "defaults": defaults, "notes": notes}


def parts(plan: dict, m: dict) -> list[tuple[str, float, bool]]:
    """배치안의 지상 면적을 자산별로 [(자산, ㎡, 저층부인가)]. 배치 엔진이 층별로 센 값(metrics.mix)이 있으면 그 값, 없으면 비율로 나눈다."""
    if m.get("mix"):
        return [(x["use"], x["gfa"], x.get("at") == "podium") for x in m["mix"]]
    out, pod = [], plan["podium"] or {}
    if m.get("base_gfa"):
        mix = pod.get("mix") if m.get("base_use") == pod.get("use") else None
        tot = sum(b["floors"] for b in mix or [])
        out = [(b["use"], m["base_gfa"] * b["floors"] / tot, True) for b in mix] if mix else [(m["base_use"], m["base_gfa"], True)]
    return out + ([(s["asset"], m["tower_gfa"] * s["share_pct"] / 100, False) for s in plan["split"]] or [(m["use"], m["tower_gfa"], False)])


def model_inputs(plan: dict, m: dict) -> dict:
    """배치안의 면적(metrics) → 사업수지 입력 {이름: (값, 근거)}. 화면과 서버, 어느 자산이든 이 함수 하나로 넘긴다."""
    A, tot = table()["assets"], m["gfa_total"]
    base_new = m["base_gfa"] if not m.get("existing") else 0
    above = m["tower_gfa"] + base_new
    gross = lambda x: x + m["basement"] * x / above if above else 0.0  # noqa: E731 — 지하를 지상 면적 비율로 나눈 계약면적
    out = {"site_area_m2": (round(m["site"], 1), "배치에 쓴 대지면적"), "far_pct": (round(m["far"], 2), "배치안의 용적률"), "gfa_above_m2": (round(m["gfa_above"], 1), "배치안의 지상 연면적"),
           "gfa_total_m2": (round(tot, 1), "배치안의 지상 연면적 + 지하 주차장 어림"), "floors_above": (m["floors"], "배치안의 지상 층수"), "floors_below": (m["floors_below"], "법정 주차를 담는 지하 층수")}
    py = lambda x: round(x / M2_PER_PY, 1)  # noqa: E731
    rows = parts(plan, m) if base_new or not m.get("existing") else []
    retail = sum(a for k, a, low in rows if low and k == "retail")
    if plan["sector"] == table()["mixed"]["sector"]:
        lease = sum(gross(a) for k, a, low in rows if A[k].get("deal") == "lease" and not (low and k == "retail"))
        sale = sum(gross(a) for k, a, low in rows if A[k].get("deal") == "sale" or (low and k == "retail"))
        out["nla_py"] = (py(lease), "임대할 용도의 계약면적(지하 몫 포함)")
        out["sale_area_py"] = (py(sale), "분양할 용도의 계약면적(지하 몫 포함)")
        return out
    main = plan["main"]
    real = m["excl"] / m["units"] if m.get("units") and m.get("excl") else m["unit_m2"]      # 층을 호실로 나누고 남는 폭까지 든 실제 평균. 목표 면적을 쓰면 매출이 적게 나온다
    if retail:
        out["comm_area_py"] = (py(gross(retail)), "저층 상업시설 계약면적(지하 몫 포함)")
    if main == "officetel":
        out["units_large"], out["area_large_m2"] = (m["units"], "배치안의 호실 수"), (round(real, 2), "배치안의 호실당 평균 전용면적")
    elif main == "housing":
        big = "large" if m["unit_m2"] > 85 else "small"
        out[f"units_{big}"], out[f"area_{big}_m2"] = (m["units"], "배치안의 세대 수"), (round(m["unit_m2"] / 0.75, 1), "전용면적 ÷ 전용률 75%(공급면적, 분석 기본값)")
        if big == "large":
            out["units_small"] = (0, "배치안에 85㎡ 이하 세대 없음")
            out["area_small_m2"] = (84.0, "세대가 없어 계산에 영향 없음")
    elif main == "senior":
        out["senior_units"], out["unit_excl_py"] = (m["units"], "배치안의 세대 수"), (round(real / M2_PER_PY, 2), "배치안의 세대당 평균 전용면적")
    elif A[main]["deal"] == "lease":
        out["nla_py"] = (py(gross(m["tower_gfa"])), "본 용도의 계약면적(지하 몫 포함)")
    return out
