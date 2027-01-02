"""im-agent MCP 서버 — 주소 하나로 IM 초안(PPT·엑셀)을 만드는 도구를 MCP 로 내놓는다.

실행
  로컬(Claude Desktop·Claude Code, stdio):  python -m imagent serve --stdio
  로컬(HTTP):                               IMAGENT_TOKEN=... python -m imagent serve --port 8000
  Vercel:                                   저장소 맨 위 app.py 가 `app` 을 내놓는다(엔드포인트 /mcp)

보안
  - HTTP 로 열 때는 IMAGENT_TOKEN 이 반드시 있어야 한다(없으면 503). 요청 헤더 `Authorization: Bearer <토큰>`.
    헤더를 넣을 수 없는 클라이언트용으로 `/mcp?token=<토큰>` 도 받지만, 주소에 토큰이 남으니 헤더를 우선 쓴다.
  - 공공 API 키는 모두 환경변수(.env.example 참고). 도구 결과·오류에는 키 값이 나가지 않는다.
  - 만든 파일은 비공개 저장소에 두고, 서명·만료가 붙은 /files 링크로만 내려받는다(storage.py).
"""
from __future__ import annotations

import datetime as dt
import hmac
import io
import math
import os
import re
import tempfile
from pathlib import Path

import yaml
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from . import guard, massing_js, project as project_mod, sectors, storage
from .collect import apis_ext, leasing, region_rules
from .collect.http import KEYS, NOT_SECRET, Client, CollectError, load_dotenv
from .deal import Deal
from .facts import Fact
from .estimate import estimator, scale_review as scale_mod
from .estimate.estimator import bench
from .render.themes import get_theme, list_themes as _list_themes

load_dotenv()

server = MCPServer(
    "im-agent",
    instructions=(
        "부동산 IM(투자설명서) 초안 생성기. 공개자료만 쓴다. 숫자를 지어내지 않으며, 출처가 없는 값은 빈칸, "
        "추정값은 '추정 — 확인 필요'로 표시된다. make_im 결과의 review(검토 메모)를 사용자에게 꼭 같이 보여 줄 것."),
    subscriptions=False,          # 알림 연결(subscriptions/listen)은 쓰지 않는데, 열리면 Vercel 제한 시간(300초)까지 서버를 붙잡는다
)

WORK = Path(os.environ.get("IMAGENT_WORK_DIR") or Path(tempfile.gettempdir()) / "imagent")


def _slug(s: str) -> str:
    s = re.sub(r"[^0-9A-Za-z가-힣_-]+", "_", s or "deal").strip("_")
    return s[:40] or "deal"


def _fact_list(deal: Deal, prefix: str) -> dict:
    out = {}
    for path, f in deal.iter_facts():
        if path.startswith(prefix) and not f.is_blank:
            out[path] = {"value": f.value, "unit": f.unit, "source": f.source_id, "as_of": f.as_of,
                         **({"note": f.note} if f.note else {})}
    return out


# ------------------------------------------------------------------ 도구
@server.tool()
def list_themes() -> list[dict]:
    """IM 디자인 테마 목록. make_im 의 theme 값으로 id 를 쓴다(기본 velora)."""
    return _list_themes()


@server.tool()
def list_colors() -> list[dict]:
    """색 지정 조합 목록(주 색상·강조 색상). make_im 의 color 에 id 또는 '#RRGGBB' 를 넣는다."""
    from .render import palette as palette_mod
    return palette_mod.list_presets()


@server.tool()
def list_sectors() -> list[dict]:
    """IM 을 만들 수 있는 섹터 프로필 목록(개발·실물). make_im 의 sector 값으로 id 를 쓴다."""
    return [{"id": p.id, "track": sectors.TRACKS[p.track], "sector": p.sector, "status": p.status,
             "ready": p.status != "planned" and bool(p.outline), "note": p.note}
            for p in sectors.PROFILES.values()]


@server.tool()
def assumption_fields(sector: str) -> dict:
    """섹터별 가정값 입력 항목(이름·단위·설명). make_im 의 assumptions 에 이 이름으로 넣는다. 비워 두면 추정 또는 빈칸."""
    from .model import MODELS
    prof = sectors.get(sector)
    spec = MODELS[prof.model].SPEC
    return {"sector": prof.id, "model": prof.model,
            "assumptions": {n: {"unit": u, "desc": d} for n, (_p, u, d) in spec.items()}
            | ({n: {"unit": u, "desc": d} for n, (u, d) in scale_mod.NUMERIC_OPTIONS.items()} if "far_pct" in spec else {}),
            "narrative": list(prof.narrative),
            "parties": ["contractor(시공사)", "developer(시행사)", "sponsor(스폰서)", "tenant(주요 임차인)"]}


def _data_filters(deal) -> dict:
    """수집 단계에서 걸러 낸 자료(기존 건물 허가·층호 거래·건물 사진이 아닌 검색 결과) 건수와 예."""
    m = deal.meta
    out = {}
    if m.get("pipeline_dropped"):
        out["pipeline_existing_dropped"] = {"count": len(m["pipeline_dropped"]), "examples": m["pipeline_dropped"][:5]}
    if m.get("comps_dropped_units"):
        out["comps_unit_trades_dropped"] = m["comps_dropped_units"]
    if m.get("photo_docs_dropped"):
        out["photo_results_dropped"] = m["photo_docs_dropped"]
    if m.get("geocode_check"):
        out["geocode_check"] = m["geocode_check"]
    if m.get("news_dropped"):
        out["news_other_buildings_dropped"] = m["news_dropped"]
    return out


NO_UPLOAD_NOTE = "업로드 안 함(upload=False) — 점검·시험 실행이라 파일을 저장소에 올리지 않음"
MEMO_MAX = 30000


@server.tool()
def make_im(address: str, sector: str, name: str | None = None, assumptions: dict | None = None,
            parties: dict | None = None, narrative: dict | None = None, collect: bool = True,
            estimate: bool = True, theme: str | None = None, audience: str | None = None,
            summary: bool = False, lang: str | None = None, assumptions_xlsx_b64: str | None = None,
            extra_addresses: list[str] | None = None, company: str | None = None,
            company_en: str | None = None, design: str | None = None, color: str | None = None,
            accent_color: str | None = None, upload: bool = True) -> dict:
    """주소 → 공개자료 수집 → 빈칸 추정 → 사업수지 모델 → IM PPT·엑셀·검토 메모.

    upload: False 면 파일을 저장소에 올리지 않는다(매일 점검·시험 실행용 — 저장소 무료 한도 절약).
        계산·대조·검토 메모는 그대로 돌려준다.

    color: 주 색상(선택). '#1F3A5F' 같은 색 코드 또는 list_colors 의 조합 id(navy·green 등).
        탭·표 머리·차트·표지 배경 등 기준 레이아웃 전체 색이 따라 바뀐다. 비우면 기본(차콜·옐로).
    accent_color: 강조 색상(선택, '#RRGGBB'). 비우면 조합의 강조 색(색 코드만 넣었으면 기본 옐로).

    design: 비우면 기준 레이아웃(19종) 디자인(기본). 'classic' 이면 예전 디자인(theme 적용).
        레이아웃 파일을 못 읽으면 자동으로 예전 디자인으로 만들고 검토 메모에 이유를 적는다.
    address: 지번 주소 권장(예: 서울특별시 중구 인현동2가 181-22)
    extra_addresses: 함께 개발하는 다른 필지의 지번 주소 목록(통합 개발). 대지면적·공시지가·용도지역을 필지 합으로 계산.
    company: 작성 회사명(선택). 비우면 표지·바닥글·면책·연락처에 회사명을 넣지 않는다. company_en: 영문 회사명(선택).
    sector: list_sectors 의 id(예: dev_office, op_office, dev_residential)
    assumptions: {가정 이름: 값 또는 {value, note}} — assumption_fields 참고. 넣은 값이 추정보다 우선.
        숫자가 아닌 선택 항목: vehicle = 리츠 | 펀드 | PFV (투자 구조도의 투자기구, 없으면 개발 PFV·실물 펀드).
    parties: {contractor: '회사명', ...} — 넣으면 DART 재무를 붙임
    narrative: 검토자 문장(입력하면 자동 문장보다 우선). 비우면 수집·모델 값으로만 자동 작성.
    collect: False 면 공공 API 를 부르지 않고 넣은 값만으로 만든다.
    theme: 디자인 테마 id(list_themes). 비우면 velora(기본 IM 템플릿 모양).
    audience: 딜 목적별 구성 — full(기본, 모든 장) · equity(출자자 투자제안서) · lender(대주용 대출 IM, 약 25장) ·
        forward(선매입 IM) · ic(투자심의 요약, 핵심 10장 안팎). 목적에 맞지 않는 장은 빼고 순서·개요 숫자를 바꾼다. 숫자는 같다.
    summary: True 면 IC 보고용 5~6장 요약본(IM_IC요약.pptx)도 만든다(audience=ic 면 자동).
    lang: 'en' 이면 같은 숫자로 영문판(IM_EN.pptx)도 만든다. 용어집에 없는 문구는 한국어로 남는다.
    assumptions_xlsx_b64: 이 프로그램이 만든 model.xlsx 에서 가정(Inputs/Assumptions 시트)을 고친 파일의 base64.
        그 값이 가정으로 들어간다(assumptions 에 같은 이름이 있으면 assumptions 가 우선).
    """
    prof = sectors.get(sector)
    get_theme(theme)
    from .render import palette as palette_mod
    palette_mod.resolve(color, accent_color)          # 잘못된 색이면 바로 알림
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = WORK / f"{_slug(name or address)}-{stamp}"
    folder.mkdir(parents=True, exist_ok=True)
    xlsx_changes = None
    if assumptions_xlsx_b64:
        import base64
        from .model import MODELS
        from .render import xlsx_inputs
        raw = base64.b64decode(assumptions_xlsx_b64, validate=False)
        if len(raw) > xlsx_inputs.MAX_BYTES:
            raise ValueError("엑셀 파일이 너무 큼(5MB 초과)")
        xp = folder / "assumptions_input.xlsx"
        xp.write_bytes(raw)
        xa = xlsx_inputs.read_inputs(xp, list(MODELS[prof.model].SPEC))
        xlsx_changes = len(xa)
        assumptions = {**{k: {"value": v, "note": "엑셀 입력"} for k, v in xa.items()}, **(assumptions or {})}
    body = {"assumptions": assumptions or {}, "parties": parties or {}, "narrative": narrative or {}}
    (folder / "assumptions.yaml").write_text(yaml.safe_dump(body, allow_unicode=True, sort_keys=False),
                                             encoding="utf-8")
    log = io.StringIO()
    from .cli import run
    res = run(folder, address, name, prof.id, collect_data=collect, estimate=estimate,
              log=lambda m: print(m, file=log), theme=theme, audience=audience, summary=summary,
              lang=lang, extra_addresses=extra_addresses, company=company, company_en=company_en,
              design=design, color=color, accent_color=accent_color)
    deal = Deal.load(folder / "deal.json")
    memo_path = folder / "out" / "review.md"
    # Blob 무료 한도는 업로드 횟수가 가장 빠듯하다 — 검토 메모는 응답(review_memo)에 싣고 올리지 않는다.
    memo_inline = storage.backend() == "blob"
    to_upload = ([res["pptx"], res["xlsx"]] + ([] if memo_inline else [memo_path])
                 + ([res["summary_pptx"]] if res.get("summary_pptx") else [])
                 + ([res["english_pptx"]] if res.get("english_pptx") else []))
    if upload:
        links, pub_err = storage.publish_safe(to_upload, prefix=f"{_slug(name or 'deal')}-")
    else:
        links, pub_err = {}, NO_UPLOAD_NOTE
        memo_inline = True
    rep = res["check"]
    nfc = (deal.meta.get("notice_kpi") or {}).get("fit_check")   # 고시 있는 딜: IM 결과가 고시와 같은지(배포 전 서버 검사)
    est = deal.meta.get("estimates") or {}
    blanks = [p for p, _ in deal.blanks() if not p.startswith("tables.")]
    return {
        "deal": deal.meta.get("name") or address,
        "files": links,
        **({"assumptions_from_xlsx": xlsx_changes} if xlsx_changes is not None else {}),
        "files_note": pub_err or storage.success_note(),
        "check": {"pass": rep["pass"] and (nfc or {}).get("pass", True), "values_checked": rep["values_checked"],
                  "lost": len(rep["lost"]), "mismatch": len(rep["mismatch"]), "unexplained": len(rep["unexplained"]),
                  **({"notice_fit": nfc["pass"], "notice_fit_err": nfc["items"]} if nfc else {})},
        "design": _design_summary(res, folder),
        "summary_check": ({k: (len(v) if isinstance(v, list) else v) for k, v in rep["summary"].items()
                           if k in ("pass", "values_checked", "lost", "mismatch", "unexplained")}
                          if rep.get("summary") else None),
        "english_check": ({**{k: (len(v) if isinstance(v, list) else v) for k, v in rep["english"].items()
                              if k in ("pass", "values_checked", "lost", "mismatch", "unexplained")},
                           "untranslated": rep.get("english_untranslated")} if rep.get("english") else None),
        # 대조 실패 시 무엇이 틀렸는지(앞 10개씩)
        "check_detail": {k: rep[k][:10] for k in ("lost", "mismatch", "unexplained") if rep[k]},
        "collect_status": {k: ("ok" if str(v).startswith("ok") and not str(v).startswith("ok(일부)") else str(v))
                           for k, v in (res["status"] or {}).items()},     # 'ok(일부): …' 는 빠진 부분을 보여 줌
        "data_filters": _data_filters(deal),
        # est["filled"] 는 가정 이름(acq_tax_pct 등) — 값은 estimates.<이름> 에 있다
        "estimated": {p: {"value": deal.val(f"estimates.{p}"), "unit": deal.get(f"estimates.{p}").unit,
                          "note": deal.get(f"estimates.{p}").note} for p in est.get("filled", [])},
        "blanks": blanks[:40], "blank_count": len(blanks),
        "review": [f"{r.get('path', '')}: {r.get('reason', '')}" for r in deal.review][:30],
        "review_count": len(deal.review),
        **({"review_memo": memo_path.read_text(encoding="utf-8")[:MEMO_MAX]}
           if memo_inline and memo_path.exists() else {}),
        "log": log.getvalue()[-3000:],
    }


def _design_summary(res, folder) -> dict:
    """새 디자인 결과 요약: 레이아웃 적용 여부, 글자 넘침·도형 겹침, 회사명·원본 정보 남음."""
    lr = res.get("layout_check")
    memo = (folder / "out" / "review.md").read_text(encoding="utf-8") if (folder / "out" / "review.md").exists() else ""
    sec = memo.split("## 디자인", 1)[1].split("\n## ", 1)[0].strip() if "## 디자인" in memo else ""
    if not lr:
        return {"layout": False, "note": sec[:1500] or "예전 디자인(classic)"}
    return {"layout": True, "problems": len(lr["problems"]),
            "problem_list": [f"{x['slide']}쪽 {x['kind']}: {x.get('shape', '')}" for x in lr["problems"][:20]],
            "company_hits": len(lr["brand_hits"]), "meta_hits": len(lr["meta_hits"]),
            **({"colors": {k: pr[k] for k in ("primary", "accent", "notes")}} if (pr := _palette_result(folder)) else {})}


def _palette_result(folder):
    try:
        return Deal.load(folder / "deal.json").meta.get("palette_result")
    except Exception:
        return None


@server.tool()
def region_rules_lookup(address: str, zones: list[str] | None = None, research: bool = False) -> dict:
    """서울 밖 주소의 지역 기준(시·군 도시계획 조례의 건폐율·용적률, 건축·주차 조례 링크).

    zones: 용도지역 이름(예: ["준주거지역"]). research=False 면 저장된 값과 빠진 것만 돌려준다.
    research=True 는 국가법령정보센터에서 조례를 찾아 읽고 저장한다. 사용자가 진행하겠다고 한 뒤에만 쓸 것.
    confirmed 가 비어 있으면 사람이 원문과 대조하지 않은 값이므로 그렇게 알려 줄 것.
    """
    return massing_region(address, zones or list(region_rules.NATIONAL), "research" if research else "status")


@server.tool()
def compare_deals(deals: list[dict], name: str | None = None, collect: bool = True,
                  theme: str | None = None, upload: bool = True) -> dict:
    """여러 주소를 각각 IM 모델로 돌려 한 장에 비교(투자 규모·평당가·매입/매각 Cap·IRR·배수·이익률).

    upload: False 면 비교 PPT 를 저장소에 올리지 않는다(점검·시험 실행용).

    deals: [{address, sector, name?, assumptions?}] 2~3개. 각 딜은 make_im 과 같은 방식으로 계산한다.
    결과: 비교 PPT(딜비교.pptx) 링크와 숫자 대조, 딜별 핵심 값.
    """
    from .cli import run
    from .render import compare as compare_mod
    if not 2 <= len(deals or []) <= 3:
        raise ValueError("비교할 딜은 2~3개입니다(서버 실행 시간 한도)")
    get_theme(theme)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    root = WORK / f"compare-{stamp}"
    folders = []
    for i, d in enumerate(deals):
        prof = sectors.get(d.get("sector"))
        f = root / f"{i + 1}-{_slug(d.get('name') or d.get('address', ''))}"
        f.mkdir(parents=True, exist_ok=True)
        body = {"assumptions": d.get("assumptions") or {}, "parties": {}, "narrative": {}}
        (f / "assumptions.yaml").write_text(yaml.safe_dump(body, allow_unicode=True, sort_keys=False), encoding="utf-8")
        run(f, d["address"], d.get("name"), prof.id, collect_data=collect, log=lambda m: None, theme=theme)
        folders.append(f)
    r = compare_mod.build(folders, root / "딜비교.pptx", theme=theme, name=name)
    rep = r["check"]
    tb = r["deal"].table("deal_compare")
    rows = [{c["key"]: (v.value if isinstance(v, Fact) else v) for c in tb["columns"] for v in [row.get(c["key"])]}
            for row in tb["rows"]]
    files, pub_err = (storage.publish_safe([r["pptx"]], prefix="compare-") if upload
                      else ({}, NO_UPLOAD_NOTE))
    return {"files": files, "files_note": pub_err or storage.success_note(),
            "check": {"pass": rep["pass"], "values_checked": rep["values_checked"], "lost": len(rep["lost"]),
                      "mismatch": len(rep["mismatch"]), "unexplained": len(rep["unexplained"])},
            "columns": [c["label"] for c in tb["columns"]], "rows": rows}


@server.tool()
def lookup_site(address: str) -> dict:
    """주소 하나로 대상지 공개자료만 모은다(PPT 없음): 지번·PNU·좌표, 토지특성·이용계획, 기존 건물,
    필지 윤곽과 접한 도로 폭(shape, 단위 m. 못 받으면 null 과 shape_note), 주변 지하철역, 행정동 인구·가구·사업체, 금리. 키가 없는 항목은 빈칸과 이유로 돌려준다."""
    from .collect.orchestrator import collect
    folder = WORK / f"site-{_slug(address)}-{dt.datetime.now():%Y%m%d%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)
    d = Deal({"meta": {"deal_id": "lookup"}}, path=folder / "deal.json")
    st = collect(d, address, client=Client(cache_dir=WORK / "cache"), rtms_kinds=(), log=None, shape=True)
    shape, why = None, str(st.get("site_shape") or "지적도 조회 안 됨")
    if d.meta.get("site_shape"):
        from .collect.site_shape import local_outline
        try:
            shape = local_outline(d.meta["site_shape"])
        except Exception as e:  # noqa: BLE001 — 부가 자료라 윤곽을 못 만들어도 조회 결과는 돌려준다
            why = str(e) or "필지 윤곽을 만들지 못함"
    tables = {n: {"title": t["title"], "rows": [{k: (v.value if hasattr(v, "value") else v) for k, v in r.items()}
                                               for r in t["rows"]][:20]}
              for n, t in d.tables.items() if t.get("rows")}
    return {"status": {k: ("ok" if str(v).startswith("ok") else str(v)) for k, v in st.items()},
            "site": _fact_list(d, "site."), "location": _fact_list(d, "location."),
            "shape": shape, **({} if shape else {"shape_note": why}), "market": _fact_list(d, "market."), "tables": tables, "data_filters": _data_filters(d),
            "review": [f"{r.get('path', '')}: {r.get('reason', '')}" for r in d.review]}


@server.tool()
def scale_review(address: str, sector: str, assumptions: dict | None = None, extra_addresses: list[str] | None = None,
                 collect: bool = True) -> dict:
    """개략 규모검토만 빠르게(PPT·엑셀 없음): 건폐율·용적률·높이·일조 사선으로 지을 수 있는 지상 연면적·층수,
    배치 대안 3개, 법정 주차 대수, 조경·공개공지 면적. 개발 섹터(dev_*)만. make_im 에도 같은 계산이 들어간다.

    assumptions: 알고 있는 값만. 예 {"far_pct": 400, "bcr_pct": 60, "height_limit_m": 50, "floor_height_m": 4.0, "site_area_m2": 2335}
    결과의 basis 가 '정사각형 대지로 가정한 참고 계산'이면 필지 윤곽을 못 받은 것이라 일조 결과가 실제와 다를 수 있다.
    limits_note 와 review 를 사용자에게 꼭 같이 보여 줄 것."""
    from .cli import apply_inputs
    from .collect import notice_registry
    from .collect.orchestrator import collect as collect_site
    from .model import MODELS
    prof = sectors.get(sector)
    if prof.track != "development" or "far_pct" not in MODELS[prof.model].SPEC:
        raise ValueError(f"규모검토는 용적률로 규모를 정하는 개발 섹터만 됩니다: {prof.id}")
    folder = WORK / f"scale-{_slug(address)}-{dt.datetime.now():%Y%m%d%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "assumptions.yaml").write_text(yaml.safe_dump({"assumptions": assumptions or {}}, allow_unicode=True),
                                             encoding="utf-8")
    d = Deal({"meta": {"deal_id": "scale", "sector": prof.id, "address": address}}, path=folder / "deal.json")
    apply_inputs(d, folder, log=lambda m: None)
    st = {}
    if collect:
        st = collect_site(d, address, client=Client(cache_dir=WORK / "cache"), rtms_kinds=(), log=None,
                          extra_addresses=extra_addresses, shape=True)
    if not notice_registry.apply(d, address) and d.val("site.jibun_address"):
        notice_registry.apply(d, str(d.val("site.jibun_address")))
    estimator.run(d)
    if not d.table("scale_limits"):
        return {"error": "대지면적·용적률·건폐율(용도지역) 중 모르는 값이 있어 계산하지 못함 — assumptions 에 "
                         "site_area_m2, far_pct, bcr_pct 를 넣으면 계산됩니다",
                "status": {k: ("ok" if str(v).startswith("ok") else str(v)) for k, v in st.items()}}
    tb = {n: [{k: (v.value if isinstance(v, Fact) else v) for k, v in r.items()} for r in d.table(n)["rows"]]
          for n in ("scale_limits", "scale_options", "scale_floors")}
    return {"address": address, "sector": prof.id, "basis": d.val("scale.basis"),
            "summary": _fact_list(d, "scale."), **tb, "limits_note": scale_mod.LIMITS_NOTE,
            "review": [f"{r.get('path', '')}: {r.get('reason', '')}" for r in d.review
                       if r.get("kind") == "규모검토" or "far_pct" in str(r.get("path"))]}


@server.tool()
def land_value(address: str, asset: str = "datacenter", gfa_m2: float | None = None, grid_mw: float | None = None,
               revenue_100m: float | None = None, cost_ex_land_100m: float | None = None, months: float = 36,
               target_margin_pct: float = 10.0, extra_addresses: list[str] | None = None) -> dict:
    """토지 매입가를 매매사례·공시지가기준·개발법으로 나란히 추정하고, 자산에 필요한 가정(목표 MW, MW당 매각가, 분양 단가 등)도 함께 낸다.
    정식 감정평가가 아니다. 근거가 모자라면 값을 비우고 missing 에 필요한 자료를 적으니 사용자에게 그대로 보여 줄 것.

    asset: datacenter·office·housing·officetel·logistics·hotel·senior·retail
    gfa_m2: 지하를 포함한 연면적(규모검토 결과). 데이터센터 목표 MW 에 필요
    grid_mw: 한전에서 회신받은 공급 가능 용량(있으면 목표 MW 의 상한)
    extra_addresses: 함께 사는 다른 필지의 지번 주소. 용도지역이 다르면 용도지역별로 추정해 더한다
    revenue_100m·cost_ex_land_100m: 개발법용 매출과 토지비를 뺀 사업비(억원, 금융비 제외). 비우면 데이터센터만 공개 사례로 가늠
    """
    from .collect import apis, land_appraisal, land_trades
    from .collect.orchestrator import collect, months_back, site_zoning
    from .estimate import asset_inputs, land_value as lv
    from .estimate.land_value import evidence
    if asset not in evidence()["needs"]:
        raise ValueError(f"asset 은 {', '.join(evidence()['needs'])} 중 하나")
    folder = WORK / f"land-{_slug(address)}-{dt.datetime.now():%Y%m%d%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)
    d, c, today = Deal({"meta": {"deal_id": "land"}}, path=folder / "deal.json"), Client(cache_dir=WORK / "cache"), dt.date.today()
    st = collect(d, address, client=c, rtms_kinds=(), log=None, extra_addresses=extra_addresses)
    if extra_addresses and not str((st or {}).get("extra_parcels") or "ok").startswith("ok"):
        raise ValueError(f"함께 넣은 필지를 모두 찾지 못해 땅값을 내지 않습니다: {st['extra_parcels']}")
    parcels = [{k: getattr(x, "value", x) for k, x in r.items()} for r in (d.table("parcels") or {}).get("rows") or []] or [{}]
    parcel = max(parcels, key=lambda r: r.get("area") or 0)
    val = parcel.get
    code, where = str(d.val("site.legal_dong_code") or ""), str(d.val("site.jibun_address") or address).split()
    sido, sigungu = (where or [""])[0], " ".join(w for w in where[1:3] if w.endswith(("시", "군", "구")))
    # 실거래의 법정동은 '동면 장학리'처럼 읍·면까지 적힌다
    dong = " ".join(w for w in where[2:] if w.endswith(("동", "가", "읍", "면", "리"))) or str(d.val("site.dong") or "")
    site = {"lawd": code[:5], "dong": dong, "sigungu": sigungu, "zone": site_zoning(d)[0], "jimok": val("category"),
            "area_m2": d.val("site.parcels_area_m2"), "official_won_m2": val("price")}
    notes = [] if site["zone"] and site["lawd"] else ["대상지 용도지역 또는 지역 코드를 읽지 못함"]
    zones = list(dict.fromkeys(r.get("zoning") for r in parcels)) if len(parcels) > 1 else []
    sites = [site]
    if len(parcels) > 1:
        sites = []
        for z in zones:
            rs = [r for r in parcels if r.get("zoning") == z]
            area = sum(r["area"] for r in rs) if all(r.get("area") for r in rs) else None
            big = max(rs, key=lambda r: r.get("area") or 0)
            sites.append({**site, "zone": z or "", "jimok": big.get("category"), "use": big.get("land_use") or "", "area_m2": area,
                          "official_won_m2": sum(r["price"] * r["area"] for r in rs) / area if area and all(r.get("price") for r in rs) else None})
    index, tf, ok = None, None, not notes
    if ok:
        try:
            index = land_trades.change_index(c, sido, sigungu, f"{today.year - 5}01", f"{today.year}12") or None
        except CollectError as e:
            notes.append(f"지가변동률을 받지 못함: {str(e)[:100]}")
    if index and any(k >= f"{today.year}01" for k in index):
        tf = lv._factor(index, f"{today.year - 1}-12")
    parts = []
    for one in sites:
        trades, std = [], None
        if ok and one["zone"]:
            trades, more = land_trades.gather(c, one)
            notes += [n for n in more if n not in notes]
            try:
                stds, _ = land_appraisal.standard_lands(c, str(d.val("site.pnu") or code)[:10], today.year)
                s, _, _ = land_appraisal.pick_standard(stds, one["zone"], one.get("use", val("land_use")) or "", one["official_won_m2"])
                same = sorted(x["price"] for x in stds if s and x["zone"] == s["zone"])
                std = {"price": s["price"], "median": same[len(same) // 2]} if s else None
            except CollectError as e:
                notes.append(f"표준지공시지가를 받지 못함: {str(e)[:100]}")
        parts.append((one, lv.land_estimate(one, trades, index, std, tf)))
    comps = []
    kind = {"housing": "apt_trade", "officetel": "offi_trade", "office": "nrg_trade", "retail": "nrg_trade", "logistics": "indu_trade"}.get(asset)
    if kind and site["lawd"]:
        words = {"office": ("업무",), "retail": ("판매", "근린"), "logistics": ("창고", "물류")}.get(asset, ("",))
        for ymd in months_back(12):
            try:
                comps += [i for i in apis.rtms(c, kind, site["lawd"], ymd)[0] if any(w in i["use"] for w in words)]
            except CollectError as e:
                notes.append(f"{apis.RTMS[kind][1]} 실거래를 받지 못함: {str(e)[:100]}")
                break
    inputs = asset_inputs.inputs_for(asset, address, gfa_m2, grid_mw, comps, site["dong"], today.isoformat())
    ceiling, area = None, site["area_m2"]
    if area and revenue_100m and cost_ex_land_100m:
        ceiling = lv.by_residual(area, {"base": {"revenue": revenue_100m, "cost": cost_ex_land_100m, "months": months}}, target_pct=target_margin_pct)
    elif area and asset == "datacenter" and inputs[0]["base"]:
        ceiling = asset_inputs.dc_ceiling(area, inputs[0]["base"], address, months, target_margin_pct)
    return {"site": site, "parcels": len(parcels), "land": lv.combine(parts, ceiling), "inputs": inputs, "notes": notes}


@server.tool()
def office_rents() -> dict:
    """리서치사 임대 안내문에서 모은 권역별 오피스 임대료 중위값(만원/평/월). 사용자 규칙상 시장조사 1순위 자료."""
    return {"source": f"리서치사·중개법인 임대 안내문({leasing.SOURCE['as_of']} 수집, 중개인 연락처 제거)",
            "zones": leasing.all_zone_stats()}


@server.tool()
def exit_cap_benchmarks() -> dict:
    """섹터·권역별 매각 Cap rate 기준값(리서치사 리포트)과 출처."""
    b = bench()
    caps = b["values"]["exit_cap_pct"]["by_sector"]
    return {sec: {"by_region": v["by_region"], "note": v.get("note"),
                  "source": {k: b["sources"][v["source"]].get(k) for k in ("title", "publisher", "as_of", "url")}}
            for sec, v in caps.items()}


@server.tool()
def market_rates() -> dict:
    """한국은행 ECOS 최근 월평균 금리(기준금리·국고채 3/10년·회사채 AA- 3년·CD 91일). BOK_ECOS_KEY 필요."""
    res = apis_ext.rates(Client(cache_dir=WORK / "cache"))
    out = {}
    for k, v in res.items():
        label = apis_ext.RATE_SERIES[k][3]
        if isinstance(v, Exception):
            out[label] = {"error": str(v)}
        else:
            rows, src = v
            last = [r for r in rows if r["value"] is not None][-1:]
            out[label] = {"value": last[0]["value"] if last else None, "month": apis_ext._ym(last[0]["time"]) if last else None,
                          "unit": "%", "source": src.title}
    return out


@server.tool()
def cost_index(months: int = 24) -> dict:
    """건설공사비지수(한국건설기술연구원, KOSIS) 최근 달과 공사 중 물가상승률(최근 3년 연평균, 비주거·주거).
    KOSIS 에서 템플릿 이후 달을 받아 붙인다(KOSIS_KEY 필요, 실패하면 템플릿 지수만)."""
    from .cost import costcalc
    try:
        new = costcalc.refresh_index(Client(cache_dir=WORK / "cache"), months=max(1, min(int(months), 60)))
        err = None
    except Exception as e:  # noqa: BLE001
        new, err = [], str(e)[:200]
    s = costcalc.index_series()
    return {"latest": [{"ym": r["ym"], "nonres": r["nonres"], "res": r["res"], "from": r.get("src")} for r in s[-6:]],
            "new_months": new, "error": err,
            "escalation": {k: costcalc.index_escalation(k) for k in ("nonres", "res")},
            "source": "KOSIS 건설공사비지수(DT_39701_A003)·사용자 공사비 템플릿"}


@server.tool()
def company_financials(name: str) -> dict:
    """회사 이름 → DART 사업보고서 주요계정(억원)과 부채비율. 같은 이름 후보도 함께 돌려준다. DART_KEY 필요."""
    c = Client(cache_dir=WORK / "cache")
    try:
        cands = apis_ext.dart_find(c, name)
        if not cands:
            return {"error": f"DART 에 '{name}' 회사가 없음"}
        fin, src, corp = apis_ext.dart_financials_by_name(c, name)
    except CollectError as e:
        return {"error": str(e), "candidates": [f"{c_['name']}({c_['code']})" for c_ in (locals().get("cands") or [])]}
    eok = {k: (round(fin[k] / 1e8, 1) if fin.get(k) is not None else None)
           for k in ("revenue", "op_income", "net_income", "assets", "liabilities", "equity")}
    ratio = (round(fin["liabilities"] / fin["equity"] * 100, 1)
             if fin.get("liabilities") is not None and fin.get("equity") else None)
    return {"company": fin.get("corp_name") or corp["name"], "corp_code": corp["code"],
            "year": fin["year"], "basis": fin["basis"], "unit": "억원", **eok, "debt_ratio_pct": ratio,
            "source": src.title, "candidates": [c_["name"] for c_ in cands]}


@server.tool()
def api_keys_status(check_kosis: bool = True) -> dict:
    """어떤 공공 API 키가 서버에 설정돼 있는지(값은 보여 주지 않음).
    check_kosis(기본 켜짐): KOSIS 키 모양(길이·글자 종류)과 서버에서 실제 호출한 결과 코드도 돌려준다."""
    out = {k: {"set": bool(os.environ.get(k)), "desc": d,
               **({"value": os.environ.get(k)} if k in NOT_SECRET and os.environ.get(k) else {})}
           for k, d in KEYS.items()} | {"BLOB 저장소": {"set": storage.blob_enabled()},
                              "R2 임시 저장소": {"set": storage.r2_enabled(), "backend": storage.backend()},
                              "Google Drive 직접 다운로드": {"set": storage.drive_enabled(), "backend": storage.backend()}}
    if check_kosis:
        from .collect import apis_ext
        from .collect.http import Client
        out["KOSIS 점검"] = apis_ext.kosis_diag(Client())
    return out


# ------------------------------------------------------------------ HTTP 앱
# ------------------------------------------------------------------ 사업 파일(부지마다 하나)
@server.tool()
def project_open(address: str, uses: str | list, name: str | None = None, extra_addresses: list[str] | None = None) -> dict:
    """사업 파일을 만들거나 연다. 규모검토·사업수지·IM 이 이 파일 하나를 함께 쓴다. 새 부지는 늘 여기서 시작한다.

    uses: 자산유형. '데이터센터', '오피스텔+상업시설', 또는 [{asset, main, share_pct, floors}]. main 은 주자산(하나), 나머지는 복합자산.
        share_pct 는 탑을 나눠 쓰는 비율, floors 는 저층부 층수. 쓸 수 있는 자산은 project_assets 참고
    돌려준 needs(없는 값·확인 필요)를 사용자에게 보여 주고, 사용자가 '진행'이라고 하면 project_research 를 부른다.
    그다음 순서: project_scale(배치안) → project_choose(안 고르기) → project_make_im(IM).
    """
    rec, new = project_mod.open_project(address, uses, name, extra_addresses)
    return {"new": new, **project_mod.summary(rec)}


@server.tool()
def project_assets() -> list[dict]:
    """고를 수 있는 자산유형과 조합 규칙(탑·저층부, 주자산으로만 쓸 수 있는지)."""
    return project_mod.assets()


@server.tool()
def project_list() -> list[dict]:
    """저장된 사업 파일 목록(최근에 고친 순)."""
    return project_mod.listing()


@server.tool()
def project_get(project_id: str) -> dict:
    """사업 파일 하나의 지금 상태: 부지 값과 출처, 빠진 것, 배치안과 사업수지, 사업수지 엑셀과의 차이, IM 이 최신인지."""
    return project_mod.summary(project_mod.load(project_id))


@server.tool()
def project_research(project_id: str) -> dict:
    """공개자료로 부지·조례·토지 시세를 조사해 출처와 함께 파일에 채운다. 사용자가 진행하자고 한 뒤에만 부른다.
    사람이 준 값은 덮어쓰지 않는다. 지구단위계획 값은 자동으로 찾지 못하므로 고시문에서 찾아 project_update 로 넣는다."""
    return project_mod.summary(project_mod.research(project_id))


@server.tool()
def project_update(project_id: str, site: dict | None = None, limits: dict | None = None, inputs: dict | None = None, answers: dict | None = None,
                   note: str | None = None, source: str | None = None) -> dict:
    """사람이 확인한 값을 넣는다. 조사값·추정값보다 우선한다.

    site: area_m2, poly, edges, zones, plans, lat, official_won_m2, station_name, station_dist_m, existing_*
    limits: far(%), bcr(%), height(m, 0=제한 없음 확인), floors(층), grid_mw(한전 회신), parking_m2_per_car
    inputs: 사업수지 가정(assumption_fields 의 이름). null 이면 넣었던 값을 지우고 추정으로 돌아간다
    answers: 검토 항목에 대한 답. source: 고시 번호처럼 값이 나온 곳. note: 조건이나 단서
    """
    return project_mod.summary(project_mod.update(project_id, site, limits, inputs, answers, note, source))


@server.tool()
def project_scale(project_id: str, fit_business: bool = False, far_steps: list[float] | None = None) -> dict:
    """법규 한도 안에서 배치안을 여러 개 만들고 안마다 사업수지를 돌려 견준다(부지에 따라 수십 초).
    배포한 서버에서는 돌지 않는다. 규모검토 화면(/massing)에서 배치를 고르고 저장하도록 안내할 것.
    fit_business=True 면 project_business 로 넣은 사업수지의 면적·층수에 맞춘 2차안을 찾는다(한도는 넘지 않음).
    chosen.by 가 auto 면 프로그램이 임시로 고른 것이니 사용자에게 고르게 할 것."""
    return project_mod.summary(project_mod.scale(project_id, fit_business, far_steps))


@server.tool()
def project_choose(project_id: str, scheme_id: str) -> dict:
    """배치안을 고른다(예: '1-3'). 면적·층수·주차·용도별 면적이 사업수지로 넘어가 다시 계산된다."""
    return project_mod.summary(project_mod.choose(project_id, scheme_id))


@server.tool()
def project_save_screen(address: str, uses: str | list, scheme: dict, site: dict | None = None, limits: dict | None = None, others: list[dict] | None = None, name: str | None = None,
                        extra_addresses: list[str] | None = None, prices: dict | None = None, land_100m: float | None = None) -> dict:
    """규모검토 화면이 쓰는 도구. 화면의 부지·한도·지금 안을 사업 파일에 한 번에 담는다(없으면 만든다).
    scheme 은 MassingFlow.pack 결과, limits 는 {far: {value, source, url}}, others 는 견줄 안 [{label, metrics}].
    extra_addresses 는 한 대지로 합친 나머지 필지의 지번 주소.
    prices 는 {자산: {price, cap, occ, build, by: web|person, source, url}}, land_100m 은 사람이 넣은 토지비(억원)."""
    return project_mod.summary(project_mod.save_screen(address, uses, scheme, site, limits, others, name, extra_addresses, prices, land_100m))


@server.tool()
def project_business(project_id: str, xlsx_b64: str, name: str = "사업수지") -> dict:
    """쓰고 있는 사업수지 엑셀(base64)을 읽어 고른 배치안과 차이(gaps)를 낸다. 단위를 모르는 금액은 비운다."""
    import base64
    return project_mod.summary(project_mod.business(project_id, project_mod.read_xlsx(base64.b64decode(xlsx_b64)), name))


@server.tool()
def project_make_im(project_id: str, collect: bool = True, theme: str | None = None, audience: str | None = None, summary: bool = False, lang: str | None = None,
                    company: str | None = None, color: str | None = None, accent_color: str | None = None) -> dict:
    """고른 배치안 그대로 IM PPT·엑셀·검토 메모를 만든다(3차원 배치, 배치도, 평면·단면·입면 포함). 규모나 가정이 바뀌면 다시 부른다.
    나머지 인자는 make_im 과 같다."""
    r = project_mod.make(project_id, collect, theme=theme, audience=audience, summary=summary, lang=lang, company=company, color=color, accent_color=accent_color)
    c = r["check"]
    return {"files": r["files"], "files_note": r["files_note"], "check": {"pass": c["pass"], "values_checked": c["values_checked"], **{k: c[k][:10] for k in ("lost", "mismatch", "unexplained")}},
            "layout_problems": len((r["layout"] or {}).get("problems") or []), "review": (r["folder"] / "out" / "review.md").read_text(encoding="utf-8")[:6000], "project": project_mod.summary(r["rec"])}


@server.custom_route("/files", methods=["GET"])
async def files(request):
    from starlette.responses import PlainTextResponse, RedirectResponse, Response
    q = request.query_params
    p = q.get("p", "")
    if not storage.verify(p, q.get("e"), q.get("s")):
        return PlainTextResponse("링크가 맞지 않거나 만료됐습니다", status_code=403)
    # R2 downloads are direct, short-lived presigned GETs: large slide decks do
    # not pass through Vercel's response-body size limit. Keep legacy Blob routes.
    if storage.is_r2_path(p):
        try:
            url = storage.r2_download_url(p, q.get("e"))
        except Exception:
            return PlainTextResponse("파일 저장소에 연결할 수 없습니다", status_code=503)
        return RedirectResponse(url, status_code=302, headers={"Cache-Control": "private, no-store",
                                                               "Referrer-Policy": "no-referrer"})
    try:
        body, ctype = await storage.fetch(p)
    except Exception:
        return PlainTextResponse("파일을 읽을 수 없습니다", status_code=503)
    fname = re.sub(r"-[A-Za-z0-9]{20,}(?=\.)", "", Path(p).name)
    return Response(body, media_type=ctype, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{__import__('urllib.parse').parse.quote(fname)}",
        "Cache-Control": "private, no-store"})


@server.custom_route("/cron/cleanup", methods=["GET"])
async def cron_cleanup(request):
    """Vercel Cron(vercel.json, 하루 한 번): 링크가 끝난 Blob 파일을 지운다.
    CRON_SECRET 이 있어야만 돈다 — Vercel 이 'Authorization: Bearer <CRON_SECRET>' 를 붙여 부른다.
    (아무나 부르면 목록 조회가 Blob 업로드 한도를 깎을 수 있어 비밀값 없이는 열지 않는다.)"""
    from anyio import to_thread
    from starlette.responses import JSONResponse, PlainTextResponse
    secret = os.environ.get("CRON_SECRET", "")
    if not secret:
        return PlainTextResponse("CRON_SECRET 이 설정되지 않아 정리를 건너뜀", status_code=503)
    hdr = request.headers.get("authorization", "")
    if not hmac.compare_digest(hdr, f"Bearer {secret}"):
        return PlainTextResponse("인증 실패", status_code=401)
    if storage.backend() != "blob":
        return JSONResponse({"skipped": f"저장 방식이 {storage.backend()} — Blob 정리 안 함"})
    try:
        return JSONResponse(await to_thread.run_sync(storage.cleanup_blob))
    except Exception as e:  # noqa: BLE001 — 정지된 저장소 등
        return PlainTextResponse(f"정리 실패: {type(e).__name__}", status_code=503)


@server.custom_route("/health", methods=["GET"])
async def health(request):
    from starlette.responses import JSONResponse
    return JSONResponse({"ok": True, "token_set": bool(os.environ.get("IMAGENT_TOKEN"))})


# ------------------------------------------------------------------ IM Studio(웹 화면)
STUDIO_HTML = Path(__file__).parent / "web" / "studio.html"


@server.custom_route("/", methods=["GET"])
async def root(request):
    from starlette.responses import RedirectResponse
    return RedirectResponse("/studio")


@server.custom_route("/studio", methods=["GET"])
async def studio(request):
    from starlette.responses import HTMLResponse
    return HTMLResponse(STUDIO_HTML.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache"})


@server.custom_route("/studio/options", methods=["GET"])
async def studio_options(request):
    from starlette.responses import JSONResponse
    return JSONResponse({"sectors": list_sectors(), "themes": list_themes()})


STUDIO_FIELDS = ("assumptions_xlsx_b64", "address", "sector", "name", "theme", "audience", "summary", "lang", "assumptions")


@server.custom_route("/studio/make", methods=["POST"])
async def studio_make(request):
    """웹 화면의 'IM 만들기'. /mcp 와 같은 토큰 검사를 받는다(OPEN_PATHS 아님)."""
    from anyio import to_thread
    from starlette.responses import JSONResponse, PlainTextResponse
    try:
        body = await request.json()
    except ValueError:
        return PlainTextResponse("JSON 본문이 필요합니다", status_code=400)
    args = {k: body.get(k) for k in STUDIO_FIELDS if body.get(k) not in (None, "")}
    if not args.get("address") or not args.get("sector"):
        return PlainTextResponse("주소와 섹터를 넣어 주세요", status_code=400)
    if args.get("audience") == "full":
        args.pop("audience")
    try:
        res = await to_thread.run_sync(lambda: make_im(**args))
    except (SystemExit, ValueError, CollectError) as e:
        return PlainTextResponse(str(e), status_code=422)
    return JSONResponse(res)


MASSING_HTML, MASSING_ENGINE = STUDIO_HTML.with_name("massing.html"), STUDIO_HTML.with_name("massing_engine.js")


@server.custom_route("/massing", methods=["GET"])
async def massing(request):
    """3차원 규모검토 화면. 계산은 모두 브라우저에서 한다."""
    from starlette.responses import HTMLResponse
    page = MASSING_HTML.read_text(encoding="utf-8").replace("/*ENGINE*/", MASSING_ENGINE.read_text(encoding="utf-8"))
    page = page.replace("/*FLOW*/", STUDIO_HTML.with_name("massing_flow.js").read_text(encoding="utf-8"))
    page = page.replace("/*PARCEL*/", STUDIO_HTML.with_name("parcel_image.js").read_text(encoding="utf-8"))
    page = page.replace("/*SITE*/", STUDIO_HTML.with_name("massing_site.js").read_text(encoding="utf-8"))
    page = page.replace("/*PROJECT*/", STUDIO_HTML.with_name("massing_project.js").read_text(encoding="utf-8"))
    page = page.replace("/*MATRIX*/null", STUDIO_HTML.with_name("site_matrix.json").read_text(encoding="utf-8").replace("<", "\\u003c"))
    return HTMLResponse(page, headers={"Cache-Control": "no-cache"})


def _plan_names(rows: list[dict]) -> list[str]:
    """토지이용계획의 지역·지구 이름. 닿기만 한 것(접함)은 빼고, 학교 주변 절대·상대보호구역은 매트릭스가 쓰는 '교육환경보호구역'으로도 넣는다."""
    names = {r["name"] for r in rows if r.get("name") and r.get("relation") != "접함"}
    if names & {"절대보호구역", "상대보호구역"}:
        names.add("교육환경보호구역")
    return sorted(names)


def massing_site(address: str, extra_addresses: list[str] | None = None) -> dict:
    """주소 → 3차원 규모검토 화면의 대지 입력(필지 윤곽·접한 도로 폭·용도지역 한도·기존 건물)."""
    from .collect.orchestrator import collect as collect_site
    from .collect.site_shape import joined_outline
    from .estimate.scale_review import seoul_zone_rule
    d = Deal({"meta": {"deal_id": "massing", "sector": "dev_office", "address": address}})
    st = collect_site(d, address, client=Client(cache_dir=WORK / "cache"), rtms_kinds=(), log=None, shape=True, site_only=True, extra_addresses=extra_addresses)
    estimator.run(d)
    v = lambda x: x.value if isinstance(x, Fact) else x  # noqa: E731
    rows = lambda t: [{k: v(x) for k, x in r.items()} for r in (d.table(t) or {}).get("rows") or []]  # noqa: E731
    out = {"address": address, "area_m2": d.val("site.parcels_area_m2"), "zoning": sorted({r["zoning"] for r in rows("parcels") if r.get("zoning")}),
           "bcr_pct": d.val("scale.bcr_limit_pct"), "far_pct": d.val("scale.far_limit_pct"),
           "zone_rule": seoul_zone_rule(address, [r.get("zoning") for r in rows("parcels")]),
           "plans": _plan_names(rows("land_use_plan")),
           "existing": rows("existing_buildings"), "poly": None, "note": None}
    out["parcels"] = [{k: r.get(k) for k in ("jibun", "area", "zoning", "price")} for r in rows("parcels")]
    out["missing_parcels"] = st["extra_parcels"] if extra_addresses and not str(st.get("extra_parcels") or "ok").startswith("ok") else None
    pa = [(r["price"], r["area"]) for r in rows("parcels") if r.get("price") and r.get("area")]
    out["region"] = region_rules.status(address, out["zoning"], WORK)
    out["land_price"] = round(sum(p * a for p, a in pa) / sum(a for _, a in pa)) if pa else None   # 개별공시지가(원/㎡) 면적 가중 평균
    ex = max(out["existing"], key=lambda r: r.get("tot_area") or 0, default=None)
    up = re.match(r"\d+", str((ex or {}).get("floors") or ""))
    year = re.match(r"(19|20)\d\d", str((ex or {}).get("approved") or ""))
    # 검토 매트릭스(site_matrix.json)가 쓰는 부지 사실. 못 받은 값은 None 으로 두어 '확인 필요'가 되게 한다
    out["facts"] = {"sido": (region_rules.region_of(address) or {}).get("sido") or address.split()[0], "zones": out["zoning"] or None, "plans": out["plans"] or None,
                    "site_area_m2": out["area_m2"], "station_name": d.val("location.nearest_station"), "station_dist_m": d.val("location.nearest_station_m"),
                    "existing_gfa_m2": ex.get("tot_area") if ex else None, "existing_floors": int(up.group()) if up else None,
                    "existing_year": int(year.group()) if year else None, "land_price_won_m2": out["land_price"]}
    if d.meta.get("site_shape"):
        try:
            out.update(joined_outline(d.meta["site_shape"]))
        except ValueError as e:
            out["note"] = str(e)
    else:
        out["note"] = "필지 윤곽을 받지 못했습니다(" + str(st.get("site_shape") or "지적도 조회 안 됨") + ")"
    return out


# 화면이 부르는 주소의 한도(10분에 이용자마다·모두 합쳐·동시에). 대지는 필지마다 한 번씩 부른다
SITE_GATE, FEAS_GATE, SITE_RECENT = guard.Gate(30, 90, 2), guard.Gate(120, 400, 2), guard.Recent()
REGION_GATE, PROJECT_GATE, PROJECT_BODY = guard.Gate(20, 60, 2), guard.Gate(60, 200, 2), 2 * 1024 * 1024
READ_GATE = guard.Gate(200, 800, 8)      # 사업 파일 읽기. IM 을 만드는 몇 분 동안 화면이 10초마다 물어보므로 만드는 자리와 따로 센다


@server.custom_route("/massing/site", methods=["POST"])
@guard.guarded
async def massing_site_route(request):
    """주소로 대지 불러오기. /mcp 와 같은 토큰 검사를 받는다(OPEN_PATHS 아님)."""
    from starlette.responses import JSONResponse
    address = " ".join(str((await guard.read_json(request)).get("address") or "").split())
    if not address:
        raise guard.Refused(400, "주소를 넣어 주세요")
    if len(address) > 200:
        raise guard.Refused(400, "주소가 너무 깁니다. 한 곳만 넣어 주세요")
    out = SITE_RECENT.get(address)
    if out is None:
        out = await guard.run(SITE_GATE, request, lambda: massing_site(address))
        if out.get("poly"):                       # 일부만 받은 결과는 다시 조회할 수 있게 기억하지 않는다
            SITE_RECENT.put(address, out)
    else:                                         # 그 사이 지역 기준을 조사·대조했을 수 있다
        from anyio import to_thread
        out = {**out, "region": await to_thread.run_sync(lambda: region_rules.status(address, out["zoning"], WORK))}
    return JSONResponse(out)


def massing_region(address: str, zones: list[str], action: str) -> dict:
    """지역 기준: research 는 조례를 찾아 읽고 저장한다(사람이 '진행'을 누른 뒤에만). confirm 은 원문과 대조했다는 표시."""
    r = region_rules.region_of(address)
    if not r:
        raise ValueError("주소에서 시·도와 시·군을 읽지 못했습니다")
    if r["sido"] == "서울":
        raise ValueError("서울 기준은 이미 들어 있습니다")
    today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).date().isoformat()
    rule = None
    if action == "research":
        rule = region_rules.research(address, Client(timeout=40), today)
        old = region_rules.load(r["key"], WORK)
        if rule["plan"] or not old:                 # 연결이 끊긴 조사로 앞서 찾은 값을 지우지 않는다
            region_rules.save(rule, WORK)
        else:
            rule = {**old, "problems": rule["problems"]}
    elif action == "confirm":
        rule = region_rules.confirm(r["key"], WORK, today)
    elif action != "status":
        raise ValueError(f"모르는 동작입니다: {action}")
    return region_rules.status(address, zones, WORK, rule)


@server.custom_route("/massing/region", methods=["POST"])
@guard.guarded
async def massing_region_route(request):
    """지역 기준 조사·대조. /mcp 와 같은 토큰 검사를 받는다(OPEN_PATHS 아님)."""
    from starlette.responses import JSONResponse
    b = await guard.read_json(request)
    address, zones, action = str(b.get("address") or "").strip()[:200], b.get("zones") or [], str(b.get("action") or "status")
    if not isinstance(zones, list):
        raise guard.Refused(400, "JSON 본문이 필요합니다")
    zones = [str(z) for z in zones][:10]
    return JSONResponse(await guard.run(REGION_GATE, request, lambda: massing_region(address, zones, action)))


MASSING_SECTORS = {"officetel": "dev_officetel", "housing": "dev_residential", "office": "dev_office", "datacenter": "dev_datacenter",
                   "hotel": "dev_hotel", "senior": "dev_senior_housing"}


INPUT_MAX = {"개월": 600, "년": 100, "년차": 100, "개월/년": 12, "회": 100, "%": 10000}       # 기간은 달마다 현금흐름을 만들므로 터무니없이 길면 서버가 멈춘다


def massing_feasibility(use: str, address: str, assumptions: dict) -> dict:
    """3차원 규모검토 시나리오 하나를 사업수지 모델에 넣은 결과. PPT 없이 숫자만. 모자란 입력은 missing 에 이름으로 준다."""
    from . import cli
    from .model import MODELS, run_model
    if use not in MASSING_SECTORS:
        raise ValueError(f"사업수지 모델이 없는 용도입니다: {use}")
    sector = MASSING_SECTORS[use]
    spec = MODELS[sectors.get(sector).model].SPEC
    vals = {k: v for k, v in assumptions.items() if k in spec and isinstance(v, (int, float)) and not isinstance(v, bool)}
    for k, v in vals.items():
        if not math.isfinite(v) or abs(v) > INPUT_MAX.get(spec[k][1], 1e15):
            raise ValueError(f"값이 너무 크거나 숫자가 아닙니다: {spec[k][2]}")
    vals.setdefault("sale_rate_pct", 100)            # 간이 계산과 같은 조건(전량 분양·입소, 준공 2개월 뒤 정산)
    vals.setdefault("move_in_pct", 100)
    vals.setdefault("months_after_completion", 2)
    vals = {k: v for k, v in vals.items() if k in spec}
    d = Deal({"meta": {"deal_id": "massing", "sector": sector, "address": address or None}})
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "assumptions.yaml").write_text(yaml.safe_dump({"assumptions": vals}), encoding="utf-8")
        cli.apply_inputs(d, Path(tmp), log=lambda *_: None)
    estimator.run(d)
    run_model(d)
    missing = (d.meta.get("model") or {}).get("missing_inputs") or []
    out = {k: d.val(p) for k, p in (("profit", "returns.profit"), ("margin_pct", "returns.margin_pct"), ("equity_irr_pct", "returns.equity_irr_pct"),
                                    ("project_irr_pct", "returns.project_irr_pct"), ("tdc", "cost.tdc"), ("land", "cost.land"), ("construction", "cost.construction"), ("revenue", "revenue.total"), ("land_breakeven", "cost.land_breakeven"))}
    out = {k: v if isinstance(v, (int, float)) and math.isfinite(v) else None for k, v in out.items()}
    return {**out, "missing": [spec[n][2] if n in spec else n for n in missing], "inputs": vals}


@server.custom_route("/massing/feasibility", methods=["POST"])
@guard.guarded
async def massing_feasibility_route(request):
    """시나리오 사업수지. /mcp 와 같은 토큰 검사를 받는다(OPEN_PATHS 아님)."""
    from starlette.responses import JSONResponse
    b = await guard.read_json(request)
    use, address, a = str(b.get("use") or ""), str(b.get("address") or "").strip()[:200], b.get("assumptions") or {}
    if not isinstance(a, dict):
        raise guard.Refused(400, "JSON 본문이 필요합니다")
    return JSONResponse(await guard.run(FEAS_GATE, request, lambda: massing_feasibility(use, address, a)))


@server.custom_route("/massing/project", methods=["POST"])
@guard.guarded
async def massing_project_route(request):
    """규모검토 화면 ↔ 사업 파일. action: assets | list | create | research | scale | save_screen | make | open | save. /mcp 와 같은 토큰 검사를 받는다(OPEN_PATHS 아님)."""
    from starlette.responses import JSONResponse

    def work(b):
        act = b.get("action")
        if act == "list":
            return project_mod.listing()
        if act == "assets":
            return project_mod.assets()
        if act == "create":
            rec = project_mod.open_project(b.get("address"), b.get("uses"), b.get("name"))[0]
        elif act == "research":
            rec = project_mod.research(b.get("id"))
        elif act == "scale":
            rec = project_mod.scale(b.get("id"))
        elif act == "save_screen":
            rec = project_mod.save_screen(b.get("address"), b.get("uses"), b.get("scheme"), b.get("site"), b.get("limits"), b.get("others"), b.get("name"), b.get("extra_addresses"), b.get("prices"), b.get("land_100m"))
        elif act == "make":
            rec = project_mod.make(b.get("id"))["rec"]
        elif act == "open":
            rec = project_mod.load(b.get("id"))
        elif act == "save":
            rec = project_mod.choose(b.get("id"), drawn=b.get("scheme"), base_rev=b.get("rev"), prices=b.get("prices"), limits_=b.get("limits"))
        else:
            raise ValueError(f"모르는 동작입니다: {act}")
        lim = project_mod.limits(rec, project_mod.judge(rec))
        try:
            spec = project_mod.spec(rec, lim)[0]
        except project_mod.ProjectError:
            spec = None                                   # 면적·한도를 아직 모르면 화면 값은 그대로 둔다
        return {**project_mod.summary(rec), "spec": spec, "prices": rec.get("prices") or {}}
    b = await guard.read_json(request, PROJECT_BODY)
    try:
        return JSONResponse(await guard.run(READ_GATE if b.get("action") in ("assets", "list", "open") else PROJECT_GATE, request, lambda: work(b)))
    except storage.VersionConflict:
        raise guard.Refused(409, "다른 곳에서 먼저 고친 사업 파일입니다. 다시 불러온 뒤 저장해 주세요") from None
    except massing_js.MassingUnavailable as e:
        raise guard.Refused(422, str(e)) from None


OPEN_PATHS = ("/files", "/health", "/", "/studio", "/studio/options", "/massing", "/cron/cleanup")   # /cron 은 CRON_SECRET 으로 자체 검사


class BearerAuth:
    """IMAGENT_TOKEN 으로 /mcp 를 막는 ASGI 래퍼. lifespan 등 http 아닌 이벤트는 그대로 넘긴다."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path", "") in OPEN_PATHS:
            return await self.app(scope, receive, send)
        token = os.environ.get("IMAGENT_TOKEN", "")
        if not token:
            if os.environ.get("IMAGENT_ALLOW_NO_TOKEN") == "1":
                return await self.app(scope, receive, send)
            return await _plain(send, 503, "서버에 IMAGENT_TOKEN 이 설정되지 않았습니다")
        hdr = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
        from urllib.parse import parse_qs
        qtok = (parse_qs((scope.get("query_string") or b"").decode()).get("token") or [""])[0]
        if hmac.compare_digest(hdr, f"Bearer {token}") or (qtok and hmac.compare_digest(qtok, token)):
            return await self.app(scope, receive, send)
        return await _plain(send, 401, "인증 실패", {b"www-authenticate": b'Bearer realm="im-agent"'})


async def _plain(send, status, text, headers=None):
    body = text.encode()
    hs = [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(body)).encode())]
    hs += list((headers or {}).items())
    await send({"type": "http.response.start", "status": status, "headers": hs})
    await send({"type": "http.response.body", "body": body})


def http_app():
    inner = server.streamable_http_app(
        streamable_http_path="/mcp", stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

    async def app(scope, receive, send):
        # 서버가 먼저 보내는 알림은 없는데, GET /mcp 를 받아 주면 빈 연결이 Vercel 제한 시간(300초)까지 남는다. MCP 규격대로 405 로 답한다
        if scope["type"] == "http" and scope.get("method") == "GET" and scope.get("path", "").rstrip("/") == "/mcp":
            return await _plain(send, 405, "이 서버는 알림 연결을 쓰지 않습니다", {b"allow": b"POST, DELETE"})
        return await inner(scope, receive, send)
    return BearerAuth(app)


def serve(stdio: bool = False, host: str = "127.0.0.1", port: int = 8000):
    if stdio:
        server.run("stdio")
        return
    import uvicorn
    uvicorn.run(http_app(), host=host, port=port)
