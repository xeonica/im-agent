"""청약홈 APT 분양정보(한국부동산원 오픈API) — 같은 시·군·구에서 최근 분양한 아파트의 주택형별 공급면적·분양최고금액.

기존 아파트 실거래가(신축 분양가와 다름) 대신 실제 분양가를 비교 근거로 쓸 수 있는지 재 보기 위한 수집기.
지금은 참고값(market.presale_*)과 비교표만 남기고 분양가 추정에는 쓰지 않는다.
분양최고금액은 주택형별 최고가라 평당가가 평균 분양가보다 높게 나온다.
공공데이터포털에서 '한국부동산원_청약홈 분양정보 조회 서비스' 활용신청이 된 키(DATA_GO_KR_KEY)가 필요하다.
"""
from __future__ import annotations

import datetime as dt
import re
import statistics

from ..facts import Fact, Source
from .http import CollectError, key, to_num

BASE = "https://api.odcloud.kr/api/ApplyhomeInfoDetailSvc/v1/"
YEARS_BACK = 3
MAX_PAGES = 8
PER_PAGE = 500
MAX_HOUSES = 25
M2_PER_PY = 3.3058
GU_RE = re.compile(r"^\S+\s+(\S+?[시군구])(?:\s|$)")     # '서울 송파구 …', '서울특별시 송파구 …' 모두
DONG_RE = re.compile(r"\s(\S+?(?:동\d*가?|읍|면))(?:\s|$)")


def _gu(addr: str) -> str | None:
    m = GU_RE.search(addr or "")
    return m.group(1) if m else None


def _rows(data) -> list[dict]:
    return (data or {}).get("data") or [] if isinstance(data, dict) else []


def houses(c, gu: str, since: str, sido: str = "") -> tuple[list[dict], str]:
    """모집공고일 since 이후 APT 분양 공고 중 공급위치에 gu 가 든 것(sido 가 있으면 시·도 앞 두 글자도 맞아야 함)."""
    out, ts = [], ""
    for page in range(1, MAX_PAGES + 1):
        data, ts = c.get(BASE + "getAPTLttotPblancDetail",
                         {"serviceKey": key("DATA_GO_KR_KEY"), "page": page, "perPage": PER_PAGE,
                          "cond[RCRIT_PBLANC_DE::GTE]": since})
        rows = _rows(data)
        out += [r for r in rows if gu in str(r.get("HSSPLY_ADRES") or "")
                and (not sido or str(r.get("HSSPLY_ADRES") or "").startswith(sido[:2]))]
        if len(rows) < PER_PAGE:
            break
    return out, ts


def types(c, house_no: str) -> list[dict]:
    data, _ = c.get(BASE + "getAPTLttotPblancMdl",
                    {"serviceKey": key("DATA_GO_KR_KEY"), "page": 1, "perPage": 100,
                     "cond[HOUSE_MANAGE_NO::EQ]": house_no})
    return _rows(data)


NOTICE_DATE_RE = re.compile(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})")


def notice_date(deal) -> str | None:
    m = NOTICE_DATE_RE.search(str(deal.val("planning.notice_date") or ""))
    return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else None


def stats(rows: list[dict]) -> dict | None:
    """주택형별 행 → 공급평당 최고분양가 중앙값·세대 가중 평당가·세대 가중 공급면적."""
    rows = [r for r in rows if r.get("supply_m2") and r.get("top_10k")]
    if not rows:
        return None
    w = [max(r.get("units") or 0, 1) for r in rows]
    py = [r["supply_m2"] / M2_PER_PY for r in rows]
    return {"n": len(rows), "houses": len({r["name"] for r in rows}),
            "median": round(statistics.median(r["ppy"] for r in rows), 0),
            "wavg": round(sum(r["top_10k"] * x for r, x in zip(rows, w)) / sum(p * x for p, x in zip(py, w)), 0),
            "area": round(sum(r["supply_m2"] * x for r, x in zip(rows, w)) / sum(w), 1),
            "latest": max(r["date"] for r in rows)}


def collect(deal, c, status: dict, today: dt.date | None = None):
    addrs = [str(deal.val(p) or "") for p in ("site.jibun_address", "site.road_address", "site.address_input")] \
        + [str(deal.meta.get("address") or "")]
    hit = next((a for a in addrs if _gu(a)), "")
    gu, sido = _gu(hit), (hit.split() or [""])[0]
    if not gu:
        status["presale"] = "시·군·구를 주소에서 못 읽음"
        return
    today = today or dt.date.today()
    since = (today - dt.timedelta(days=365 * YEARS_BACK)).isoformat()
    try:
        hs, ts = houses(c, gu, since, sido)
    except CollectError as e:
        status["presale"] = str(e) + (" — 공공데이터포털에서 '한국부동산원_청약홈 분양정보 조회 서비스' 활용신청 필요"
                                      "(같은 DATA_GO_KR_KEY, 개발계정 자동승인)" if "401" in str(e) else "")
        return
    hs = sorted(hs, key=lambda r: str(r.get("RCRIT_PBLANC_DE") or ""), reverse=True)[:MAX_HOUSES]
    rows, ppys, area_w, units_w = [], [], 0.0, 0.0
    for h in hs:
        try:
            ts_rows = types(c, str(h.get("HOUSE_MANAGE_NO")))
        except CollectError as e:
            status["presale"] = f"주택형별 정보: {e}"
            break
        m = DONG_RE.search(" " + str(h.get("HSSPLY_ADRES") or ""))
        hdong = m.group(1) if m else ""
        for t in ts_rows:
            ar, top = to_num(t.get("SUPLY_AR")), to_num(t.get("LTTOT_TOP_AMOUNT"))
            n = (to_num(t.get("SUPLY_HSHLDCO")) or 0) + (to_num(t.get("SPSPLY_HSHLDCO")) or 0)
            if not ar or not top:
                continue
            ppy = top / (ar / M2_PER_PY)
            ppys.append((ppy, n or 1))
            area_w += ar * (n or 1)
            units_w += n or 1
            rows.append({"name": str(h.get("HOUSE_NM") or ""), "dong": hdong, "date": str(h.get("RCRIT_PBLANC_DE") or ""),
                         "type": str(t.get("HOUSE_TY") or ""), "supply_m2": round(ar, 2), "units": n,
                         "top_10k": top, "ppy": round(ppy, 0)})
    if not rows:
        status.setdefault("presale", f"{gu} 최근 {YEARS_BACK}년 APT 분양 공고 없음")
        return
    src = Source(id="API_APPLYHOME_APT", title="한국부동산원 청약홈 APT 분양정보(주택형별)", publisher="한국부동산원",
                 url=BASE, retrieved_at=ts, as_of=ts[:10] if ts else None, method="api")
    deal.add_source(src)
    deal.set_table("presale_comps", f"{gu} 최근 APT 분양(청약홈)", [
        {"key": "name", "label": "단지", "w": 2}, {"key": "dong", "label": "동"}, {"key": "date", "label": "모집공고일"},
        {"key": "type", "label": "주택형"}, {"key": "supply_m2", "label": "공급면적(㎡)", "fmt": ",.2f"},
        {"key": "units", "label": "세대", "fmt": ",d"}, {"key": "top_10k", "label": "분양최고금액(만원)", "fmt": ",.0f"},
        {"key": "ppy", "label": "공급평당(만원)", "fmt": ",.0f"}],
        [dict(r, supply_m2=Fact(r["supply_m2"], "㎡", src.id, src.as_of, "api"),
              units=Fact(r["units"], "세대", src.id, src.as_of, "api"),
              top_10k=Fact(r["top_10k"], "만원", src.id, src.as_of, "api"),
              ppy=Fact.model(r["ppy"], "만원/평", ["tables.presale_comps"], "분양최고금액 ÷ 공급면적(평)")) for r in rows],
        unit="㎡, 만원")
    vals = sorted(p for p, _ in ppys)
    note = f"{gu} 모집공고 {since} 이후 {len(hs)}단지 {len(rows)}개 주택형 — 분양최고금액 ÷ 공급면적(평)이라 평균 분양가보다 높음"
    deal.set("market.presale_count", Fact.model(len(rows), "개", ["tables.presale_comps"], note))
    deal.set("market.presale_ppy_median", Fact.model(round(statistics.median(vals), 0), "만원/평", ["tables.presale_comps"],
                                                     "주택형별 공급평당 최고분양가 중앙값 — " + note))
    deal.set("market.presale_area_avg_m2", Fact.model(round(area_w / units_w, 1), "㎡", ["tables.presale_comps"],
                                                      "주택형별 세대수 가중평균 공급면적 — " + note))
    deal.set("market.presale_latest_date", Fact.model(max(r["date"] for r in rows), None, ["tables.presale_comps"],
                                                      "비교 분양 단지 중 가장 늦은 모집공고일"))
    nd = notice_date(deal)
    dong = str(deal.val("site.dong") or "").strip()
    out = {"gu": gu, "all": stats(rows), "notice_date": nd}
    if nd:              # 고시 공고일 전에 모집공고한 분양만(고시를 만들 때 볼 수 있던 값)
        out["pre"] = stats([r for r in rows if r["date"] and r["date"] < nd])
    if dong:
        out["dong"] = stats([r for r in rows if r["dong"] == dong and (not nd or r["date"] < nd)])
    deal.meta["presale_stats"] = out
    pre = out.get("pre")
    if pre:
        deal.set("market.presale_pre_count", Fact.model(pre["n"], "개", ["tables.presale_comps"],
                                                        f"고시 공고일({nd}) 전 모집공고 {pre['houses']}단지 {pre['n']}개 주택형"))
        deal.set("market.presale_pre_ppy_median", Fact.model(pre["median"], "만원/평", ["tables.presale_comps"],
                                                             f"고시 공고일({nd}) 전 분양 주택형별 공급평당 최고분양가 중앙값"))
        deal.set("market.presale_pre_area_avg_m2", Fact.model(pre["area"], "㎡", ["tables.presale_comps"],
                                                              f"고시 공고일({nd}) 전 분양 세대 가중 공급면적"))
    status["presale"] = "ok"


RESALE_MONTHS = 12      # 분양권전매 실거래를 모으는 개월 수(분석 기본값) — 실거래 API 일일 한도 때문에 12번만 부름
RESALE_MIN_N = 5        # 중앙값을 남기는 최소 거래 수(분석 기본값)


def resale_months(deal, today: dt.date | None = None) -> tuple[list[str], str]:
    """고시 공고일이 있으면 공고 전달까지 12개월(고시를 만들 때 볼 수 있던 거래), 없으면 최근 12개월."""
    nd = notice_date(deal)
    base = dt.date.fromisoformat(nd) if nd else (today or dt.date.today())
    d, out = base.replace(day=1), []
    for _ in range(RESALE_MONTHS):
        d = (d - dt.timedelta(days=1)).replace(day=1)
        out.append(d.strftime("%Y%m"))
    return out, (f"고시 공고일({nd}) 전 {RESALE_MONTHS}개월" if nd else f"최근 {RESALE_MONTHS}개월")


def resale_stats(items: list[dict]) -> dict | None:
    """분양권전매 실거래 중 분양권(입주권 제외) → 전용평당 거래가 중앙값."""
    items = [it for it in items if it.get("own", "분") != "입" and it.get("area_m2") and it.get("amount_10k")]
    vals = sorted(it["amount_10k"] / (it["area_m2"] / M2_PER_PY) for it in items)
    if len(vals) < RESALE_MIN_N:
        return {"n": len(vals)} if vals else None
    dates = sorted(it["date"] for it in items if it.get("date"))
    return {"n": len(vals), "median": round(statistics.median(vals), 0), "first": dates[0], "last": dates[-1]}


def collect_resale(deal, c, lawd: str, status: dict) -> None:
    """국토교통부 아파트 분양권전매 실거래가 → 같은 시·군·구 분양권 전용평당 거래가(참고값, 분양가 추정에는 안 씀).
    분양권 거래가는 분양가에 웃돈(프리미엄)이 붙거나 빠진 값이라 분양가 그 자체는 아님."""
    from . import apis
    months, window = resale_months(deal)
    items, src = [], None
    for ymd in months:
        try:
            got, src = apis.rtms(c, "silv_trade", lawd, ymd)
        except CollectError as e:
            status["resale"] = str(e)
            if not items:
                return
            break
        items += got
    if src is None:
        return
    deal.add_source(src)
    st = resale_stats(items)
    if not st:
        status.setdefault("resale", f"{window} 분양권전매 거래 없음")
        return
    st["window"] = window
    deal.meta["resale_stats"] = st
    status.setdefault("resale", "ok")
    if st.get("median"):
        deal.set("market.resale_count", Fact(value=st["n"], unit="건", source_id=src.id, as_of=src.as_of, method="api",
                                             note=f"{window} 분양권 전매 거래(입주권 제외)"))
        deal.set("market.resale_ppy_median", Fact.model(st["median"], "만원/평", ["market.resale_count"],
                                                        f"{window} 분양권 전매 전용평당 거래가 중앙값 — 분양가에 웃돈이 더해진 값"))
