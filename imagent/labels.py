"""장표에 보이는 내부 이름(출처 ID·값 경로)을 사람이 읽는 한국어로 바꾼다(개선 9).
숫자·출처는 그대로 두고 표시 문구만 바꾼다."""
from __future__ import annotations

import re

SOURCE_SHORT = {"USER_ASSUMPTION": "사용자 가정", "USER_INPUT": "사용자 입력", "MODEL": "모델 계산",
                "ANALYSIS_DEFAULT": "분석 기본값", "SEOUL_FAR_ORDINANCE": "서울시 조례(용적률)",
                "SEOUL_BCR_ORDINANCE": "서울시 조례(건폐율)", "LAW_FAR_LIMIT": "국토계획법 상한"}

AREA = {"assumptions": "가정", "model_inputs": "모델 입력", "planning": "도시계획·고시", "site": "대지·입지",
        "market": "시장", "building": "건축 규모", "revenue": "수입", "cost": "사업비", "returns": "수익률",
        "funding": "자금 조달", "finance": "자금 조달", "narrative": "서술 문장", "estimates": "추정값",
        "leasing": "임대 시장", "rates": "금리", "exit": "매각", "operating": "운영", "tenancy": "임차",
        "location": "입지", "images": "이미지", "parties": "참여사", "monthly": "월별 원장", "deal": "딜 정보"}

# 값 이름 조각 → 한국어(긴 조각부터 바꾼다)
WORDS = {"cbre": "CBRE", "jll": "JLL", "savills": "세빌스", "genstar": "젠스타메이트", "rent": "임대료",
         "effective": "실질", "nominal": "명목", "vacancy": "공실률", "cap": "Cap", "exit": "매각", "irr": "IRR",
         "noi": "NOI", "price": "가격", "ppy": "평당가", "area": "면적", "gfa": "연면적", "far": "용적률",
         "pct": "(%)", "m2": "(㎡)", "py": "(평)", "count": "건수", "median": "중앙값", "total": "합계",
         "zone": "구역", "net": "순", "site": "대지", "land": "토지", "cost": "비용", "sale": "매매", "comps": "사례",
         "deposit": "보증금", "mgmt": "관리비", "opex": "운영비", "occupancy": "임대율", "tenant": "임차인",
         "floors": "층수", "above": "지상", "below": "지하", "ratio": "비율", "fee": "보수", "loan": "대출",
         "equity": "자기자본", "rate": "금리", "levered": "자기자본", "unlevered": "무차입", "value": "가치",
         "purchase": "매입", "official": "공시", "notice": "고시", "max": "상한", "min": "하한", "units": "세대수",
         "height": "높이", "parcels": "필지", "parcel": "필지", "name": "이름", "date": "일자", "basis": "기준",
         "warning": "경고", "nla": "임대면적", "y1": "1년차", "stabilized": "안정화", "months": "개월",
         "construction": "공사", "design": "설계", "tdc": "총사업비", "resi": "주거", "comm": "근생",
         "share": "비중", "small": "소형", "large": "대형", "growth": "상승률", "income": "수입", "map": "지도",
         "lease": "임대", "dongs": "동 수", "photo": "사진", "station": "역", "nearest": "최근접", "m": "(m)"}


def source(deal, sid) -> str:
    """출처 ID → 짧은 이름(장표 표의 '출처' 칸)."""
    if not sid:
        return ""
    if sid in SOURCE_SHORT:
        return SOURCE_SHORT[sid]
    src = deal.ledger.get(sid) if deal is not None else None
    if not src:
        return sid
    t = re.sub(r"\s*[—(].*$", "", str(src.title or sid)).strip() or sid
    return t if len(t) <= 22 else t[:21] + "…"


def _words(leaf: str) -> str:
    parts = [WORDS.get(w, w) for w in leaf.split("_") if w]
    out = " ".join(parts)
    return re.sub(r"\s+\(", "(", out)


def path(deal, p: str) -> str:
    """값 경로 → 한국어 이름. tables.X[i].col 은 '표 제목 i+1행 칸 이름'."""
    p = str(p or "")
    m = re.match(r"tables\.(\w+)(?:\[(\d+)\])?(?:\.(\w+))?$", p)
    if m:
        t = (deal.table(m.group(1)) or {}) if deal is not None else {}
        title = t.get("title") or _words(m.group(1))
        s = title
        if m.group(2) is not None:
            s += f" {int(m.group(2)) + 1}행"
        if m.group(3):
            lab = next((c.get("label") for c in t.get("columns") or [] if c.get("key") == m.group(3)), None)
            s += " " + (lab or _words(m.group(3)))
        return s
    if "." not in p:
        return p
    area, leaf = p.split(".", 1)
    return f"{AREA.get(area, area)} · {_words(leaf.replace('.', '_'))}"
