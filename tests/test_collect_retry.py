"""일시 장애 재시도와, 끝내 실패한 수집 항목의 검토 메모 표시."""
import pytest

from imagent.collect import apis, news, orchestrator
from imagent.collect.http import ApiError, Client, NetworkError
from imagent.deal import Deal

from test_news import RSS


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)


class FlakyClient:
    """처음 n번은 HTTP 503, 그 뒤는 정상."""
    def __init__(self, n, err=lambda: ApiError("HTTP 503: busy")):
        self.n, self.err, self.calls = n, err, 0

    def get(self, url, params, kind="json"):
        self.calls += 1
        if self.calls <= self.n:
            raise self.err()
        return RSS, "2026-12-25T00:00:00+0900"


def _deal():
    d = Deal()
    d.meta["name"] = "세운 6-4-1구역 PFV"
    return d


def test_news_retries_transient_error_then_succeeds():
    d, st, c = _deal(), {}, FlakyClient(1)
    news.collect(d, c, st)
    assert st["news"].startswith("ok") and c.calls == 2
    assert not [r for r in d.review if r["path"] == "collect.news"]


def test_news_failure_after_retries_is_written_to_review():
    d, st, c = _deal(), {}, FlakyClient(99)
    news.collect(d, c, st)
    assert st["news"].startswith("뉴스 검색 실패") and c.calls == 3        # 처음 + 다시 2번
    orchestrator.flag_failures(d, st)
    memo = [r for r in d.review if r["path"] == "collect.news"]
    assert len(memo) == 1 and "최근 뉴스" in memo[0]["reason"] and "다시 실행" in memo[0]["reason"]
    orchestrator.flag_failures(d, st)                                       # 두 번 불러도 한 줄
    assert len([r for r in d.review if r["path"] == "collect.news"]) == 1


def test_news_partial_failure_is_noted():
    class Partial:
        def get(self, url, params, kind="json"):
            if "가나건설" in params["q"]:
                raise ApiError("HTTP 400: bad")                              # 일시 장애가 아니라 다시 안 부름
            return RSS, "2026-12-25T00:00:00+0900"
    from imagent.facts import Fact, Source
    d, st = _deal(), {}
    d.add_source(Source(id="U", title="u", method="human"))
    d.set("parties.contractor", Fact("가나건설", None, "U", None, "human"))
    news.collect(d, Partial(), st)
    assert st["news"].startswith("ok")
    memo = [r for r in d.review if r["path"] == "collect.news"]
    assert len(memo) == 1 and "가나건설" in memo[0]["reason"]


def test_transient_covers_rate_limit():
    assert apis.transient(ApiError("HTTP 429: too many"))
    assert apis.transient(ApiError("HTTP 503: busy"))
    assert not apis.transient(ApiError("HTTP 404: none"))


class Resp:
    def __init__(self, code, text="<rss/>"):
        self.status_code, self.text, self.content = code, text, text.encode()

    def json(self):
        return {}


class Session:
    def __init__(self, codes):
        self.codes, self.calls, self.headers = list(codes), [], {}

    def get(self, url, params=None, timeout=None, headers=None):
        self.calls.append(url)
        return Resp(self.codes.pop(0) if self.codes else 200)


def test_client_retries_http_503_and_stops_retrying_a_down_host():
    c = Client(sleep=lambda s: None)
    c.session = Session([503, 200])
    data, _ = c.get("https://news.example/rss", {}, kind="xml")
    assert data == "<rss/>" and len(c.session.calls) == 2
    c.session = Session([503, 503, 503, 503])
    with pytest.raises(ApiError):
        c.get("https://down.example/a", {}, kind="xml")
    assert len(c.session.calls) == 3 and "down.example" in c.down_hosts
    c.session.calls.clear()
    with pytest.raises(ApiError):                                           # 같은 곳은 이번 실행에서 한 번만
        c.get("https://down.example/b", {}, kind="xml")
    assert len(c.session.calls) == 1


def test_client_does_not_retry_client_errors():
    c = Client(sleep=lambda s: None)
    c.session = Session([404])
    with pytest.raises(ApiError):
        c.get("https://x.example/a", {}, kind="xml")
    assert len(c.session.calls) == 1 and not c.down_hosts


def test_failed_classification():
    f = orchestrator.failed
    assert f("뉴스 검색 실패(D타워: ApiError)")
    assert f("[연결 실패] https://x 연결 실패: timeout")
    assert f("HTTP 503: busy")
    assert f("보관본(2026-12-20) 사용: HTTP 500")
    assert f("브이월드 대체(ReadTimeout: x)")
    assert not f("ok(5건)")
    assert not f("관련 기사 없음")
    assert not f("검색어 없음(사업명·참여사·임차인)")
    assert not f("환경변수 JUSO_KEY 가 없습니다 (도로명주소 검색 API(선택, 없으면 카카오로 대신))")
    assert not f("KAKAO_REST_KEY 없음(항공사진 외에는 사진 자리로 표시)")
    assert not f("사진 못 찾음(0/3)")


def test_flag_failures_wording_and_skip_existing_note():
    d = Deal()
    d.review.append({"path": "site.land", "kind": "수집", "reason": "토지특성: HTTP 502: gateway"})
    st = {"land": "HTTP 502: gateway", "building": "보관본(2026-12-20) 사용: HTTP 500", "news": "관련 기사 없음",
          "photos": "ok(3)", "dart_tenants": "DART 연결 실패"}
    orchestrator.flag_failures(d, st)
    paths = {r["path"]: r["reason"] for r in d.review}
    assert "collect.land" not in paths                                       # 같은 오류 메모가 이미 있음
    assert "대체 자료" in paths["collect.building"] and "건축물대장" in paths["collect.building"]
    assert "collect.news" not in paths and "collect.photos" not in paths
    assert paths["collect.dart_tenants"].startswith("임차인 재무")
