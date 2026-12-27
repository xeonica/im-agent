"""사진 비교 카드용 웹 사진 수집(대상지 + 비교 사례 건물).

카카오(다음) 이미지 검색 API 로 건물·단지 이름을 찾아 첫 번째로 쓸 만한 사진을 내려받는다.
- 사진마다 출처(사이트 이름·원문 주소)를 Source 로 남기고, 카드 아래에 '사진: 사이트' 로 적는다.
- 웹 사진은 저작권이 있을 수 있어 검토 메모에 '출처·사용권 확인 필요' 를 단다.
- 키가 없거나 오프라인이면 아무것도 하지 않는다(카드는 사진 자리로 그려진다).
"""
from __future__ import annotations

import io
import re

from ..facts import Fact, Source
from .http import key
from .apis_ext import _kakao

KAKAO_IMG_URL = "https://dapi.kakao.com/v2/search/image"
MAX_CARDS = 4                 # 템플릿 사진 비교 장(대상지 + 사례 3)
MIN_SIDE = 240                # 이보다 작은 사진은 쓰지 않음(썸네일은 예외로 마지막에만)
OUT_W = 960                   # 저장 폭(px). 장표 카드 폭에 충분
BAD_SITES = ("youtube", "instagram", "facebook", "tiktok", "pinterest",   # 사람 얼굴·영상 캡처가 많음
             # 관광·맛집 사이트: 건물 외관보다 주변 명소·음식 사진이 많아 대상 건물이 아닐 수 있음
             "관광", "visitseoul", "visitkorea", "tripadvisor", "트립어드바이저", "다이닝코드", "diningcode",
             "망고플레이트", "mangoplate", "맛집", "레시피", "catchtable", "캐치테이블",
             # 카페(커뮤니티) 글 사진은 음식·인물 사진이 대부분이라 건물 사진으로 쓰지 않음
             "cafe.daum", "cafe.naver", "blog.naver", "blog.daum", "tistory", "brunch", "네이버블로그", "티스토리", "daum카페", "다음카페", "네이버카페", "네이버 카페", "다음 카페",
             "menu", "메뉴", "yogiyo", "baemin", "배달", "siksin", "식신", "poing", "kakaomap.com/place")
# 카카오 이미지 검색 collection: 카페·블로그 글 사진은 건물 안 식당 음식·인물 사진이 대부분이라 뺀다(뉴스·웹만).
# 웹 사진이 없으면 사례 좌표의 항공사진을 쓴다.
BAD_COLLECTIONS = ("cafe", "blog")
# 비교 사례 이름이 건물 이름이 아니라 용도 이름이면(상업업무용 실거래) 사진을 찾지 않는다 — 검색어가 '종로구 업무'처럼
# 되어 음식·인물 사진이 걸렸다
GENERIC_USES = {"업무", "판매", "숙박", "근린", "의료", "교육연구", "교육", "창고", "물류", "공장", "운수", "위락", "문화및집회",
                "종교", "노유자", "수련", "운동", "자동차관련", "판매및영업", "기타", "단독", "다가구", "다세대", "연립",
                "업무용", "상업업무용"}


def _gu(deal) -> str:
    for p in ("site.road_address", "site.jibun_address", "site.address_input"):
        v = deal.val(p)
        if v:
            for g in re.findall(r"(\S+[구군시])\s", str(v) + " "):
                if not g.endswith(("특별시", "광역시", "자치시")):
                    return g
    return ""


def _strval(v):
    return v.value if isinstance(v, Fact) else v


def is_generic_name(name: str) -> bool:
    """건물·단지 고유 이름이 아니라 용도 이름(예: '업무', '제2종근린생활', '업무(청진동) 동 전체')인지."""
    base = re.sub(r"\(.*?\)", "", name).replace("시설", "").replace("생활", "").replace(" ", "").strip()
    return (not base or base in GENERIC_USES or base.startswith(("제1종", "제2종")) or "동전체" in base
            or "동 전체" in name)


def candidates(deal) -> list[dict]:
    """사진을 찾을 대상: 대상지 → 실거래 단지·건물 → 임대안내문 건물(지도 번호) 순서, 이름 중복 제외."""
    gu = _gu(deal)
    out, seen = [], set()

    def add(kind, name, query, ref, price=None, basis=None):
        name = (name or "").strip()
        if not name or name in seen or len(out) >= MAX_CARDS:
            return
        seen.add(name)
        out.append({"kind": kind, "name": name, "query": query, "ref": ref, "price": price, "basis": basis})

    site = deal.meta.get("name") or deal.val("site.road_address") or deal.val("site.address_input")
    addr = deal.val("site.road_address") or deal.val("site.address_input") or ""
    if site:
        add("대상지", str(site), f"{addr} 건물 외관" if addr else str(site), "site.road_address")
    for i, r in enumerate((deal.table("comps") or {}).get("rows") or []):
        n = _strval(r.get("name"))
        if n and not str(n).startswith(("-", "실거래")) and not is_generic_name(str(n)):
            add("실거래 사례", str(n), f"{gu} {n}".strip(), f"tables.comps[{i}].ppy", r.get("ppy"), "매매 평당")
    for i, r in enumerate((deal.table("lease_comps_map") or {}).get("rows") or []):
        a = _strval(r.get("address"))
        if a and _strval(r.get("no")) not in ("-", None):
            add("임대 사례", str(a), f"{a} 빌딩", f"tables.lease_comps_map[{i}].rent", r.get("rent"), "월 임대료 평당")
    return out


def _fit(data: bytes) -> bytes | None:
    """그림인지 확인하고 가로 OUT_W 이하 JPEG 로 줄인다. 그림이 아니거나 너무 작으면 None."""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:  # noqa: BLE001 — 깨진 파일·HTML 응답
        return None
    if min(im.size) < 80:
        return None
    im = im.convert("RGB")
    if im.width > OUT_W:
        im = im.resize((OUT_W, round(im.height * OUT_W / im.width)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def search(c, query: str, size: int = 10, tally: dict | None = None) -> tuple[list[dict], str]:
    data, ts = _kakao(c, KAKAO_IMG_URL, {"query": query, "sort": "accuracy", "size": size})
    raw = data.get("documents") or []
    docs = [d for d in raw if usable_doc(d)]
    if tally is not None:
        for d in raw:
            if not usable_doc(d):
                k = str(d.get("display_sitename") or d.get("collection") or "기타")
                tally[k] = tally.get(k, 0) + 1
    # 뉴스·웹 문서 사진을 먼저, 블로그 사진은 뒤로(블로그는 건물 안 식당·인물 사진이 많음)
    pri = {"news": 0, "web": 1}
    docs.sort(key=lambda d: pri.get(str(d.get("collection") or "").lower(), 2))
    return docs, ts


def usable_doc(d: dict) -> bool:
    """건물 외관 사진일 가능성이 낮은 검색 결과(SNS·맛집·카페 글)를 뺀다."""
    if str(d.get("collection") or "").lower() in BAD_COLLECTIONS:
        return False
    txt = (str(d.get("display_sitename", "")) + " " + str(d.get("doc_url", ""))).lower()
    return not any(b in txt for b in BAD_SITES)


def fetch_one(c, docs: list[dict]):
    """검색 결과에서 내려받아 쓸 수 있는 첫 사진(원본 → 썸네일 순서). (jpeg, doc) 또는 (None, None)."""
    big = [d for d in docs if min(int(d.get("width") or 0), int(d.get("height") or 0)) >= MIN_SIDE]
    for d in big[:5]:
        try:
            raw, _ = c.get(d["image_url"], {}, kind="bytes", retries=0)
        except Exception:  # noqa: BLE001 — 원본 사이트가 막혀도 다음 후보
            continue
        jpg = _fit(raw)
        if jpg:
            return jpg, d
    for d in docs[:3]:
        if not d.get("thumbnail_url"):
            continue
        try:
            raw, _ = c.get(d["thumbnail_url"], {}, kind="bytes", retries=0)
        except Exception:  # noqa: BLE001
            continue
        jpg = _fit(raw)
        if jpg:
            return jpg, d
    return None, None


AERIAL_ZOOM = 18                 # 대상지 항공사진 확대 단계(브이월드 최대 부근, 건물 윤곽이 보이는 수준)


def aerial(deal, c, n: str, point=None) -> Fact | None:
    """항공사진(디자인 D4): 대상지는 기본 사진, 비교 사례는 웹 사진이 없을 때 사례 좌표로. 실패하면 None."""
    lon, lat = point if point else (deal.val("site.lon"), deal.val("site.lat"))
    if lon is None or lat is None or not deal.path:
        return None
    try:
        from .apis import vworld_map
        png, src = vworld_map(c, lon, lat, zoom=AERIAL_ZOOM, size=(900, 600), basemap="PHOTO")
    except Exception:  # noqa: BLE001 — 키 없음·점검 중이면 웹 사진으로
        return None
    p = deal.path.parent / "assets" / f"aerial_{n}.png"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(png)
    deal.add_source(src)
    return Fact(f"assets/aerial_{n}.png", None, src.id, src.as_of, "api", note="항공사진(브이월드) — 촬영 시점 확인")


def collect(deal, c, status, log=None):
    try:
        key("KAKAO_REST_KEY")
        has_kakao = True
    except Exception:  # noqa: BLE001 — 키 없으면 항공사진만, 나머지는 사진 자리
        has_kakao = False
        status["photos"] = "KAKAO_REST_KEY 없음(항공사진 외에는 사진 자리로 표시)"
    if not deal.path:
        status["photos"] = "저장 위치 없음"
        return
    cands = candidates(deal)
    if not cands:
        status["photos"] = "사진을 찾을 대상 없음"
        return
    rows, got, aerials = [], 0, 0
    for i, cd in enumerate(cands, start=1):
        n = str(i)
        pf = cd.get("price")
        price = (Fact.model(pf.value, pf.unit, [cd["ref"]], f"{cd['basis']} — 비교 사례 표의 값")
                 if isinstance(pf, Fact) and isinstance(pf.value, (int, float)) else None)
        row = {"no": n, "kind": cd["kind"], "name": cd["name"], "basis": cd.get("basis") or "-",
               "price": price, "site": Fact.blank()}
        af = aerial(deal, c, n) if cd["kind"] == "대상지" else None
        if af:                                             # 대상지는 항공사진이 기본, 웹 사진은 보조
            deal.set(f"images.photo_{n}", af)
            row["site"] = Fact("브이월드 항공사진", None, af.source_id, af.as_of, "api")
            aerials += 1
            rows.append(row)
            continue
        if not has_kakao:
            rows.append(row)
            continue
        try:
            docs, ts = search(c, cd["query"], tally=deal.meta.setdefault("photo_docs_dropped", {}))
            jpg, d = fetch_one(c, docs) if docs else (None, None)
        except Exception as e:  # noqa: BLE001 — 검색 실패는 그 카드만 빈칸
            jpg, d, ts = None, None, None
            status[f"photos_{n}"] = str(e)[:120]
        if not (jpg and d):
            pt = (deal.meta.get("lease_comp_points") or {}).get(cd["name"]) if cd["kind"] == "임대 사례" else None
            af = aerial(deal, c, n, pt) if pt else None
            if af:
                deal.set(f"images.photo_{n}", af)
                row["site"] = Fact("브이월드 항공사진", None, af.source_id, af.as_of, "api")
                aerials += 1
                rows.append(row)
                continue
        if jpg and d:
            p = deal.path.parent / "assets" / f"photo_{n}.jpg"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(jpg)
            sitename = str(d.get("display_sitename") or "").strip() or "웹"
            sid = f"WEB_PHOTO_{n}"
            deal.add_source(Source(id=sid, title="웹 사진(카카오 이미지 검색)", publisher=sitename,
                                   url=d.get("doc_url"), retrieved_at=ts, as_of=(ts or "")[:10] or None,
                                   method="api", note=f"{cd['name']} — {sitename} 게시 사진. 출처·사용권 확인 필요"))
            deal.set(f"images.photo_{n}", Fact(f"assets/photo_{n}.jpg", None, sid, (ts or "")[:10] or None, "api",
                                               note="웹 사진 — 같은 건물인지·사용권 확인 필요"))
            row["site"] = Fact(sitename, None, sid, (ts or "")[:10] or None, "api")
            got += 1
        rows.append(row)
    if not has_kakao and not aerials:
        return
    deal.set_table("photo_cards", "사진 비교 대상", [
        {"key": "no", "label": "번호", "w": 0.4}, {"key": "kind", "label": "구분"},
        {"key": "name", "label": "이름", "w": 2}, {"key": "basis", "label": "단가 기준"},
        {"key": "price", "label": "단가(만원/평)", "fmt": ",.1f"}, {"key": "site", "label": "사진 출처"}], rows)
    if got:
        deal.review.append({"path": "tables.photo_cards", "kind": "사진",
                            "reason": f"웹 사진 {got}장 — 같은 건물인지, 사용권(저작권)이 있는지 확인 필요"})
    deal.set("market.photo_count", Fact.model(got + aerials, "장", ["tables.photo_cards"]))
    if got or aerials:
        status["photos"] = f"ok(웹 {got} + 항공 {aerials} / {len(cands)}장)"
    elif has_kakao:
        status["photos"] = f"사진 못 찾음(0/{len(cands)})"
