"""복합건물 근생·판매 부분: 한국부동산원 상업용부동산 임대동향조사(R-ONE) 중대형상가 임대료·공실률.

- 사용자 규칙: 시장조사는 리서치사 안내문이 1순위. 근생·판매 임대료·공실률은 리서치사 공개 자료가 없어
  (사용자 결정 2026-12-29) 한국부동산원 임대동향으로 채운다.
- 통계표 ID 를 코드에 박지 않고 R-ONE 통계표 목록(SttsApiTbl.do)에서 이름으로 찾는다
  ('중대형' + '임대료' / '중대형' + '공실률', 분기). 찾은 표 이름·ID 는 출처와 상태에 남긴다.
- 원문 정의(한국부동산원 상업용부동산 임대동향조사, 서울 열린데이터광장 '매장용빌딩 임대료·공실률' 설명):
  임대료 = 1층 기준 계약임대료(보증금은 전환율로 월세에 포함, 관리비 제외) ÷ 임대가능면적(전용 + 공용), ㎡당 월.
  공실률 = 상권 공실 면적 ÷ 상권 연면적.
- 지역: 대상 주소의 시군구 이름이 들어간 상권 → 시도. 고른 단계(상권·시도)를 메모에 남긴다.
- 숫자를 지어내지 않는다: 표를 못 찾거나 지역 값이 없으면 빈칸과 이유.
"""
from __future__ import annotations

import math
import re

from ..facts import Fact, Source
from .http import ApiError, CollectError, key

BASE = "https://www.reb.or.kr/r-one/openapi/"
M2_PER_PY = 3.305785
PUBLISHER = "한국부동산원"


def _rows(data, top: str) -> tuple[list[dict], int | None]:
    rows, total = [], None
    for b in (data or {}).get(top) or []:
        if not isinstance(b, dict):
            continue
        for h in b.get("head") or []:
            if isinstance(h, dict) and "list_total_count" in h:
                try:
                    total = int(h["list_total_count"])
                except (TypeError, ValueError):
                    pass
        rows.extend(b.get("row") or [])
    if not rows and isinstance(data, dict) and data.get("RESULT"):
        raise ApiError(f"R-ONE: {(data.get('RESULT') or {}).get('MESSAGE')}")
    return rows, total


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _name(r: dict) -> str:
    return str(r.get("STATBL_NM") or r.get("STATBL_NAME") or " ".join(
        str(v) for k, v in r.items() if k.endswith("_NM") and v) or "")


def as_of(r: dict, ts: str) -> str:
    """분기 시점(예: 202503 → 2025-09, 분기 말 월). 모르면 받은 날."""
    m = re.fullmatch(r"(\d{4})0?([1-4])", str(r.get("WRTTIME_IDTFR_ID") or ""))
    return f"{m.group(1)}-{int(m.group(2)) * 3:02d}" if m else ts[:10]


def _year(nm: str) -> int:
    m = re.findall(r"(20\d{2})", nm)
    return max(int(x) for x in m) if m else 0


def find_tables(c) -> dict:
    """통계표 목록에서 중대형상가 임대료·공실률(분기) 표 후보를 찾는다 → {'rent': [row…], 'vac': [row…]}.
    R-ONE 은 같은 통계를 기준연도별 표('…(2021년)_중대형 상가' 등)로 나눠 두므로 후보를 여럿 돌려주고,
    실제 값의 최근 시점으로 고른다(choose)."""
    data, _ = c.get(BASE + "SttsApiTbl.do", {"KEY": key("REB_KEY"), "Type": "json", "pIndex": 1, "pSize": 1000})
    rows, _ = _rows(data, "SttsApiTbl")
    if not rows:
        raise ApiError("R-ONE 통계표 목록이 비어 있음")

    def pick(word: str):
        cand = []
        for r in rows:
            nm = _name(r)
            if "중대형" in nm and word in nm and "지수" not in nm and "변동" not in nm and "증감" not in nm:
                cyc = str(r.get("DTACYCLE_CD") or "")
                score = (0 if "분기" in nm or cyc == "QY" else 1, -_year(nm), 0 if "지역" in nm or "상권" in nm else 1, len(nm))
                cand.append((score, r))
        cand.sort(key=lambda x: x[0])
        return [r for _, r in cand[:MAX_CAND]]

    out = {"rent": [r for r in pick("임대료") if "효용" not in _name(r) and "층별" not in _name(r)],
           "vac": pick("공실률"), "flr": pick("효용")}
    if not out["rent"] and not out["vac"]:
        raise ApiError(f"R-ONE 통계표 목록 {len(rows)}개 중 '중대형' 임대료·공실률 표 없음")
    return out


MAX_CAND = 6      # 기준연도별로 나뉜 표 후보를 몇 개까지 읽어 볼지


def _tkey(r: dict) -> str:
    """시점 비교 키: 202503·20253 → '20253'(연도 + 분기). 표마다 표기가 달라도 비교되게."""
    t = str(r.get("WRTTIME_IDTFR_ID") or r.get("WRTTIME_DESC") or "")
    m = re.fullmatch(r"(\d{4})0?([1-4])", t)
    if m:
        return m.group(1) + m.group(2)
    m = re.search(r"(\d{4})\D+([1-4])\s*분기", t)
    return m.group(1) + m.group(2) if m else t


def table_rows(c, row: dict) -> tuple[list[dict], str]:
    """통계표의 가장 최근 시점 행들."""
    sid = str(row.get("STATBL_ID"))
    cyc = str(row.get("DTACYCLE_CD") or "QY")
    p = {"KEY": key("REB_KEY"), "Type": "json", "STATBL_ID": sid, "DTACYCLE_CD": cyc, "pIndex": 1, "pSize": 1000}
    data, ts = c.get(BASE + "SttsApiTblData.do", p)
    rows, total = _rows(data, "SttsApiTblData")
    if total and total > 1000:                       # 시점 순서를 모르니 마지막 두 쪽도 읽는다
        last = math.ceil(total / 1000)
        for pg in sorted({max(2, last - 1), last}):
            d2, _ = c.get(BASE + "SttsApiTblData.do", {**p, "pIndex": pg})
            rows += _rows(d2, "SttsApiTblData")[0]
    if not rows:
        raise ApiError(f"R-ONE {sid} 값 없음")

    latest = max(_tkey(r) for r in rows)
    return [r for r in rows if _tkey(r) == latest], ts


def _region_row(rows: list[dict], sido: str | None, sigungu: str | None, word: str):
    """주소에 맞는 행: 시군구 이름이 들어간 상권 → 시도 전체. 항목이 여럿이면 이름에 word(임대료·공실률)가 든 항목."""
    items = {str(r.get("ITM_NM") or "") for r in rows}
    if len(items) > 1:
        rows = [r for r in rows if word in str(r.get("ITM_NM") or "")] or rows

    def full(r):
        return str(r.get("CLS_FULLNM") or r.get("CLS_NM") or "")
    sd = (sido or "")[:2]
    in_sido = [r for r in rows if sd and sd in full(r)]
    stem = re.sub(r"(구|시|군)$", "", sigungu or "")
    if len(stem) >= 2:
        hit = [r for r in in_sido if stem in str(r.get("CLS_NM") or "")]
        if hit:
            return hit[0], "상권"
    for r in in_sido:
        nm = str(r.get("CLS_NM") or "").strip()
        if nm == sd or nm.startswith(sd) and len(nm) <= 5:
            return r, "시도"
    return None, None


def collect(deal, c, status: dict) -> dict | None:
    addr = deal.meta.get("address") or deal.val("site.address_input") or ""
    m = re.search(r"(\S+?(?:특별시|광역시|특별자치시|도))\s+(\S+?(?:구|시|군))", addr)
    sido = m.group(1) if m else (addr.split()[0] if addr else None)
    sgg = m.group(2) if m else None
    sido_short = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
                  "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기"}.get(sido or "", (sido or "")[:2])
    try:
        tabs = find_tables(c)
    except (CollectError, ApiError) as e:
        status["reb_retail"] = f"통계표 찾기 실패: {str(e)[:160]}"
        return None
    got, notes = {}, []
    for kind in ("rent", "vac"):
        best = None          # (시점, 표, 행들, ts) — 후보 표 중 가장 최근 값
        for tr in tabs.get(kind) or []:
            try:
                rows, ts = table_rows(c, tr)
            except (CollectError, ApiError) as e:
                notes.append(f"{_name(tr)} 읽기 실패: {str(e)[:60]}")
                continue
            if best is None or _tkey(rows[0]) > best[0]:
                best = (_tkey(rows[0]), tr, rows, ts)
        if best is None:
            notes.append(f"{kind} 표 없음")
            continue
        _, tr, rows, ts = best
        r, level = _region_row(rows, sido_short, sgg, "임대료" if kind == "rent" else "공실률")
        if r is None:
            notes.append(f"{_name(tr)}: {sido_short}{' ' + sgg if sgg else ''} 지역 행 없음(지역 예: "
                         + ", ".join(sorted({str(x.get('CLS_NM')) for x in rows})[:6]) + ")")
            continue
        v = _num(r.get("DTA_VAL"))
        v = None if v is None else round(v, 2)
        if v is None:
            notes.append(f"{_name(tr)}: 값 빈칸")
            continue
        sid = f"API_REB_{tr.get('STATBL_ID')}"
        deal.add_source(Source(id=sid, title=f"한국부동산원 R-ONE {_name(tr)}", publisher=PUBLISHER,
                               url=BASE + "SttsApiTblData.do", retrieved_at=ts, as_of=ts[:10], method="api",
                               note=f"상업용부동산 임대동향조사 · {r.get('WRTTIME_DESC') or r.get('WRTTIME_IDTFR_ID')}"))
        got[kind] = {"value": v, "unit": str(r.get("UI_NM") or ""), "region": str(r.get("CLS_FULLNM") or r.get("CLS_NM")),
                     "level": level, "period": str(r.get("WRTTIME_DESC") or r.get("WRTTIME_IDTFR_ID")), "sid": sid,
                     "as_of": as_of(r, ts),
                     "table": _name(tr), "item": str(r.get("ITM_NM") or "")}
    flr, fnote = floor_ratios(c, tabs.get("flr") or [], sido_short, sgg)
    if flr:
        deal.add_source(Source(id=flr["sid"], title=f"한국부동산원 R-ONE {flr['table']}", publisher=PUBLISHER,
                               url=BASE + "SttsApiTblData.do", retrieved_at=flr["ts"], as_of=flr["ts"][:10], method="api",
                               note=f"상업용부동산 임대동향조사 층별 효용비율 · {flr['period']}"))
        got["flr"] = flr
    elif fnote:
        notes.append(fnote)
        got["flr_note"] = fnote[:240]
    if not (got.get("rent") or got.get("vac") or got.get("flr")):
        status["reb_retail"] = "; ".join(notes)[:300] or "값 없음"
        return None
    rent = got.get("rent")
    if rent:
        u = rent["unit"].replace(" ", "")
        mult = 1000 if u.startswith("천원") else 1 if u.startswith("원") else None
        if mult is None or "㎡" not in u and "m2" not in u.lower():
            notes.append(f"임대료 단위 '{rent['unit']}' 를 환산하지 못함")
            got.pop("rent")
        else:
            ppy = round(rent["value"] * mult * M2_PER_PY, 0)
            rent["ppy"] = ppy
            deal.set("market.reb_retail_rent_ppy", Fact(ppy, "원/평/월", rent["sid"], rent["as_of"], "api",
                     note=(f"{rent['table']} {rent['region']} {rent['period']} {rent['value']:,.2f}{rent['unit']} × "
                           f"{'1,000 × ' if mult == 1000 else ''}3.3058 — 1층 기준·임대가능면적(전용+공용)·보증금 전환 포함·관리비 제외")))
    vac = got.get("vac")
    if vac:
        deal.set("market.reb_retail_vacancy_pct", Fact(vac["value"], "%", vac["sid"], vac["as_of"], "api",
                 note=f"{vac['table']} {vac['region']} {vac['period']}"))
    deal.meta["reb_retail"] = got
    status["reb_retail"] = "ok" if not notes else "ok(일부): " + "; ".join(notes)[:200]
    return got


# ── 층별 효용비율(1층 = 100) ─────────────────────────────────────────────
# 원문: 한국부동산원 상업용부동산 임대동향조사 '층별 임대료 및 층별 효용비율(중대형상가)' — 1층 임대료를 100으로 둔 층별 임대료 비율.
# 표마다 층을 항목(ITM)에 두는지 분류(CLS)에 두는지 모르므로 둘 다 읽고, 효용비율 항목이 없으면 층별 임대료 ÷ 1층 임대료로 구한다.

def floor_token(text: str):
    """'지하1층'·'지하' → ('B', 1, 1), '1층' → ('F', 1, 1), '6~10층' → ('F', 6, 10), '11층 이상' → ('F', 11, 999)."""
    t = re.sub(r"\s", "", text or "")
    if "지하" in t:
        return ("B", 1, 99)
    m = re.search(r"(\d+)층이상", t)
    if m:
        return ("F", int(m.group(1)), 999)
    m = re.search(r"(\d+)[~∼\-](\d+)층", t)
    if m:
        return ("F", int(m.group(1)), int(m.group(2)))
    m = re.search(r"(\d+)층", t)
    if m:
        return ("F", int(m.group(1)), int(m.group(1)))
    return None


def _row_floor_region(r: dict):
    """한 행의 (층 토큰, 지역 이름). 표마다 배치가 다르다:
    ① 층이 항목(ITM)에 있고 지역이 분류(CLS)에 ② 층이 분류(CLS)에 있고 지역(상권)이 그룹(GRP)에 ③ 분류 경로 끝이 층."""
    itm = " ".join(str(r.get(k) or "") for k in ("ITM_FULLNM", "ITM_NM"))
    cls_full = str(r.get("CLS_FULLNM") or r.get("CLS_NM") or "")
    cls_nm = str(r.get("CLS_NM") or re.split(r"[>/]", cls_full)[-1])
    grp = str(r.get("GRP_FULLNM") or r.get("GRP_NM") or "")
    tok = floor_token(itm)
    if tok:
        return tok, " > ".join(x for x in (grp, cls_full) if x) if grp else cls_full
    tok = floor_token(cls_nm)
    if tok:
        parts = re.split(r"[>/]", cls_full)
        rest = ">".join(parts[:-1]) if len(parts) > 1 and floor_token(parts[-1]) else ""
        return tok, grp or rest or "전국"
    return None, None


def _ratio_sets(rows: list[dict]) -> dict:
    """행들 → {지역 이름: {층 토큰: 비율(1층=100)}}. 효용비율 항목이 없으면 층별 임대료 ÷ 1층 임대료."""
    by: dict[str, dict] = {}
    for r in rows:
        tok, region = _row_floor_region(r)
        v = _num(r.get("DTA_VAL"))
        if tok is None or v is None:
            continue
        txt = " ".join(str(r.get(k) or "") for k in ("ITM_NM", "ITM_FULLNM", "UI_NM", "CLS_NM"))
        kind = "eff" if "효용" in txt else "rent"
        by.setdefault(region, {}).setdefault(kind, {})[tok] = v
    out = {}
    for region, d in by.items():
        got = dict(d.get("eff") or {})
        base = (d.get("rent") or {}).get(("F", 1, 1))
        if base:                       # 효용비율 항목이 빈 층(예: 지하)은 층 임대료 ÷ 1층 임대료
            for k, v in d["rent"].items():
                got.setdefault(k, round(v / base * 100, 1))
        if got:
            out[region] = got
    return out


def _pick_region(sets: dict, sido: str | None, sigungu: str | None):
    """시군구 이름이 든 상권(2층 이상 값이 둘 이상) → 시도 → 전국. 지역 이름에 시도가 없는 표(상권 이름만)도 받는다."""
    sd = (sido or "")[:2]
    useful = {r: v for r, v in sets.items() if any(k != ("F", 1, 1) for k in v)}
    stem = re.sub(r"(구|시|군)$", "", sigungu or "")
    last = lambda r: re.split(r"[>/]", r)[-1].strip()  # noqa: E731
    named_sido = any(sd and sd in r and re.search(r"[>/]", r) for r in useful)   # 지역이 '서울>도심>종로' 같은 경로인 표
    if len(stem) >= 2:
        for r, v in useful.items():
            if (sd in r or not named_sido) and stem in last(r) and sum(1 for k in v if k[0] == "F" and k[1] >= 2) >= 2:
                return r, "상권"
    for r in useful:
        nm = last(r)
        if sd and (nm == sd or nm.startswith(sd) and len(nm) <= 5):
            return r, "시도"
    for r in useful:
        if last(r) in ("전국", "전체", "합계"):
            return r, "전국"
    return None, None


def floor_ratios(c, cands: list[dict], sido: str | None, sigungu: str | None):
    """→ ({ratios: {'B1~': 35.2, '2': 60.9, ...}, region, level, period, sid, table, ts}, 실패 사유)."""
    if not cands:
        return None, "층별 효용비율 표 없음"
    best = None
    for tr in cands:
        try:
            rows, ts = table_rows(c, tr)
        except (CollectError, ApiError) as e:
            continue
        if best is None or _tkey(rows[0]) > best[0]:
            best = (_tkey(rows[0]), tr, rows, ts)
    if best is None:
        return None, "층별 효용비율 표 읽기 실패"
    _, tr, rows, ts = best
    sets = _ratio_sets(rows)
    region, level = _pick_region(sets, sido, sigungu)
    if region is None:
        r0 = rows[0]
        sample = ", ".join(f"{k}={str(r0.get(k))[:20]}" for k in ("CLS_NM", "CLS_FULLNM", "ITM_NM", "GRP_NM", "GRP_FULLNM", "UI_NM")
                           if r0.get(k))
        regs = ", ".join(sorted(sets)[:5])
        return None, f"{_name(tr)}: 층별 값 해석 못 함(행 {len(rows)}개, 지역 {len(sets)}곳: {regs}; 예: {sample})"
    rr = sets[region]
    period = str(rows[0].get("WRTTIME_DESC") or rows[0].get("WRTTIME_IDTFR_ID"))
    enc = lambda d: [{"kind": k[0], "lo": k[1], "hi": k[2], "pct": round(v, 1)} for k, v in sorted(d.items())]  # noqa: E731
    fallback = []                     # 상권에 없는 층(예: 지하)은 시도 → 전국 값으로
    for sg in ((None,) if level == "상권" else ()):
        r2, lv2 = _pick_region(sets, sido, sg)
        if r2 and r2 != region:
            fallback.append({"region": r2, "level": lv2, "ratios": enc(sets[r2])})
    r3, lv3 = _pick_region(sets, None, None)
    if r3 and r3 != region and all(f["region"] != r3 for f in fallback):
        fallback.append({"region": r3, "level": lv3, "ratios": enc(sets[r3])})
    return {"ratios": enc(rr), "fallback": fallback,
            "region": region, "level": level, "period": period, "as_of": as_of(rows[0], ts),
            "sid": f"API_REB_{tr.get('STATBL_ID')}", "table": _name(tr), "ts": ts}, None


def floor_pct(ratios: list[dict], label: str):
    """건물 층 이름('B1'·'1F'·'7F') → (비율, 쓴 구간 이름). 그 층 구간이 없으면 가까운 아래 지상 구간."""
    if label.startswith("B"):
        hit = [r for r in ratios if r["kind"] == "B"]
        return (hit[0]["pct"], "지하") if hit else (None, None)
    if not (label.endswith("F") and label[:-1].isdigit()):
        return None, None
    n = int(label[:-1])
    if n == 1:
        return 100.0, "1층"
    above = sorted((r for r in ratios if r["kind"] == "F"), key=lambda r: r["lo"])
    for r in above:
        if r["lo"] <= n <= r["hi"]:
            return r["pct"], _band(r)
    lower = [r for r in above if r["hi"] < n and r["lo"] >= 2]
    if lower:
        r = lower[-1]
        return r["pct"], _band(r) + "(위층 값 없음)"
    return None, None


def _band(r: dict) -> str:
    if r["kind"] == "B":
        return "지하"
    if r["hi"] >= 999:
        return f"{r['lo']}층 이상"
    return f"{r['lo']}층" if r["lo"] == r["hi"] else f"{r['lo']}~{r['hi']}층"


def blend(ratios: list[dict], floor_m2: dict, fallback: list[dict] | None = None) -> dict | None:
    """층별 면적 가중 효용비율. 상권 표에 없는 층은 fallback(시도·전국) 값. → {pct, used: [(층, ㎡, 비율, 구간)], skipped: [층]}."""
    used, skipped = [], []
    lvname = {"시도": "시도 평균", "전국": "전국 평균"}
    for lb, m2 in floor_m2.items():
        pct, band = floor_pct(ratios, lb)
        if pct is None or "위층 값 없음" in (band or ""):
            for fb in fallback or []:
                p2, b2 = floor_pct(fb["ratios"], lb)
                if p2 is not None and "위층 값 없음" not in (b2 or ""):
                    pct, band = p2, f"{b2}({lvname.get(fb['level'], fb['level'])})"
                    break
        if pct is None:
            skipped.append(lb)
        else:
            used.append((lb, m2, pct, band))
    tot = sum(u[1] for u in used)
    if not tot:
        return None
    return {"pct": round(sum(u[1] * u[2] for u in used) / tot, 1), "used": used, "skipped": skipped, "m2": tot}
