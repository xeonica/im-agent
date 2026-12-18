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
DATASET = DATA_DIR / "office_leasing_2026-11.csv"
SOURCE = {"title": "리서치 회사 오피스 임대안내문 2026년 11월(교보리얼코·젠스타메이트·세빌스·JLL·알스퀘어·에스원 등) — 권역별 집계",
          "publisher": "각 리서치·자문사(사용자 제공 드라이브 폴더)", "as_of": "2026-11"}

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
        recs = parse_text(f.read_text(encoding="utf-8", errors="ignore"), base)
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


def all_zone_stats(path: str = str(DATASET)) -> list[dict]:
    zones = sorted({r["zone"] for r in load(path)})
    return [zone_stats(z, path) for z in zones]
