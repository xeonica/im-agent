"""공공 API 호출 공통부 — 인증키(환경변수), 캐시, 오류 구분.

인증키는 환경변수로만 넣는다(코드·딜 파일·GitHub·채팅에 적지 않는다).
로컬에서는 저장소 맨 위 `.env` 파일(깃에 올라가지 않음)에 `이름=값` 으로 적어 두면 읽는다.
배포(Vercel)에서는 프로젝트 Settings → Environment Variables 에 같은 이름으로 넣는다.
이름 목록은 KEYS, 설명은 .env.example 참고.

캐시 파일·오류 메시지에는 키가 남지 않게 가린다(Client.get 의 secrets, _mask).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

KEYS = {
    "VWORLD_KEY": "브이월드 — 토지이용계획·지적도·공시지가·좌표·위치도",
    "VWORLD_DOMAIN": "브이월드 키에 등록한 서비스 URL(배포 주소 또는 http://localhost)",
    "DATA_GO_KR_KEY": "공공데이터포털 일반 인증키(Decoding) — 건축물대장·실거래가",
    "KAKAO_REST_KEY": "카카오 REST API 키 — 주소 → 법정동코드·지번·좌표",
    "JUSO_KEY": "도로명주소 검색 API(선택, 없으면 카카오로 대신)",
    "REB_KEY": "한국부동산원 R-ONE — 임대동향 통계",
    "SEOUL_DATA_KEY": "서울 열린데이터광장 인증키",
    "BOK_ECOS_KEY": "한국은행 ECOS — 기준금리·국고채·회사채·CD",
    "KOSIS_KEY": "국가통계포털 KOSIS 공유서비스 인증키",
    "SGIS_CONSUMER_KEY": "통계지리정보 SGIS 서비스 ID — 행정동 인구·가구·사업체",
    "SGIS_CONSUMER_SECRET": "통계지리정보 SGIS 보안키",
    "DART_KEY": "금융감독원 OpenDART — 시공사·시행사 재무",
}
# 키가 아니라 설정값이라 상태 표시에서 값 일부를 보여도 되는 이름
NOT_SECRET = {"VWORLD_DOMAIN"}

_ENV_LOADED = False


def load_dotenv(path: str | Path | None = None) -> list[str]:
    """`.env`(이름=값) 를 읽어 아직 없는 환경변수만 채운다. 값은 출력하지 않는다. 읽은 이름 목록을 돌려준다."""
    global _ENV_LOADED
    p = Path(path) if path else Path(os.environ.get("IMAGENT_DOTENV") or Path(__file__).resolve().parents[2] / ".env")
    _ENV_LOADED = True
    if os.environ.get("IMAGENT_NO_DOTENV") or not p.exists():
        return []
    names = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip().removeprefix("export ").strip(), v.strip().strip('"').strip("'")
        if k and v and not os.environ.get(k):
            os.environ[k] = v
            names.append(k)
    return names


class CollectError(Exception):
    kind = "오류"


class MissingKey(CollectError):
    kind = "키 없음"

    def __init__(self, env):
        self.env = env
        super().__init__(f"환경변수 {env} 가 없습니다 ({KEYS.get(env, '')})")


class NetworkError(CollectError):
    kind = "연결 실패"


class ApiError(CollectError):
    kind = "API 오류"


def key(env: str) -> str:
    if not _ENV_LOADED:
        load_dotenv()
    v = os.environ.get(env, "").strip()
    if not v:
        raise MissingKey(env)
    return v


RETRY_HTTP = (408, 429, 500, 502, 503, 504)     # 일시 장애로 보고 다시 부르는 HTTP 상태


class Client:
    def __init__(self, cache_dir: str | Path | None = None, offline: bool = False, timeout: int = 20,
                 sleep=None):
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.offline = offline
        self.timeout = timeout
        self.sleep = sleep or time.sleep
        self.down_hosts: set[str] = set()   # 다시 불러도 계속 일시 장애였던 곳 — 이번 실행에서는 한 번만 부름(시간 한도 보호)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "imagent/0.1 (public-data IM drafting)"

    def _cache_path(self, url, params):
        if not self.cache_dir:
            return None
        safe = {k: v for k, v in params.items() if k.lower() not in SECRET_PARAMS}
        h = hashlib.sha1((url + json.dumps(safe, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()[:16]
        return self.cache_dir / f"{h}.json"

    def get(self, url: str, params: dict, kind: str = "json", retries: int = 2,
            headers: dict | None = None, secrets: tuple = ()):
        """kind: json | xml | bytes. 캐시에 있으면 캐시를 쓴다. 반환: (data, retrieved_at).
        headers: 인증 헤더(캐시 키·파일에 들어가지 않음). secrets: URL 경로에 들어간 키 — 캐시·오류에서 가린다."""
        secrets = tuple(x for x in secrets if x) + tuple(
            str(v) for k, v in params.items() if k.lower() in SECRET_PARAMS and v)
        shown = _mask(url, secrets)
        cp = self._cache_path(shown, params)
        if cp and cp.exists():
            c = json.loads(cp.read_text(encoding="utf-8"))
            data = c["data"]
            if kind == "bytes":
                data = bytes.fromhex(data)
            return data, c["retrieved_at"]
        if self.offline:
            raise NetworkError(f"오프라인 모드이고 캐시가 없습니다: {shown}")
        last = None
        host = urlparse(url).netloc
        tries = 1 if host in self.down_hosts else retries + 1
        for attempt in range(tries):
            try:
                r = self.session.get(url, params=params, timeout=self.timeout, headers=headers or None)
                if r.status_code in RETRY_HTTP and attempt < tries - 1:
                    self.sleep(1.5 * (attempt + 1))
                    continue
                if r.status_code >= 400:
                    if r.status_code in RETRY_HTTP and tries > 1:
                        self.down_hosts.add(host)
                    raise ApiError(f"HTTP {r.status_code}: {_mask(r.text[:200], secrets)}")
                if kind == "json":
                    data = r.json()
                elif kind == "xml":
                    data = r.text
                else:
                    data = r.content
                break
            except requests.RequestException as e:
                last = _mask(str(e), secrets)
                if attempt < tries - 1:
                    self.sleep(1.5 * (attempt + 1))
        else:
            if tries > 1:
                self.down_hosts.add(host)
            raise NetworkError(f"{shown} 연결 실패: {last}")
        ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        failed = kind == "json" and isinstance(data, dict) and bool(
            data.get("err") or data.get("error") or str(data.get("errCd", "0")) not in ("0", ""))   # SGIS 는 errCd
        if cp and not failed:           # 오류 응답은 캐시하지 않음(키만 바꿔 다시 부를 때 옛 오류가 나오지 않게)
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(json.dumps({"url": shown, "retrieved_at": ts,
                                      "data": data.hex() if kind == "bytes" else data},
                                     ensure_ascii=False), encoding="utf-8")
        return data, ts


SECRET_PARAMS = {"servicekey", "key", "confmkey", "apikey", "crtfc_key", "consumer_key",
                 "consumer_secret", "accesstoken", "authorization"}


def _mask(text: str, secrets) -> str:
    for x in secrets:
        if x and len(str(x)) >= 6:
            text = text.replace(str(x), "***")
    return text


def xml_items(xml_text: str) -> list[dict]:
    """공공데이터포털 XML 응답 → item dict 목록. resultCode 가 정상이 아니면 ApiError."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml_text)
    code = root.findtext(".//resultCode")
    if code not in (None, "00", "000", "0"):
        raise ApiError(f"resultCode={code} {root.findtext('.//resultMsg')}")
    return [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]


def to_num(s):
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return s
    t = str(s).replace(",", "").strip()
    if t in ("", "-"):
        return None
    try:
        f = float(t)
        return int(f) if f.is_integer() and "." not in t else f
    except ValueError:
        return None
