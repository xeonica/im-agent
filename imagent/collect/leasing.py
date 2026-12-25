"""오피스 임대차 자료 — 리서치 회사 임대안내문(브로셔)에서 평당 보증금·임대료·관리비를 읽어 권역별로 모은다.

사용자 규칙(2026-12-17): 시장조사는 리서치 회사의 안내문을 최우선으로 쓴다.
- 입력: 안내문 PDF 또는 그 텍스트(pdftotext -layout, 드라이브 텍스트 추출).
- 읽는 값: 한 건물의 층별 (보증금, 임대료, 관리비) 원/3.3㎡ 세 숫자. 형식이 회사마다 달라서
  숫자 세 개가 '보증금 ≈ 임대료의 5~15배, 관리비 ≈ 임대료의 15~80%' 관계일 때만 임대 조건으로 본다.
- 위치: 숫자 앞에 나온 가장 가까운 주소(구) 또는 권역 표시(CBD·GBD·YBD).
- 개인정보: 담당자 이름·전화·메일은 읽지도 저장하지도 않는다. 데이터셋에는 출처 파일명·위치·숫자만.
"""
from __future__ import annotations

import csv
import re
import statistics as st
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "leasing"
DATASET = DATA_DIR / "office_leasing_2026-12.csv"          # 최신 월. 직전 월 파일은 비교용으로 남겨 둔다
PREV_DATASET = DATA_DIR / "office_leasing_2026-11.csv"
SOURCE = {"title": "리서치 회사 오피스 임대안내문 2026년 12월(젠스타메이트·에스원·교보리얼코·알스퀘어·JLL·에이커트리) — 권역별 집계",
          "publisher": "각 리서치·자문사(사용자 제공 드라이브 폴더)", "as_of": "2026-12"}
PREV_SOURCE = {"title": "리서치 회사 오피스 임대안내문 2026년 11월(교보리얼코·젠스타메이트·세빌스·JLL·알스퀘어·에스원 등) — 권역별 집계",
               "publisher": "각 리서치·자문사(사용자 제공 드라이브 폴더)", "as_of": "2026-11"}
MIN_N = 5          # 이보다 적은 표본이면 직전 월 집계를 쓴다(중앙값이 한두 건에 끌려가지 않게)

SEOUL_GU = ("종로구", "중구", "용산구", "성동구", "광진구", "동대문구", "중랑구", "성북구", "강북구", "도봉구", "노원구",
            "은평구", "서대문구", "마포구", "양천구", "강서구", "구로구", "금천구", "영등포구", "동작구", "관악구",
            "서초구", "강남구", "송파구", "강동구")
ZONE_OF_GU = {"중구": "CBD", "종로구": "CBD", "강남구": "GBD", "서초구": "GBD", "영등포구": "YBD", "마포구": "YBD"}
ZONE_LABEL = {"CBD": "CBD", "GBD": "GBD", "YBD": "YBD", "BBD": "BBD", "도심권": "CBD", "강남권": "GBD",
              "여의도권": "YBD", "분당권": "BBD", "판교": "BBD"}

_ADDR = re.compile(r"(?:서울(?:특별시)?\s*)?(" + "|".join(SEOUL_GU) + r")\s+([가-힣0-9]+(?:로|길|동|가)\s*[0-9]+(?:-[0-9]+)?(?:길\s*[0-9]+(?:-[0-9]+)?)?)")
_ADDR_GG = re.compile(r"(성남시\s*분당구|분당구|하남시|과천시|수원시\s*[가-힣]+구|용인시\s*[가-힣]+구)\s+([가-힣0-9]+(?:로|길|동)\s*[0-9]+(?:-[0-9]+)?)")
_LABEL = re.compile(r"(?<![A-Za-z])(CBD|GBD|YBD|BBD)(?![A-Za-z])|(도심권|강남권|여의도권|분당권)")
_NUM = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d{4,8})(?![\d,])")
# 개인정보 패턴 — 이 줄들은 읽기 전에 지운다
_PII = [re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), re.compile(r"\b0\d{1,2}[.\- )]\d{3,4}[.\- ]\d{4}\b")]


def scrub(text: str) -> str:
    for p in _PII:
        text = p.sub(" ", text)
    return text


def _plausible(dep, rent, mgmt):
    return (20_000 <= rent <= 400_000 and 5 * rent <= dep <= 15 * rent
            and 0.15 * rent <= mgmt <= 0.8 * rent)


def parse_text(text: str, source: str) -> list[dict]:
    """텍스트에서 (보증금, 임대료, 관리비) 원/평 세 값과 위치 단서를 뽑는다."""
    text = scrub(text)
    cues = []
    for m in _ADDR.finditer(text):
        gu = m.group(1)
        cues.append((m.start(), {"gu": gu, "address": f"서울 {gu} {re.sub(r'\s+', ' ', m.group(2))}",
                                 "zone": ZONE_OF_GU.get(gu, "ETC")}))
    for m in _ADDR_GG.finditer(text):
        g = re.sub(r"\s+", " ", m.group(1))
        cues.append((m.start(), {"gu": g, "address": f"경기 {g} {re.sub(r'\s+', ' ', m.group(2))}",
                                 "zone": "BBD" if "분당" in g else "GG"}))
    for m in _LABEL.finditer(text):
        lab = m.group(1) or m.group(2)
        cues.append((m.start(), {"gu": None, "address": None, "zone": ZONE_LABEL[lab]}))
    cues.sort(key=lambda x: x[0])
    nums = [(m.start(), int(m.group(1).replace(",", ""))) for m in _NUM.finditer(text)]
    out, i = [], 0
    while i + 2 < len(nums):
        (p0, a), (_, b), (_, c) = nums[i], nums[i + 1], nums[i + 2]
        if _plausible(a, b, c):
            cue = None
            addr_cue = None
            for pos, cv in cues:
                if pos > p0:
                    break
                cue = cv
                if cv["address"]:
                    addr_cue = (pos, cv)
            zone = cue["zone"] if cue else None
            rec = {"source": source, "pos": p0, "zone": zone,
                   "gu": addr_cue[1]["gu"] if addr_cue else None,
                   "address": addr_cue[1]["address"] if addr_cue else None,
                   "deposit_won_py": a, "rent_won_py": b, "mgmt_won_py": c}
            # 주소 단서가 권역 표시보다 앞이면(다른 권역 장으로 넘어간 것) 주소를 버린다
            if addr_cue and cue and not cue["address"] and ZONE_OF_GU.get(addr_cue[1]["gu"], "ETC") != zone:
                rec["gu"] = rec["address"] = None
            out.append(rec)
            i += 3
        else:
            i += 1
    return out


_DEP_RULE = re.compile(r"보증금\s*[:：]\s*임대료\s*[xX×]\s*(\d{1,2})\s*개월")
_MONEY = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d{4,8})(?![\d,.]|\s*m²|\s*㎡|\s*평)")
_RENT_HDR = re.compile(r"임대료\s*/\s*3\.3")


def parse_rent_pages(text: str, source: str) -> list[dict]:
    """임대료·관리비만 표에 있고 보증금은 '보증금: 임대료 X N개월'로 적은 안내문(JLL 형식).

    쪽('-----' 구분)마다 주소 하나와 표의 첫 (임대료, 관리비) 쌍을 읽는다. 보증금은 문서에 적힌 개월 수로만 계산하고,
    규칙이 없는 쪽은 버린다(지어내지 않음).
    """
    text = scrub(text)
    doc_rule = _DEP_RULE.search(text)
    out = []
    pos = 0
    for page in re.split(r"\n-{5,}\n", text):
        start = pos
        pos += len(page) + 7
        h = _RENT_HDR.search(page)
        a = _ADDR.search(page)
        rule = _DEP_RULE.search(page) or doc_rule
        if not (h and a and rule) or "공실 없음" in page:
            continue
        # 면적(예: 27,302.60m²)·소수는 금액이 아니다
        nums = [int(m.group(1).replace(",", "")) for m in _MONEY.finditer(page[h.end():])]
        rent = next((n for n in nums if 20_000 <= n <= 400_000), None)
        if rent is None:
            continue
        rest = nums[nums.index(rent) + 1:]
        mgmt = next((n for n in rest if 0.15 * rent <= n <= 0.8 * rent), None)
        if mgmt is None:
            continue
        gu = a.group(1)
        out.append({"source": source, "pos": start, "zone": ZONE_OF_GU.get(gu, "ETC"), "gu": gu,
                    "address": f"서울 {gu} {re.sub(r'\s+', ' ', a.group(2))}",
                    "deposit_won_py": rent * int(rule.group(1)), "rent_won_py": rent, "mgmt_won_py": mgmt})
    return out


def by_building(recs: list[dict]) -> list[dict]:
    """같은 출처·주소(없으면 권역+순번 블록)의 층별 값을 건물 하나로 묶고 중앙값을 쓴다."""
    groups: dict[tuple, list] = {}
    for r in recs:
        key = (r["source"], r["address"] or f"{r['zone']}#{r['pos'] // 4000}")
        groups.setdefault(key, []).append(r)
    rows = []
    for (src, key), g in groups.items():
        zone = st.mode([x["zone"] for x in g if x["zone"]] or [None])
        rows.append({"source_file": src, "zone": zone or "", "gu": g[0]["gu"] or "", "address": g[0]["address"] or "",
                     "floors_listed": len(g),
                     "deposit_won_py": round(st.median(x["deposit_won_py"] for x in g)),
                     "rent_won_py": round(st.median(x["rent_won_py"] for x in g)),
                     "mgmt_won_py": round(st.median(x["mgmt_won_py"] for x in g))})
    return rows


def dedupe(rows: list[dict]) -> list[dict]:
    """여러 회사가 같은 건물을 올린 경우(주소 같음) 한 건으로: 출처 목록을 합치고 값은 중앙값."""
    out, seen = [], {}
    for r in rows:
        if not r["address"]:
            out.append({**r, "sources": r["source_file"]})
            continue
        k = r["address"]
        if k in seen:
            seen[k].append(r)
        else:
            seen[k] = [r]
    for k, g in seen.items():
        out.append({**g[0], "sources": "; ".join(sorted({x["source_file"] for x in g})),
                    "floors_listed": sum(x["floors_listed"] for x in g),
                    "deposit_won_py": round(st.median(x["deposit_won_py"] for x in g)),
                    "rent_won_py": round(st.median(x["rent_won_py"] for x in g)),
                    "mgmt_won_py": round(st.median(x["mgmt_won_py"] for x in g))})
    return out


FIELDS = ["zone", "gu", "address", "floors_listed", "deposit_won_py", "rent_won_py", "mgmt_won_py", "sources"]


def build_dataset(text_dir: Path, out_csv: Path = DATASET) -> dict:
    """text_dir 의 *.txt 를 읽어 건물별 데이터셋(csv)을 만든다. 같은 문서의 pdf·드라이브 텍스트가 둘 다 있으면 하나만."""
    text_dir = Path(text_dir)
    files = sorted(text_dir.glob("*.txt"))
    stems = {}
    for f in files:
        base = f.name.replace(".drive.txt", "").replace(".txt", "")
        if base not in stems or f.name.endswith(".drive.txt") is False:
            stems[base] = f
    rows, per_file = [], {}
    for base, f in sorted(stems.items()):
        txt = f.read_text(encoding="utf-8", errors="ignore")
        recs = parse_text(txt, base)
        if _DEP_RULE.search(txt):            # 보증금을 개월 수로만 적은 형식(JLL 등)
            seen = {r["address"] for r in recs if r["address"]}
            recs += [r for r in parse_rent_pages(txt, base) if r["address"] not in seen]
        b = by_building(recs)
        per_file[base] = {"floors": len(recs), "buildings": len(b)}
        rows += b
    rows = [r for r in dedupe(rows) if r["zone"]]
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in sorted(rows, key=lambda x: (x["zone"], x["gu"], x["address"])):
            w.writerow(r)
    load.cache_clear()
    return {"files": per_file, "buildings": len(rows), "csv": str(out_csv)}


@lru_cache(maxsize=4)
def load(path: str = str(DATASET)) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    with p.open(encoding="utf-8") as fh:
        return [{**r, **{k: float(r[k]) for k in ("deposit_won_py", "rent_won_py", "mgmt_won_py", "floors_listed")}}
                for r in csv.DictReader(fh)]


def zone_stats(zone: str, path: str = str(DATASET)) -> dict | None:
    rows = [r for r in load(path) if r["zone"] == zone]
    if not rows:
        return None
    rent = [r["rent_won_py"] for r in rows]
    mg = [r["mgmt_won_py"] for r in rows if r["mgmt_won_py"]]
    return {"zone": zone, "n": len(rows), "n_mgmt": len(mg),
            "rent_ppy": round(st.median(rent) / 1e4, 2), "mgmt_ppy": round(st.median(mg) / 1e4, 2) if mg else None,
            "rent_p25": round(st.quantiles(rent, n=4)[0] / 1e4, 2) if len(rent) >= 4 else None,
            "rent_p75": round(st.quantiles(rent, n=4)[2] / 1e4, 2) if len(rent) >= 4 else None,
            "deposit_ppy": round(st.median(r["deposit_won_py"] for r in rows) / 1e4, 1)}


def source_id(src: dict) -> str:
    return "LEASING_FLYERS_" + src["as_of"].replace("-", "_")


def zone_stats_latest(zone: str) -> tuple[dict | None, dict]:
    """최신 월 집계. 표본이 MIN_N 미만이면 직전 월 집계와 그 출처를 돌려준다."""
    cur = zone_stats(zone)
    if cur and cur["n"] >= MIN_N:
        return cur, SOURCE
    prev = zone_stats(zone, str(PREV_DATASET))
    if prev and prev["n"] >= MIN_N:
        return prev, PREV_SOURCE
    return cur, SOURCE


def all_zone_stats(path: str = str(DATASET)) -> list[dict]:
    zones = sorted({r["zone"] for r in load(path)})
    return [zone_stats(z, path) for z in zones]


# ---------------------------------------------------------------- 건물 연면적(모델링 고도화 M2)
# 임대안내문의 '연면적'을 주소별로 모아, 건축물대장을 못 받았을 때 임대면적 추정의 대체 경로로 쓴다.
GFA_DATASET = DATA_DIR / "building_gfa.csv"
GFA_SOURCE = {"title": "리서치 회사 오피스 임대안내문(2026년 11월) — 건물별 연면적", "publisher": "각 리서치·자문사(사용자 제공 드라이브 폴더)",
              "as_of": "2026-11"}
_GFA = re.compile(r"연면적(?:\s*\(GFA\))?\**\s*[:：]?\s*\**\s*([\d,]+(?:\.\d+)?)\s*(3\.3\s*㎡|3\.3\s*m²|평|m²|㎡|m2)")
GFA_WINDOW = 700          # '연면적' 앞 이 글자 수 안의 가장 가까운 주소만(앞 건물 주소가 섞이지 않게)


def parse_gfa(text: str, source: str) -> list[dict]:
    """(주소, 연면적㎡) — 주소는 '연면적' 바로 앞(사이에 다른 '연면적' 없음)에 적힌 것만."""
    text = scrub(text)
    cues = [(m.start(), f"서울 {m.group(1)} {re.sub(r'\\s+', ' ', m.group(2))}") for m in _ADDR.finditer(text)]
    hits = list(_GFA.finditer(text))
    out, prev = [], -1
    for m in hits:
        before = [c for c in cues if prev < c[0] < m.start() and m.start() - c[0] <= GFA_WINDOW]
        prev = m.start()
        if not before:
            continue
        v = float(m.group(1).replace(",", ""))
        unit = m.group(2).replace(" ", "")
        m2 = v * 3.305785 if unit in ("3.3㎡", "3.3m²", "평") else v
        if not 300 <= m2 <= 1_000_000:
            continue
        out.append({"address": before[-1][1], "gfa_m2": round(m2, 1), "source": source})
    return out


def build_gfa_index(text_dirs: list[Path], out_csv: Path = GFA_DATASET) -> dict:
    rows = []
    for d in text_dirs:
        for f in sorted(Path(d).glob("*.txt")):
            src = re.sub(r"\.drive$", "", f.stem).replace(" ", "_")
            rows.extend(parse_gfa(f.read_text(encoding="utf-8", errors="ignore"), src))
    by = {}
    for r in rows:
        by.setdefault(r["address"], []).append(r)
    out = []
    for a, rs in sorted(by.items()):
        vals = sorted({r["gfa_m2"] for r in rs})
        # 같은 주소에 연면적이 여럿(동별·타워별)이면 어느 건물인지 모르므로 쓰지 않는다
        if max(vals) > min(vals) * 1.03:
            continue
        out.append({"address": a, "gfa_m2": round(st.median(vals), 1),
                    "sources": ";".join(sorted({r["source"] for r in rs}))})
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["address", "gfa_m2", "sources"])
        w.writeheader()
        w.writerows(out)
    return {"rows": len(out), "raw": len(rows)}


def norm_address(a: str) -> str:
    a = re.sub(r"\s+", " ", (a or "").strip())
    a = re.sub(r"^서울(특별시)?\s*", "서울 ", a)
    a = re.sub(r"\s*\(.*?\)\s*$", "", a)              # '(역삼동)' 같은 참고항목
    a = re.sub(r"\s+(지하\s*)?(\d+(-\d+)?)\s*(번지)?$", r" \2", a)
    return a


@lru_cache(maxsize=1)
def _gfa_index(path: str = str(GFA_DATASET)) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    with open(p, encoding="utf-8") as fh:
        return {norm_address(r["address"]): r for r in csv.DictReader(fh)}


def gfa_for(*addresses: str) -> dict | None:
    """주소(도로명·지번 아무거나)로 임대안내문 연면적을 찾는다. 반환: {address, gfa_m2, sources}."""
    idx = _gfa_index()
    for a in addresses:
        if a:
            r = idx.get(norm_address(a))
            if r:
                return {"address": r["address"], "gfa_m2": float(r["gfa_m2"]), "sources": r["sources"]}
    return None
