"""전국 시·군 조례 읽기: 가상 조례 문장으로만 시험한다(네트워크 없음)."""
import pytest

from imagent import mcp_server
from imagent.collect import region_rules as rr
from imagent.collect.http import NetworkError

PLAN = """제65조(다른 조문) 제2종일반주거지역 : 1퍼센트
제66조(용도지역 안에서의 건폐율) ① 다음 각 호와 같다. <개정 2020. 1. 1.> 1. 제1종 전용주거지역: 50퍼센트 이하 2. 제2종일반주거지역 : 100분의 60
3. 준주거지역 : 70퍼센트 4. 일반상업지역 : 80퍼센트(다만, 공동주택이 복합된 건축물은 70퍼센트 이하) 5. 준공업지역：70퍼센트 이하(공장 외의 용도가 포함된 필지는 60퍼센트 이하)
제67조(용도지역안에서의 용적률) ① 다음 각 호와 같다. 1. 제1종 전용주거지역: 100퍼센트 2. 제2종일반주거지역 : 일반건축은 250퍼센트 이하(다만, 공동주택은 230퍼센트 이하, 정비사업은 250퍼센트 이하) <개정 2021. 3. 3.>
3. 준주거지역 : 450퍼센트(단, 지구단위계획: 500퍼센트) 4. 일반상업지역 : 1천300퍼센트 5. 준공업 지역 : 450퍼센트 ② 제1항에도 불구하고 상업지역에서 주거복합건축물은 별표 9에 따른다. ③ 자연공원은 100퍼센트로 한다.
제68조(그 밖의 용적률) 준주거지역 : 1퍼센트 부칙 제2조(용도지역안에서의 용적률에 관한 적용례) 생략"""


class Fake:
    def __init__(self, pages, drop=()):
        self.pages, self.drop, self.calls = pages, drop, []

    def get(self, url, params, kind="json", retries=2, **_):
        from urllib.parse import unquote
        u = unquote(url)
        self.calls.append(u)
        if any(d in u for d in self.drop):
            raise NetworkError("끊김")
        body = next((v for k, v in self.pages.items() if k in u), "<p>해당 한글주소명을 찾을 수 없습니다.</p>")
        return body.encode(), "t"


def page(title, seq):
    return f'<input type="hidden" id="ordinSeq" value="{seq}" /><button>{title} [시행 2026. 1. 2.] [가상 제1호]</button>'


PAGES = {"가상시도시계획조례": page("가상시 도시계획 조례", 111), "ordinSeq=111": f"<div>{PLAN}</div>", "가상시건축조례": page("가상시 건축 조례", 222)}
ADDR = "경기도 가상시 가상동 1"


@pytest.mark.parametrize("addr,key", [("경기 성남시 분당구 1", "경기도 성남시"), ("부산광역시 기장군 가상리 1", "부산광역시 기장군"), ("강원도 강릉시 1", "강원특별자치도 강릉시"),
                                      ("세종특별자치시 1", "세종특별자치시"), ("서울 중구 1", "서울특별시 중구"), ("충남 태안군 1", "충청남도 태안군"), ("어딘가", None), ("경기도 분당구 1", None)])
def test_region_of(addr, key):
    assert (rr.region_of(addr) or {}).get("key") == key


def test_parse_reads_general_and_home_limits():
    r = rr.parse(rr._text(PLAN))
    far, bcr = r["far"]["zones"], r["bcr"]["zones"]
    assert r["far"]["article"] == "제67조" and r["bcr"]["article"] == "제66조"
    assert (far["제2종일반주거지역"]["general"], far["제2종일반주거지역"]["home"]) == (250, 230)
    assert far["준주거지역"]["general"] == 450                       # 지구단위계획 안의 높은 값은 쓰지 않는다
    assert far["일반상업지역"]["general"] == 1300 and bcr["제2종일반주거지역"]["general"] == 60
    assert (bcr["준공업지역"]["general"], bcr["준공업지역"]["home"]) == (60, 60)   # 용도와 무관한 조건이면 모두 낮은 값
    assert "시행령 상한" in far["준공업지역"]["note"]                 # 시행령보다 큰 값은 표시
    assert len(r["far"]["extra"]) == 1


def test_research_keeps_source_and_separates_missing_from_dropped():
    r = rr.research(ADDR, Fake(PAGES, drop=("주차장",)), "2026-01-05")
    assert r["plan"]["title"] == "가상시 도시계획 조례" and r["plan"]["effective"] == "2026-01-02" and r["checked"] == "2026-01-05" and r["confirmed"] is None
    assert [x["kind"] for x in r["links"]] == ["plan", "building"]
    assert r["problems"] == [{"kind": "parking", "name": "주차장 조례", "retry": True, "why": "연결이 끊겨 찾지 못함. 다시 시도해 주세요"}]
    r = rr.research("경기도 없는시 1", Fake({}), "2026-01-05")
    assert r["plan"] is None and not any(p["retry"] for p in r["problems"])


def test_items_fall_back_to_national_cap_and_split_home(tmp_path):
    s = rr.status(ADDR, ["제2종일반주거지역"], tmp_path)
    assert not s["ready"] and [i["effect"] for i in s["items"]] == [{"bcr_max_pct": 60}, {"far_max_pct": 250}]
    rr.save(rr.research(ADDR, Fake(PAGES), "2026-01-05"), tmp_path)
    s = rr.status(ADDR, ["제2종일반주거지역"], tmp_path)
    far = {i["id"].rsplit("-", 1)[1]: i for i in s["items"] if "-far-" in i["id"]}
    assert s["ready"] and far["home"]["effect"]["far_max_pct"] == 230 and far["general"]["effect"]["far_max_pct"] == 250
    assert far["home"]["confidence"] == "unconfirmed" and "housing" in far["home"]["assets"]
    rr.confirm("경기도 가상시", tmp_path, "2026-01-06")
    assert rr.status(ADDR, ["제2종일반주거지역"], tmp_path)["items"][0]["confidence"] == "law"
    assert any(i["id"].startswith("region-mix") for i in rr.status(ADDR, ["일반상업지역"], tmp_path)["items"])


def test_failed_research_does_not_erase_saved_rule(tmp_path, monkeypatch):
    monkeypatch.setattr(mcp_server, "WORK", tmp_path)
    monkeypatch.setattr(mcp_server, "Client", lambda **_: Fake(PAGES))
    assert not mcp_server.massing_region(ADDR, ["준주거지역"], "status")["ready"]      # 진행 전에는 조사하지 않는다
    assert mcp_server.massing_region(ADDR, ["준주거지역"], "research")["ready"]
    monkeypatch.setattr(mcp_server, "Client", lambda **_: Fake({}, drop=("law",)))
    r = mcp_server.massing_region(ADDR, ["준주거지역"], "research")
    assert r["ready"] and r["problems"][0]["retry"]
    with pytest.raises(ValueError):
        mcp_server.massing_region("서울 중구 1", [], "research")
    assert "/massing/region" not in mcp_server.OPEN_PATHS


def test_gu_ordinance_merged_name_and_pending_version():
    pages = {"전남광주통합특별시도시계획조례": page("전남광주통합특별시 도시계획 조례", 111), "ordinSeq=111": PAGES["ordinSeq=111"],
             "광주광역시가상구주차장조례": page("광주광역시 가상구 주차장 조례", 5)}
    r = rr.research("광주광역시 가상구 가상동 1", Fake(pages), "2026-01-01")
    assert r["plan"]["title"].startswith("전남광주") and r["plan"]["pending"]          # 2026-01-02 시행이라 아직 시행 전
    assert [x["title"] for x in r["links"] if x["kind"] == "parking"] == ["광주광역시 가상구 주차장 조례"]
    assert "시행되는 개정본" in rr.items(r, r, ["준주거지역"])[0]["effect"]["note"]
