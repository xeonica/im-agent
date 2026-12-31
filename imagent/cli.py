"""명령줄 실행.

  python -m imagent run --deal deals/seun641 --address "서울특별시 중구 인현동2가 181-22" \
      --name "세운6-4-1구역 PFV" --sector dev_residential [--notice 고시문.pdf] [--offline]
  python -m imagent init --deal deals/새딜 --sector op_office          # 가정 입력 틀만 만든다
  python -m imagent sectors                                               # 트랙·섹터 목록
  python -m imagent check --pptx out/IM.pptx --deal deals/seun641/deal.json --xlsx out/model.xlsx
  python -m imagent keys                                                  # 필요한 키와 설정 상태

딜 폴더 구조
  deal.json         모든 값과 출처 장부(자동 생성·갱신)
  assumptions.yaml  사람이 넣는 가정값·문장(빈칸이면 계산하지 않음)
  documents.yaml    사람이 문서에서 옮긴 값(고시문·감정평가서 등, 출처 필수)
  out/              IM.pptx, model.xlsx, check.json, review.md
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

import yaml

from .deal import Deal
from .facts import Fact, Source
from .collect.http import KEYS, Client
from .collect.orchestrator import collect
from . import sectors
from .model import run_model, spec_for, MODELS
from .estimate import estimator, scale_review
from .collect import notice_registry
from .render.pptx_builder import build_pptx
from .render.themes import THEMES, get_theme
from .render.check import check, summary_items
from .render.xlsx import export
from .render import versions
from .render import audience as audience_mod
from .slide_types import load_outline

ROOT = Path(__file__).resolve().parent
ASSUMPTION_SRC = Source(id="USER_ASSUMPTION", title="검토자 가정값", method="human",
                        note="사람이 입력한 가정. 근거는 각 값의 note 참조")
SCALE_SRC = Source(id="SCALE_REVIEW", title="규모검토 배치안(사업 파일)", method="human",
                   note="3차원 규모검토에서 고른 안의 면적·층수·주차. 개략 검토라 건축사 확인 필요")
NARRATIVE_SRC = Source(id="USER_NARRATIVE", title="검토자 작성 문장", method="human")



# ------------------------------------------------------------------ 입력 파일
def assumptions_template(sector: str) -> str:
    prof = sectors.get(sector)
    spec = MODELS[prof.model].SPEC
    lines = [f"# 섹터: {prof.sector} ({sectors.TRACKS[prof.track]}) — 모델 {prof.model}",
             "# 가정값 입력 틀 — 비워 두면(null) 그 값과 그 값에 기대는 계산은 빈칸으로 나갑니다.",
             "# 숫자를 넣을 때는 근거를 note 에 적어 두세요. 예) resi_price_ppy: {value: 5500, note: '인근 신축 분양가 참고'}",
             "assumptions:"]
    for name, (paths, unit, desc) in spec.items():
        lines.append(f"  {name}: null    # {desc} [{unit or '-'}]")
    lines.append("parties:     # 참여사 이름(선택) — 넣으면 DART_KEY 로 사업보고서 재무를 가져옵니다")
    for role, label in (("contractor", "시공사"), ("developer", "시행사"), ("sponsor", "스폰서"), ("tenant", "주요 임차인")):
        lines.append(f"  {role}: null    # {label}")
    lines.append("narrative:   # IM 문장 자리. 사람이 씁니다(에이전트가 지어 넣지 않음)")
    for k in prof.narrative:
        lines.append(f"  {k}: null")
    return "\n".join(lines) + "\n"


def documents_template() -> str:
    return """# 문서에서 사람이 옮긴 값. 출처(sources)를 먼저 적고, 값마다 source_id 를 붙입니다.
# status: review 는 '원문 대조 필요', filled 는 '대조 완료'.
sources: []
#  - {id: DOC_EXAMPLE, title: '문서 제목', publisher: '발행 기관', url: 'https://...', as_of: '2026-01-01'}
facts: {}
#  planning.far_max_pct: {value: 800, unit: '%', source_id: DOC_EXAMPLE, status: review, note: '3쪽 표 2'}
tables: {}
#  rent_roll:                       # 임차인 현황(리츠 공시·감정평가서 등에서 옮김)
#    title: 임차인 현황
#    source_id: DOC_EXAMPLE
#    columns: [{key: tenant, label: 임차인}, {key: area, label: 임대면적(평), unit: 평, fmt: ',.0f'},
#              {key: expiry, label: 만기}]
#    rows: [{tenant: 'A사', area: 1200, expiry: '2028-06'}]
"""


def _load_yaml(p: Path) -> dict:
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}


def regen(folder: Path, xlsx: Path, theme=None, audience=None, log=print) -> dict:
    """엑셀에서 고친 가정을 assumptions.yaml 에 반영하고, 이미 수집한 deal.json 으로 IM 을 다시 만든다."""
    from .render import xlsx_inputs
    folder = Path(folder)
    deal = Deal.load(folder / "deal.json")
    changes = xlsx_inputs.apply(folder, xlsx, list(spec_for(deal)))
    (folder / "out").mkdir(parents=True, exist_ok=True)
    (folder / "out" / "excel_changes.md").write_text(xlsx_inputs.changes_md(changes, Path(xlsx).name),
                                                     encoding="utf-8")
    m = deal.meta
    res = run(folder, m.get("address"), m.get("name"), m.get("sector"), collect_data=False, log=log,
              theme=theme or m.get("theme"), audience=audience)
    return {**res, "changes": changes}


OPTION_NAMES = ("vehicle",)   # 투자기구: 리츠·펀드·PFV


def apply_inputs(deal: Deal, folder: Path, log=print):
    """assumptions.yaml·documents.yaml 을 deal 에 반영."""
    a = _load_yaml(folder / "assumptions.yaml")
    deal.add_source(ASSUMPTION_SRC)
    deal.add_source(NARRATIVE_SRC)
    spec = spec_for(deal)
    n = 0
    deal.meta.pop("given_estimates", None)
    for name, (paths, unit, desc) in spec.items():
        raw = (a.get("assumptions") or {}).get(name)
        val, note = (raw.get("value"), raw.get("note")) if isinstance(raw, dict) else (raw, None)
        path = f"assumptions.{name}"
        origin = raw.get("source") if isinstance(raw, dict) else None
        if val is not None and origin in ("evidence", "default"):      # 사업 파일의 추정값: 사람이 넣은 값이 아니므로 '추정 — 확인 필요'로 간다
            deal.meta.setdefault("given_estimates", {})[name] = {"value": val, "unit": unit, "note": note or ""}
            deal.set(path, Fact.blank(unit=unit, note=f"가정 입력 필요: {desc}"))
        elif val is not None and origin == "scale":                    # 규모검토에서 고른 안의 값
            deal.add_source(SCALE_SRC)
            deal.set(path, Fact(value=val, unit=unit, source_id="SCALE_REVIEW", method="human", status="review", note=note))
            n += 1
        elif val is None:
            deal.set(path, Fact.blank(unit=unit, note=f"가정 입력 필요: {desc}"))
        else:
            deal.set(path, Fact(value=val, unit=unit, source_id="USER_ASSUMPTION", method="human", note=note))
            n += 1
    for name in OPTION_NAMES:                      # 숫자가 아닌 선택 항목(투자기구 등)
        raw = (a.get("assumptions") or {}).get(name)
        val = raw.get("value") if isinstance(raw, dict) else raw
        if val not in (None, ""):
            deal.set(f"assumptions.{name}", Fact(value=str(val), source_id="USER_ASSUMPTION", method="human"))
    for name, (unit, _desc) in scale_review.NUMERIC_OPTIONS.items():     # 규모검토 선택 입력(건폐율·최고높이·층고)
        raw = (a.get("assumptions") or {}).get(name)
        val, note = (raw.get("value"), raw.get("note")) if isinstance(raw, dict) else (raw, None)
        deal.facts.get("assumptions", {}).pop(name, None)
        if val in (None, ""):
            continue
        if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
            raise SystemExit(f"{name} 은 0보다 큰 숫자여야 합니다: {val!r}")
        deal.set(f"assumptions.{name}", Fact(value=val, unit=unit, source_id="USER_ASSUMPTION", method="human", note=note))
    for k in sectors.get(deal.meta.get("sector")).narrative:
        v = (a.get("narrative") or {}).get(k)
        deal.set(f"narrative.{k}", Fact(value=v, source_id="USER_NARRATIVE", method="human") if v
                 else Fact.blank(note="검토자 작성 문장 자리"))
    for role, v in (a.get("parties") or {}).items():
        if v:
            deal.set(f"parties.{role}", Fact(value=str(v), source_id="USER_ASSUMPTION", method="human"))
    d = _load_yaml(folder / "documents.yaml")
    for s in d.get("sources") or []:
        deal.add_source(Source(**{"method": "document", **s}))
    m = 0
    deal.meta["document_paths"] = list((d.get("facts") or {}).keys())
    for path, f in (d.get("facts") or {}).items():
        deal.set(path, Fact(value=f.get("value"), unit=f.get("unit"), source_id=f.get("source_id"),
                            as_of=f.get("as_of"), method=f.get("method", "document"),
                            status=f.get("status", "review"), note=f.get("note")))
        m += 1
    for tname, t in (d.get("tables") or {}).items():
        sid = t.get("source_id")
        units = {c["key"]: c.get("unit") for c in t.get("columns", [])}
        rows = []
        for r in t.get("rows") or []:
            row = {}
            for k, v in r.items():
                row[k] = (Fact(value=v, unit=units.get(k), source_id=sid, method="document", status="review")
                          if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
            rows.append(row)
        cols = [{kk: vv for kk, vv in c.items() if kk != "unit"} for c in t.get("columns", [])]
        deal.set_table(tname, t.get("title", tname), cols, rows, source_id=sid)
        m += len(rows)
    log(f"  가정값 {n}개, 문서값 {m}개 반영")


# ------------------------------------------------------------------ 파이프라인
def run(folder: Path, address: str | None, name: str | None, sector: str | None,
        notice: str | None = None, offline: bool = False, collect_data: bool = True,
        outline_path: str | None = None, rtms_months: int = 12, estimate: bool = True, log=print,
        theme: str | None = None, audience: str | None = None, summary: bool = False,
        lang: str | None = None, extra_addresses: list[str] | None = None,
        company: str | None = None, company_en: str | None = None, design: str | None = None,
        color: str | None = None, accent_color: str | None = None) -> dict:
    th = get_theme(theme)
    from .render import palette as palette_mod
    try:
        pal = palette_mod.resolve(color, accent_color)      # 잘못된 색이면 수집 전에 멈춤
    except ValueError as e:
        raise SystemExit(str(e))
    design = design or os.environ.get("IMAGENT_DESIGN") or "layout"   # 기본: 기준 레이아웃(19종)
    if lang not in (None, "ko", "en"):
        raise SystemExit(f"lang 은 ko 또는 en: {lang}")
    audience_mod.apply({"chapters": [], "slides": []}, audience)      # 잘못된 audience 면 수집 전에 멈춤                    # 잘못된 테마 이름이면 수집 전에 멈춤
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    dpath = folder / "deal.json"
    deal = Deal.load(dpath) if dpath.exists() else Deal({"meta": {"deal_id": folder.name}}, path=dpath)
    deal.path = dpath
    if sector:
        deal.meta["sector"] = sector
    prof = sectors.get(deal.meta.get("sector"))
    if prof.status == "planned" or not prof.outline:
        raise SystemExit(f"{prof.sector}({prof.id})는 아직 IM 생성 준비 전입니다: {prof.note}")
    deal.meta["sector"] = prof.id
    if name:
        deal.meta["name"] = name
    if company is not None:                # 작성 회사명: 입력할 때만 표기(기본 빈칸)
        deal.meta["company"] = company.strip()
    if company_en is not None:
        deal.meta["company_en"] = company_en.strip()
    if color is not None or accent_color is not None:   # 색 지정: 넣을 때만 바꿈(빈 값이면 기준 레이아웃 색으로)
        if pal:
            deal.meta["palette"] = pal
        else:
            deal.meta.pop("palette", None)
    deal.meta.pop("palette_result", None)
    address = address or deal.meta.get("address")
    if not address:
        raise SystemExit("주소가 필요합니다: --address")
    for fname, body in (("assumptions.yaml", assumptions_template(deal.meta["sector"])),
                        ("documents.yaml", documents_template())):
        if not (folder / fname).exists():
            (folder / fname).write_text(body, encoding="utf-8")
            log(f"  입력 틀 생성: {folder / fname}")
    deal.review = []                       # 매 실행마다 새로 기록
    deal.add_source(Source(id="USER_INPUT", title="입력 가정(주소·가정값)", method="human"))
    deal.set("deal.name", Fact(value=deal.meta.get("name") or folder.name, source_id="USER_INPUT", method="human"))
    deal.set("deal.sector", Fact(value=prof.sector, source_id="USER_INPUT", method="human", note="섹터 프로필"))
    deal.set("deal.track", Fact(value=sectors.TRACKS[prof.track], source_id="USER_INPUT", method="human"))
    deal.set("deal.date", Fact(value=dt.date.today().strftime("%Y. %m."), source_id="USER_INPUT", method="human",
                               note="작성일"))

    log("[1/5] 입력 반영")
    apply_inputs(deal, folder, log)
    sid = notice_registry.apply(deal, address or deal.meta.get("address") or "")
    if sid:
        log(f"  고시 값 반영: {sid}(원문 대조한 공개 고시)")

    status = {}
    if collect_data:
        log("[2/5] 공개자료 수집")
        client = Client(cache_dir=folder / "cache", offline=offline)
        status = collect(deal, address, client=client, notice_pdf=notice, rtms_months=rtms_months,
                         rtms_kinds=prof.rtms_kinds, comps_filter=prof.comps, log=log,
                         land_comps=prof.track == "development", extra_addresses=extra_addresses)
        deal.meta["collect_status"] = status
        jib = deal.val("site.jibun_address")
        if not sid and jib and str(jib).strip() != str(address).strip():    # 도로명 주소로 넣어도 고시 지번과 맞춰 봄
            sid = notice_registry.apply(deal, str(jib))
            if sid:
                log(f"  고시 값 반영: {sid}(찾은 지번 주소 {jib}로 맞춤)")
    else:
        deal.meta["address"] = address
        deal.set("site.address_input", Fact(value=address, source_id="USER_INPUT", method="human"))

    log("[3/5] 사업수지 모델")
    est = estimator.run(deal, enabled=estimate)
    if estimate:
        e = deal.meta.get("estimates") or {}
        log(f"  추정 가정값 {len(e.get('filled', []))}개(확인 필요), 추정 못 한 빈칸 {len(e.get('blank', []))}개")
    res = run_model(deal)
    from .model import notice_kpi
    notice_kpi.attach(deal)                # 정비계획 고시가 있는 딜: 고시 없이 돌린 모델 오차(KPI)
    if res.get("missing"):
        log(f"  가정 빈칸 {len(res['missing'])}개 → 결과 빈칸: {', '.join(res['missing'])}")
    deal.meta["theme"] = th.name
    deal.save(dpath)

    out = folder / "out"
    log("[4/5] 엑셀·PPT 생성")
    xlsx = export(deal, out / "model.xlsx", res)
    outline = audience_mod.apply(load_outline(outline_path or ROOT / "outlines" / f"{prof.outline}.yaml"), audience)
    deal.meta["audience"] = audience or "full"
    pptx = out / "IM.pptx"
    prev = versions.keep_previous(pptx)
    build_pptx(deal, outline, pptx, theme=th)
    rep = check(pptx, deal=deal, xlsx_path=xlsx)
    cs = {"items": summary_items(rep, deal)}
    build_pptx(deal, outline, pptx, check_summary=cs, theme=th)
    design_lines, layout_rep = [], None
    if design != "classic":                    # 기본: 기준 레이아웃(19종) 디자인. classic = 예전 디자인
        design_lines, layout_rep = _restyle(pptx, deal, outline, th, cs, xlsx, log)
    elif deal.meta.get("palette"):
        design_lines = ["## 디자인", "", "- 색 지정은 기준 레이아웃 디자인에만 적용(예전 디자인은 theme 로 색을 고름)", ""]

    log("[5/5] 숫자 대조")
    rep = check(pptx, deal=deal, xlsx_path=xlsx)
    (out / "check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    extra = list(design_lines)
    summ = None
    if summary or (audience or "").lower() == "ic":   # IC 보고용 5~6장 요약본
        summ = out / "IM_IC요약.pptx"
        so = audience_mod.summary_outline(outline)
        build_pptx(deal, so, summ, theme=th)
        if design != "classic":
            _restyle(summ, deal, so, th, None, xlsx, log)
        srep = check(summ, deal=deal, xlsx_path=xlsx)
        extra += ["## IC 요약본", "", f"- {summ.name}: {len(so['slides'])}장, 숫자 대조 {'통과' if srep['pass'] else '실패'} "
                  f"(값 {srep['values_checked']}개, 사라짐 {len(srep['lost'])}, 불일치 {len(srep['mismatch'])}, "
                  f"출처 없는 숫자 {len(srep['unexplained'])})", ""]
        rep = dict(rep, summary=srep)
    en = None
    if lang == "en":                           # 같은 숫자로 영문판
        en = out / "IM_EN.pptx"
        build_pptx(deal, outline, en, check_summary={"items": summary_items(rep, deal)}, theme=th, lang="en")
        erep = check(en, deal=deal, xlsx_path=xlsx)
        from .render.versions import slide_texts
        left = sorted({t for sl in slide_texts(en) for t in sl["texts"] if re.search(r"[가-힣]", t)})
        extra += ["## 영문판", "", f"- {en.name}: 숫자 대조 {'통과' if erep['pass'] else '실패'} "
                  f"(값 {erep['values_checked']}개, 사라짐 {len(erep['lost'])}, 불일치 {len(erep['mismatch'])}, "
                  f"출처 없는 숫자 {len(erep['unexplained'])})",
                  f"- 한글이 남은 문구 {len(left)}개(용어집 imagent/i18n/*.tsv 에 추가하면 번역됨)"]
        extra += [f"  - {t[:60]}" for t in left[:15]] + [""]
        rep = dict(rep, english=erep, english_untranslated=len(left))
    if prev:                                   # 이전 버전과 달라진 숫자·문장
        ch = versions.diff(prev, pptx)
        (out / "changes.md").write_text(versions.changes_md(ch, f"이전 버전({prev.name})과 달라진 곳"), encoding="utf-8")
        extra += ["## 이전 버전과 달라진 곳", "",
                  f"- 숫자 {sum(c['kind'] == '숫자' for c in ch)}곳, 문장 {sum(c['kind'] == '문장' for c in ch)}곳, "
                  f"장 추가·삭제 {sum(c['kind'].startswith('장') for c in ch)}곳 — 자세한 내용은 out/changes.md", ""]
    pend = versions.pending_edits(folder, pptx)
    if pend:                                   # 사람이 고친 부분이 새 PPT 에 없음
        extra += ["## 사람이 고친 부분 중 새 PPT 에 없는 것 (다시 반영 필요)", ""]
        extra += [f"- {e['at']} 기록 · {e['title']}: {e['before'] or '—'} → {e['after']}" for e in pend[:30]] + [""]
    memo = review_memo(deal, rep, status) + ("\n".join(extra) + "\n" if extra else "")
    (out / "review.md").write_text(memo, encoding="utf-8")
    # PPT 를 만들 때 정해진 색(색 지정 결과)·글자색 보정은 deal.json 저장 뒤에 생기므로 따로 남긴다
    # (서버 make_im 결과의 design.colors 가 이 값을 읽음)
    rendered = {k: deal.meta[k] for k in ("palette_result", "contrast_fixed") if k in deal.meta}
    if rendered:
        saved = Deal.load(dpath)
        saved.meta.update(rendered)
        saved.save(dpath)
    log(f"  대조 {'통과' if rep['pass'] else '실패'}: 값 {rep['values_checked']}개, 사라짐 {len(rep['lost'])}, "
        f"불일치 {len(rep['mismatch'])}, 출처 없는 숫자 {len(rep['unexplained'])}")
    log(f"  결과: {pptx}, {xlsx}, {out / 'review.md'}")
    return {"pptx": pptx, "xlsx": xlsx, "check": rep, "status": status, "model": res, "summary_pptx": summ,
            "english_pptx": en, "layout_check": layout_rep}


def _restyle(pptx, deal, outline, th, cs, xlsx, log):
    """기존 엔진 결과를 기준 레이아웃 디자인으로 바꾼다. 못 하면 예전 디자인을 두고 이유를 적는다."""
    from .render import layout_deck
    before = check(pptx, deal=deal, xlsx_path=xlsx)
    res = layout_deck.apply(pptx, deal, outline, theme=th, check_summary=cs)
    lines, lrep = ["## 디자인", ""], None
    try:
        lines, lrep = _restyle_report(res, pptx, deal, xlsx, before, lines)
    except Exception as e:                 # 점검 중 오류 → 예전 디자인으로
        if res.get("ok"):
            layout_deck.revert(res, pptx)
        lines = ["## 디자인", "", f"- 새 디자인 점검 중 오류로 예전 디자인으로 만들었습니다({type(e).__name__}: {e})"]
        lrep = None
    log("  " + lines[-1].lstrip("- "))
    layout_deck.cleanup(res)
    return lines + [""], lrep


def _restyle_report(res, pptx, deal, xlsx, before, lines):
    from .render import layout_deck
    lrep = None
    if res.get("ok"):
        after = check(pptx, deal=deal, xlsx_path=xlsx)
        bad = lambda r: len(r["lost"]) + len(r["mismatch"]) + len(r["unexplained"])
        if bad(after) > bad(before):
            layout_deck.revert(res, pptx)
            lines.append(f"- 새 디자인 결과가 숫자 대조에서 문제가 늘어 예전 디자인으로 만들었습니다"
                         f"(사라짐 {len(after['lost'])}, 불일치 {len(after['mismatch'])}, "
                         f"출처 없는 숫자 {len(after['unexplained'])})")
            for x in (after["lost"] + after["mismatch"] + after["unexplained"])[:8]:
                lines.append(f"  - {x.get('slide', '')}쪽 {x.get('path', x.get('text', ''))}: "
                             f"{str(x.get('expected', x.get('found', x.get('number', ''))))[:60]}")
        else:
            lrep = layout_deck.layout_check(pptx, res, deal.get("deal.name").value or "")
            m = ", ".join(f"{k} {v}" for k, v in res["methods"].items())
            lines.append(f"- 기준 레이아웃 디자인({layout_deck.layout_path().name}) {res['slides']}장 · 장 만든 방식: {m}")
            pr = deal.meta.get("palette_result")
            if pr:
                lines.append(f"- 색 지정: 주 색상 #{pr['primary']} · 강조 색상 #{pr['accent']}"
                             + "".join(f" — {n}" for n in pr.get("notes", [])))
            lines.append(f"- 글자 넘침·도형 겹침 {len(lrep['problems'])}건, 회사명 {len(lrep['brand_hits'])}건, "
                         f"원본 정보 {len(lrep['meta_hits'])}건")
            lines += [f"  - {x['slide']}쪽 {x['kind']}: {x.get('shape', '')}" for x in lrep["problems"][:15]]
            moved = [x for x in res.get("issues", []) if x.get("kind") == "값을 각주로 옮김"]
            if moved:
                lines.append(f"- 레이아웃에 자리가 없어 각주로 옮긴 값 {len(moved)}곳(확인 필요)")
    else:
        lines.append(f"- {res['reason']}")
    return lines, lrep


def review_memo(deal: Deal, rep: dict, status: dict) -> str:
    L = [f"# 검토 메모 — {deal.meta.get('name', '')}", "",
         f"- 주소: {deal.meta.get('address', '')}",
         f"- 생성: {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}",
         f"- 숫자 대조: {'통과' if rep['pass'] else '실패'} (값 {rep['values_checked']}개, 사라짐 {len(rep['lost'])}, "
         f"불일치 {len(rep['mismatch'])}, 출처 없는 숫자 {len(rep['unexplained'])})",
         f"- 출처 장부 원칙 위반: {len(deal.validate())}건", ""]
    bad = [("장표에서 사라진 값", rep["lost"]), ("장표·모델 불일치", rep["mismatch"]),
           ("출처 없는 숫자", rep["unexplained"])]
    if any(v for _, v in bad):
        L += ["## 숫자 대조 실패 내역", ""]
        for title, items in bad:
            for it in items[:20]:
                if "number" in it:
                    L.append(f"- {title}: {it['slide']}장 숫자 {it['number']} ({it['count']}개)")
                elif "expected" in it:
                    L.append(f"- {title}: {it['slide']}장 `{it['path']}` 기대값 {it['expected']}")
                else:
                    L.append(f"- {title}: {it['slide']}장 `{it['path']}` 장표 {it['slide_text']} / 모델 {it['model_text']}")
        L.append("")
    if status:
        L += ["## 자료 수집 결과", ""]
        for k, v in status.items():
            L.append(f"- {k}: {'성공' if v == 'ok' else v}")
        L.append("")
    miss = (deal.meta.get("model") or {}).get("missing_inputs") or []
    if miss:
        L += ["## 모델 가정 빈칸 (assumptions.yaml 에 넣으면 수지가 계산됩니다)", ""]
        spec = spec_for(deal)
        for n in miss:
            L.append(f"- `{n}`: {spec[n][2]} [{spec[n][1] or '-'}]")
        L.append("")
    ni = (deal.meta.get("model") or {}).get("not_included") or []
    if ni:
        spec = spec_for(deal)
        L += ["## 계산에서 뺀 선택 항목(값을 넣으면 반영됩니다)", ""]
        L += [f"- `{n}`: {spec[n][2]}" for n in ni] + [""]
    mnotes = (deal.meta.get("model") or {}).get("notes") or []
    if mnotes:
        L += ["## 모델 메모", ""] + [f"- {x}" for x in mnotes] + [""]
    rv = deal.needs_review()
    if rv:
        L += ["## 원문 대조가 필요한 값", ""]
        for p, f in rv:
            L.append(f"- `{p}` = {f.value} {f.unit or ''} (출처 {f.source_id}) {f.note or ''}")
        L.append("")
    if deal.review:
        L += ["## 수집·추정 단계 메모", ""]
        for r in deal.review:
            L.append(f"- `{r.get('path', '')}`: {r.get('reason', '')}")
        L.append("")
    blanks = [p for p, _ in deal.blanks() if not p.startswith("tables.")]
    L += [f"## 빈칸 {len(blanks)}개", ""] + [f"- `{p}`" for p in blanks] + [""]
    return "\n".join(L)


def keys_status() -> str:
    from .collect.http import load_dotenv
    load_dotenv()
    lines = ["필요한 키(환경변수 또는 .env 로만 설정, 채팅·코드·GitHub 에 적지 마세요):"]
    for env, desc in KEYS.items():
        lines.append(f"  {env:16s} {'설정됨' if os.environ.get(env) else '없음':4s}  {desc}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="imagent", description="공개자료 기반 IM 초안 자동 생성")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="수집→모델→엑셀→PPT→대조")
    r.add_argument("--deal", required=True, help="딜 폴더 (예: deals/seun641)")
    r.add_argument("--address")
    r.add_argument("--name")
    r.add_argument("--extra-address", action="append", default=None,
                   help="함께 개발하는 다른 필지의 지번 주소(여러 번 쓸 수 있음)")
    r.add_argument("--sector", choices=list(sectors.PROFILES) + list(sectors.ALIASES),
                   help="섹터 프로필 (python -m imagent sectors 로 목록 확인)")
    r.add_argument("--notice", help="정비계획 고시문 PDF 경로(있으면 계획 지표 후보를 읽음)")
    r.add_argument("--outline", help="다른 목차 YAML")
    r.add_argument("--offline", action="store_true", help="네트워크 없이 캐시만 사용")
    r.add_argument("--no-collect", action="store_true", help="수집 단계 건너뜀(가정·문서값만)")
    r.add_argument("--months", type=int, default=12, help="실거래 조회 개월 수")
    r.add_argument("--no-estimate", action="store_true", help="빈 가정값을 공개자료 추정값으로 채우지 않음")
    r.add_argument("--theme", choices=list(THEMES), default=None, help="디자인 테마(예전 디자인에만 적용)")
    r.add_argument("--design", choices=["layout", "classic"], default=None,
                   help="layout = 기준 레이아웃 19종(기본), classic = 예전 디자인")
    r.add_argument("--color", default=None, help="주 색상(#RRGGBB 또는 navy·green 같은 조합 이름). 기준 레이아웃 디자인에만 적용")
    r.add_argument("--accent-color", default=None, help="강조 색상(#RRGGBB). 비우면 조합의 강조 색")
    r.add_argument("--audience", choices=["full", "equity", "lender", "forward", "ic"], default=None,
                   help="읽는 사람별 장 순서(equity 출자자 · lender 대주 · ic 투자심의)")
    r.add_argument("--summary", action="store_true", help="IC 보고용 5~6장 요약본도 만들기(out/IM_IC요약.pptx)")
    r.add_argument("--lang", choices=["ko", "en"], default=None, help="en: 같은 숫자로 영문판도 만들기(out/IM_EN.pptx)")
    le = sub.add_parser("leasing", help="임대안내문 데이터셋 만들기(폴더 가져오기 또는 리서치사 웹 수집)")
    le.add_argument("--import", dest="imp", help="안내문 PDF·txt 폴더 → data/leasing/office_leasing_*.csv")
    le.add_argument("--crawl", help="리서치사 웹 수집 결과를 둘 폴더(data/leasing/sources.yaml 순서)")
    le.add_argument("--stats", action="store_true", help="권역별 임대료 중앙값 보기")
    i = sub.add_parser("init", help="딜 폴더와 입력 틀 만들기")
    i.add_argument("--deal", required=True)
    i.add_argument("--sector", default="dev_residential", choices=list(sectors.PROFILES) + list(sectors.ALIASES))
    c = sub.add_parser("check", help="PPT 숫자 대조만 다시")
    c.add_argument("--pptx", required=True)
    c.add_argument("--deal")
    c.add_argument("--xlsx")
    ed = sub.add_parser("edits", help="사람이 손본 PPT 를 생성본과 비교해 기록(human_edits.json)")
    ed.add_argument("folder")
    ed.add_argument("edited", help="사람이 고친 PPT 파일")
    vd = sub.add_parser("diff", help="두 IM PPT 비교(바뀐 숫자·문장)")
    vd.add_argument("old")
    vd.add_argument("new")
    co = sub.add_parser("cost", help="공사비 템플릿 보조(공사비지수 자동 갱신)")
    co.add_argument("--update-index", action="store_true", help="KOSIS 건설공사비지수 최근 달을 imagent/data/cost/index_auto.yaml 에 저장")
    rg = sub.add_parser("regen", help="엑셀(model.xlsx)에서 고친 가정으로 PPT 다시 만들기(공공 API 다시 안 부름)")
    rg.add_argument("deal", help="딜 폴더(deal.json 이 있는 곳)")
    rg.add_argument("--xlsx", required=True, help="가정을 고친 model.xlsx")
    rg.add_argument("--theme", choices=list(THEMES), default=None)
    rg.add_argument("--audience", choices=["full", "equity", "lender", "forward", "ic"], default=None)
    cm = sub.add_parser("compare", help="이미 만든 딜 폴더 여럿을 한 장으로 비교(IRR·평당가·Cap rate)")
    cm.add_argument("folders", nargs="+", help="딜 폴더(deal.json 이 있는 곳) 2개 이상")
    cm.add_argument("--out", default="out/딜비교.pptx")
    cm.add_argument("--name")
    cm.add_argument("--theme", choices=list(THEMES), default=None)
    sub.add_parser("keys", help="API 키 설정 상태")
    sv = sub.add_parser("serve", help="MCP 서버 실행(HTTP 또는 --stdio)")
    sv.add_argument("--stdio", action="store_true", help="Claude Desktop·Claude Code 로컬 연결용")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    sub.add_parser("sectors", help="트랙·섹터 목록과 준비 상태")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        res = run(Path(a.deal), a.address, a.name, a.sector, a.notice, a.offline, not a.no_collect,
                  a.outline, a.months, estimate=not a.no_estimate, theme=a.theme,
                  audience=a.audience, summary=a.summary, lang=a.lang, extra_addresses=a.extra_address,
                  design=a.design, color=a.color, accent_color=a.accent_color)
        return 0 if res["check"]["pass"] else 1
    if a.cmd == "regen":
        r = regen(Path(a.deal), Path(a.xlsx), theme=a.theme, audience=a.audience)
        print(f"엑셀에서 바뀐 가정 {len(r['changes'])}개 → {r['pptx']}")
        for c in r["changes"]:
            print(f"  {c['name']}: {c['old']} → {c['new']}")
        return 0 if r["check"]["pass"] else 1
    if a.cmd == "compare":
        from .render import compare as compare_mod
        r = compare_mod.build(a.folders, a.out, theme=a.theme, name=a.name)
        c = r["check"]
        print(f"{r['pptx']}: 숫자 대조 {'통과' if c['pass'] else '실패'} (값 {c['values_checked']}개, "
              f"사라짐 {len(c['lost'])}, 불일치 {len(c['mismatch'])}, 출처 없는 숫자 {len(c['unexplained'])})")
        return 0 if c["pass"] else 1
    if a.cmd == "init":
        f = Path(a.deal)
        f.mkdir(parents=True, exist_ok=True)
        for fname, body in (("assumptions.yaml", assumptions_template(a.sector)),
                            ("documents.yaml", documents_template())):
            if not (f / fname).exists():
                (f / fname).write_text(body, encoding="utf-8")
        print(f"만듦: {f}/assumptions.yaml, {f}/documents.yaml")
        return 0
    if a.cmd == "check":
        deal = Deal.load(a.deal) if a.deal else None
        rep = check(a.pptx, deal=deal, xlsx_path=a.xlsx)
        print(json.dumps({k: v for k, v in rep.items()}, ensure_ascii=False, indent=1))
        return 0 if rep["pass"] else 1
    if a.cmd == "sectors":
        print(sectors.table())
        return 0
    if a.cmd == "leasing":
        from .collect import leasing, leasing_web
        if a.imp:
            print(json.dumps(leasing_web.import_folder(Path(a.imp)), ensure_ascii=False, indent=1))
        if a.crawl:
            rep = leasing_web.crawl(Path(a.crawl))
            print(json.dumps({k: v for k, v in rep.items() if k != "notes"}, ensure_ascii=False, indent=1))
            print(f"검토용 시장 문장 {len(rep['notes'])}개 → {a.crawl}/crawl_report.json")
        if a.stats or not (a.imp or a.crawl):
            for z in leasing.all_zone_stats():
                print(f"  {z['zone']:4s} {z['n']:4d}개 건물  임대료 중앙값 {z['rent_ppy']}만원/평  관리비 {z['mgmt_ppy']}만원/평")
        return 0
    if a.cmd == "edits":
        ch = versions.record_edits(Path(a.folder), Path(a.edited))
        print(f"사람이 고친 곳 {len(ch)}개를 {Path(a.folder) / versions.EDITS} 에 기록")
        return 0
    if a.cmd == "diff":
        print(versions.changes_md(versions.diff(Path(a.old), Path(a.new)), "IM 버전 비교"))
        return 0
    if a.cmd == "cost":
        from .cost import costcalc
        from .collect.http import Client
        new = costcalc.refresh_index(Client(), months=24, save=a.update_index)
        ym, v = costcalc.index_value()
        print(f"공사비지수 최신 {ym} 비주거 {v} — 새로 더한 달: {', '.join(new) or '없음'}")
        return 0
    if a.cmd == "keys":
        print(keys_status())
        return 0
    if a.cmd == "serve":
        from .mcp_server import serve
        serve(stdio=a.stdio, host=a.host, port=a.port)
        return 0


if __name__ == "__main__":
    sys.exit(main())
