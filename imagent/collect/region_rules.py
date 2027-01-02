"""지역 기준 — 주소의 시·군 도시계획 조례에서 용도지역별 건폐율·용적률을 읽는다(전국, 키 없음).

국가법령정보센터의 한글주소(https://www.law.go.kr/자치법규/성남시도시계획조례)로 조례를 찾고 본문의
'용도지역 안에서의 건폐율/용적률' 조문에서 용도지역별 숫자를 읽는다. 읽은 값은 원문 문장·조문·시행일과 함께 저장하고,
사람이 원문과 대조하기 전까지는 '원문 대조 전'으로 표시한다. 못 읽은 값은 지어내지 않고 시행령 상한만 알려 준다.
서울은 검토 매트릭스(web/site_matrix.json)에 이미 들어 있어 여기서 찾지 않는다.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import time
from pathlib import Path
from urllib.parse import quote

from .. import storage
from .http import CollectError, NetworkError

LAW = "https://www.law.go.kr/"
SIDO = {"서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시", "광주": "광주광역시", "대전": "대전광역시",
        "울산": "울산광역시", "세종": "세종특별자치시", "경기": "경기도", "강원": "강원특별자치도", "충북": "충청북도", "충남": "충청남도",
        "전북": "전북특별자치도", "전남": "전라남도", "경북": "경상북도", "경남": "경상남도", "제주": "제주특별자치도"}
OLD_SIDO = {"강원도": "강원", "전라북도": "전북", "제주도": "제주", "세종시": "세종"}
# 국토계획법 시행령 제84조(건폐율)·제85조(용적률)의 용도지역별 상한(%)
NATIONAL = {"제1종전용주거지역": (50, 100), "제2종전용주거지역": (50, 150), "제1종일반주거지역": (60, 200), "제2종일반주거지역": (60, 250),
            "제3종일반주거지역": (50, 300), "준주거지역": (70, 500), "중심상업지역": (90, 1500), "일반상업지역": (80, 1300),
            "근린상업지역": (70, 900), "유통상업지역": (80, 1100), "전용공업지역": (70, 300), "일반공업지역": (70, 350), "준공업지역": (70, 400),
            "보전녹지지역": (20, 80), "생산녹지지역": (20, 100), "자연녹지지역": (20, 100), "보전관리지역": (20, 80), "생산관리지역": (20, 80),
            "계획관리지역": (40, 100), "농림지역": (20, 80), "자연환경보전지역": (20, 80)}
FAR_MIN = {"전용주거": 50, "일반주거": 100, "준주거": 200, "상업": 200, "공업": 150}          # 제85조 하한. 이보다 작으면 잘못 읽었을 수 있다
MERGED = {"광주광역시": "전남광주통합특별시"}      # 이름이 바뀐 지자체: 옛 이름으로 못 찾으면 새 이름으로
NATIONAL_URL = "https://www.law.go.kr/법령/국토의계획및이용에관한법률시행령"
HOME_WORDS = re.compile(r"공동주택|주거복합|오피스텔|생활숙박|주거용|아파트")
HOME_ASSETS = ["housing", "officetel", "senior"]
OTHER_ASSETS = ["office", "datacenter", "retail", "hotel", "extension"]


def region_of(address: str) -> dict | None:
    """주소 → 조례를 정하는 지자체. 특별·광역시와 세종·제주는 시·도, 도는 시·군(구는 시 조례를 따른다)."""
    w = (address or "").split()
    if len(w) < 2:
        return None
    short = OLD_SIDO.get(w[0]) or next((k for k, v in SIDO.items() if w[0] in (k, v, k + "시")), None)
    if not short:
        return None
    full = SIDO[short]
    if not full.endswith("도") or short == "제주":
        gu = w[1] if len(w) > 2 and re.fullmatch(r"[가-힣]+[구군]", w[1]) else None      # 건축·주차장 조례는 구·군에 따로 있을 수 있다
        return {"key": f"{full} {gu}" if gu else full, "sido": short, "name": full, "gu": gu}
    if not re.fullmatch(r"[가-힣]+[시군]", w[1]):
        return None
    return {"key": f"{full} {w[1]}", "sido": short, "name": w[1]}


# ── 원문 읽기 ───────────────────────────────────────────
def _text(page: str) -> str:
    t = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))


def _percents(s: str) -> list[float]:
    """'1천300퍼센트', '1,000퍼센트', '100분의 60' → 숫자. 괄호 안 개정일 같은 다른 숫자는 읽지 않는다."""
    out = []
    for m in re.finditer(r"100분의\s*(\d+)|(\d[\d,]*)\s*천\s*(\d*)\s*(?:퍼센트|%|％)|(\d[\d,]*(?:\.\d+)?)\s*(?:퍼센트|%|％)", s):
        if m.group(1):
            out.append(float(m.group(1)))
        elif m.group(2):
            out.append(int(m.group(2).replace(",", "")) * 1000 + int(m.group(3) or 0))
        else:
            out.append(float(m.group(4).replace(",", "")))
    return out


def _article(text: str, word: str) -> tuple[str, str] | None:
    """본문에서 '제○조(용도지역 안에서의 건폐율)' 조문 하나. 부칙의 적용례와 다른 조문은 고르지 않는다."""
    for m in re.finditer(r"제\s?(\d+)\s?조(의\s?\d+)?\s?\(\s?용도지역\s?(?:안)?에서의\s?" + word + r"\s?\)", text):
        rest = text[m.end():]
        end = re.search(r"제\s?\d+\s?조(?:의\s?\d+)?\s?\((?!\s?제)", rest)
        body = rest[:end.start() if end else 6000]
        if sum(z in body.replace(" ", "") for z in NATIONAL) >= 5:
            return f"제{m.group(1)}조{(m.group(2) or '').replace(' ', '')}", body
    return None


def parse(text: str) -> dict:
    """조례 본문 → {bcr|far: {article, zones: {용도지역: {general, home, text, note}}, extra}}. general·home 은 % (home: 주거 용도가 든 건물)."""
    out = {}
    for key, word, i in (("bcr", "건폐율", 0), ("far", "용적률", 1)):
        a = _article(text, word)
        if not a:
            continue
        art, body = a
        first = re.split(r"\s②", body, maxsplit=1)
        items = re.split(r"\s(?=\d{1,2}\.\s?(?:제\s?\d\s?종|[가-힣]))", first[0])
        zones = {}
        for it in items:
            m = re.match(r"\d{1,2}\.\s?((?:제\s?\d\s?종\s?)?[가-힣]+\s?지역)\s?[:：]", it)
            name = m.group(1).replace(" ", "") if m else ""
            vals = _percents(it[m.end():]) if m else []
            if name not in NATIONAL or not vals or name in zones:
                continue
            lead, low = vals[0], min(vals)
            body_txt = re.sub(r"\s*[<\[(]\s?(?:개정|신설|전문개정)[^>\])]*[>\])]", "", it[m.end():]).strip()
            # 낮은 값의 조건이 주거 용도면 주거에만, 그 밖의 조건(대지면적 등)이면 모든 용도에 낮은 값을 쓴다
            general = lead if low == lead or HOME_WORDS.search(body_txt) else low
            z = {"general": general, "home": low, "text": body_txt[:400]}
            if max(general, low) > NATIONAL[name][i]:
                z["note"] = f"시행령 상한 {NATIONAL[name][i]}%보다 큼. 특례인지 원문 확인 필요"
            elif i and min(general, low) < next((v for k, v in FAR_MIN.items() if k in name), 50):
                z["note"] = "시행령 하한보다 작음. 잘못 읽었을 수 있어 원문 확인 필요"
            zones[name] = z
        extra = [p.strip()[:260] for p in re.split(r"\s(?=[②-⑳])", " " + first[1] if len(first) > 1 else "") if HOME_WORDS.search(p)][:3]
        if zones:
            out[key] = {"article": art, "zones": zones, "extra": extra}
    return out


def _page(client, url: str) -> str:
    for wait in (1.5, 3, 0):                    # 연결은 되는데 빈 화면이 올 때가 있어 다시 부른다
        data, _ = client.get(url, {}, kind="bytes", retries=3)
        if data.strip():
            break
        time.sleep(wait)
    return data.decode("utf-8", "replace")


def find_ordinance(client, title: str) -> dict | None:
    """한글주소로 자치법규를 찾는다. 없으면 None, 연결이 안 되면 NetworkError(없다는 뜻이 아니다)."""
    url = LAW + "자치법규/" + title.replace(" ", "")
    page = _page(client, LAW + quote("자치법규/" + title.replace(" ", "")))
    m = re.search(r'id="ordinSeq"\s+value="(\d+)"', page)
    if not m:
        if "한글 주소명" in page or "한글주소명" in page:
            return None
        raise NetworkError("국가법령정보센터가 빈 화면을 돌려줌")
    t = re.search(r"([가-힣A-Za-z·ㆍ\s]+조례)\s*\[시행\s*([\d.\s]+)\]", html.unescape(page))
    eff = re.findall(r"\d+", t.group(2)) if t else []
    return {"title": re.sub(r"\s+", " ", t.group(1)).strip() if t else title, "url": url, "seq": m.group(1),
            "effective": "-".join([eff[0], *(x.zfill(2) for x in eff[1:3])]) if len(eff) >= 3 else None}


def research(address: str, client, today: str | None = None) -> dict:
    """지역 하나를 조사한다. 조례마다 결과(찾음·없음·연결 실패)를 따로 남긴다."""
    r = region_of(address)
    if not r:
        raise ValueError("주소에서 시·도와 시·군을 읽지 못했습니다. 예: 경기도 성남시 분당구 …")
    today = today or (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).date().isoformat()
    out = {**r, "checked": today, "confirmed": None, "plan": None, "links": [], "problems": []}
    jobs = (("plan", "도시계획 조례", ("도시계획조례", "군계획조례", "군관리계획조례")),
            ("building", "건축 조례", ("건축조례",)),
            ("parking", "주차장 조례", ("주차장조례", "주차장설치및관리조례")))
    for kind, label, tails in jobs:
        hit, err = None, None
        names = [r["name"], *([MERGED[r["name"]]] if r["name"] in MERGED else [])]
        if kind != "plan" and r.get("gu"):
            names.insert(0, f"{r['name']}{r['gu']}")
        for title in (n + t for n in names for t in tails):
            try:
                hit = find_ordinance(client, title)
            except CollectError as e:
                err = str(e)
                continue
            if hit:
                break
        if not hit:
            out["problems"].append({"kind": kind, "name": label, "retry": bool(err),
                                    "why": "연결이 끊겨 찾지 못함. 다시 시도해 주세요" if err else "이 이름의 조례를 찾지 못함"})
            continue
        pending = bool(hit["effective"] and hit["effective"] > today)      # 아직 시행 전인 개정본이 먼저 나올 수 있다
        out["links"].append({"kind": kind, "name": label, "pending": pending, **{k: hit[k] for k in ("title", "url", "effective")}})
        if kind != "plan":
            continue
        try:
            rules = parse(_text(_page(client, f"{LAW}LSW/ordinInfoR.do?ordinSeq={hit['seq']}")))
        except CollectError:
            out["problems"].append({"kind": kind, "name": label, "retry": True, "why": "본문 연결이 끊김. 다시 시도해 주세요"})
            continue
        if rules:
            out["plan"] = {"title": hit["title"], "url": hit["url"], "effective": hit["effective"], "pending": pending, **rules}
        for k, w in (("bcr", "건폐율"), ("far", "용적률")):
            if k not in rules:
                out["problems"].append({"kind": kind, "name": w, "retry": False, "why": f"조례는 찾았지만 {w} 조문을 읽지 못함. 원문에서 직접 확인"})
    return out


# ── 저장: 한 번 조사한 지역은 다시 조사하지 않는다 ─────────────
def _slug(key: str) -> str:
    return f"regions/{key.replace(' ', '_')}.json"


def save(rule: dict, folder: Path) -> None:
    storage.put_json(_slug(rule["key"]), rule, folder)


def load(key: str, folder: Path) -> dict | None:
    return storage.get_json(_slug(key), folder)


# ── 검토 매트릭스 항목으로 바꾸기 ───────────────────────────
def items(region: dict, rule: dict | None, zones: list[str]) -> list[dict]:
    """부지의 용도지역에 맞는 항목. 조례 값이 없으면 시행령 상한을 임시 한도로 준다."""
    out = []
    for z in dict.fromkeys(str(x).replace(" ", "") for x in zones or []):
        if z not in NATIONAL:
            continue
        for key, word, i in (("bcr", "건폐율", 0), ("far", "용적률", 1)):
            plan = (rule or {}).get("plan") or {}
            got = (plan.get(key) or {}).get("zones", {}).get(z)
            when = [{"input": "zones", "op": "contains", "value": z}]
            if not got:
                out.append({"id": f"nation-{key}-{z}", "kind": "law", "name_ko": f"{z} {word}: 시행령 상한", "assets": [], "scope": "nation", "when": when,
                            "effect": {f"{key}_max_pct": NATIONAL[z][i]}, "gives_ko": f"시행령 상한 {NATIONAL[z][i]}%. {region['name']} 조례는 이보다 낮을 수 있음",
                            "asks_ko": f"{region['name']} 도시계획 조례의 {word} 확인", "auto": "yes", "ask_person_ko": None, "conflicts": [], "confidence": "unconfirmed",
                            "source": {"title": "국토의 계획 및 이용에 관한 법률 시행령", "article": f"제{84 + i}조", "url": NATIONAL_URL}})
                continue
            src = {"title": plan["title"], "article": plan[key]["article"], "url": plan["url"], "effective": plan["effective"], "checked": rule["checked"]}
            split = got["general"] != got["home"]
            for suffix, assets, v in (("home", HOME_ASSETS, got["home"]), ("general", OTHER_ASSETS, got["general"])) if split else (("all", [], got["general"]),):
                extra = plan[key]["extra"] if suffix != "general" else []
                out.append({"id": f"region-{key}-{z}-{suffix}", "kind": "law", "assets": assets, "scope": "region", "when": when,
                            "name_ko": f"{z} {word}" + (" (주거 용도가 든 건물)" if suffix == "home" else ""),
                            "effect": {f"{key}_max_pct": v, "note": "\n".join(x for x in (f"{plan['effective']}에 시행되는 개정본이라 지금 적용되는 값과 다를 수 있음" if plan.get("pending") else None, got.get("note"), *(f"같은 조문: {e}" for e in extra)) if x) or None},
                            "gives_ko": f"{v:g}% 이하. 조례 문장: {got['text']}", "asks_ko": None, "auto": "yes", "ask_person_ko": None, "conflicts": [],
                            "source": src, "confidence": "law" if rule.get("confirmed") else "unconfirmed"})
        if z.endswith("상업지역") and (rule or {}).get("plan"):
            plan = rule["plan"]
            out.append({"id": f"region-mix-{z}", "kind": "law", "name_ko": f"{z} 주거복합의 용적률 별도 표", "assets": HOME_ASSETS, "scope": "region",
                        "when": [{"input": "zones", "op": "contains", "value": z}], "effect": None, "auto": "no", "conflicts": [], "confidence": "unconfirmed",
                        "gives_ko": "상업지역에 주거를 섞으면 주거 비율에 따라 용적률을 더 낮게 정한 별표가 있을 수 있음. 위 값보다 낮아질 수 있음", "asks_ko": None,
                        "ask_person_ko": "조례 별표의 주거 비율별 용적률을 확인하고, 낮으면 왼쪽 용적률을 고쳤나요?",
                        "source": {"title": plan["title"], "article": (plan.get("far") or {}).get("article", ""), "url": plan["url"], "effective": plan["effective"]}})
    return out


def status(address: str, zones: list[str], folder: Path, rule: dict | None = None) -> dict | None:
    """화면 1단계에 보여 줄 지역 상태: 있는 기준·없는 기준·매트릭스 항목."""
    r = region_of(address)
    if not r or r["sido"] == "서울":
        return None
    rule = rule or load(r["key"], folder)
    plan = (rule or {}).get("plan") or {}
    known = [z for z in zones or [] if str(z).replace(" ", "") in (plan.get("far") or {}).get("zones", {})]
    return {**r, "checked": (rule or {}).get("checked"), "confirmed": (rule or {}).get("confirmed"), "ready": bool(known) and len(known) == len(zones or []),
            "links": (rule or {}).get("links") or [], "problems": (rule or {}).get("problems") or [], "items": items(r, rule, zones)}


def confirm(key: str, folder: Path, today: str) -> dict:
    """사람이 원문과 대조했다고 표시한다."""
    rule = load(key, folder)
    if not rule or not rule.get("plan"):
        raise ValueError("조사한 값이 없어 대조 표시를 할 수 없습니다")
    rule["confirmed"] = today
    save(rule, folder)
    return rule


if __name__ == "__main__":                    # 손으로 확인: python -m imagent.collect.region_rules "경기도 성남시 …"
    import sys
    from .http import Client
    print(json.dumps(research(sys.argv[1], Client(timeout=40)), ensure_ascii=False, indent=1))
