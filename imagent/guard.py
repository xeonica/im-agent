"""3차원 규모검토 화면이 부르는 주소(/massing/site·feasibility·region·project)의 요청 한도.

이 주소들은 서버에서 공공 API 를 부르거나 사업수지·IM 을 계산한다. 토큰 없이 연 서버(IMAGENT_ALLOW_NO_TOKEN=1)에서는
누구나 부를 수 있으므로, 남의 사이트에서 부르는 것을 막고 횟수·동시 실행·본문 크기를 제한한다.
기록은 서버 인스턴스의 메모리에만 있다(인스턴스가 여럿이면 저마다 따로 센다) — 요금·API 한도를 지키는 1차 방어다.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import OrderedDict, deque
from urllib.parse import urlsplit

from .collect.http import CollectError

log = logging.getLogger("imagent")
MAX_BODY = 64 * 1024
WINDOW_S = 600


class Refused(Exception):
    """요청을 받지 않은 이유. status 와 사용자에게 보일 문장을 갖는다."""

    def __init__(self, status: int, text: str, retry_s: int | None = None):
        super().__init__(text)
        self.status, self.text, self.retry_s = status, text, retry_s


class Gate:
    """주소 하나의 한도: 10분에 이용자마다 per_client 번·모두 합쳐 total 번, 동시에 parallel 개."""

    def __init__(self, per_client: int, total: int, parallel: int, clock=time.monotonic):
        self.per_client, self.total, self.parallel, self.clock = per_client, total, parallel, clock
        self.hits: deque = deque()            # (시각, 이용자). total 개를 넘지 않는다
        self.running = 0
        self.lock = threading.Lock()

    def enter(self, client: str):
        with self.lock:
            now = self.clock()
            while self.hits and now - self.hits[0][0] >= WINDOW_S:
                self.hits.popleft()
            mine = [t for t, c in self.hits if c == client]
            if len(mine) >= self.per_client or len(self.hits) >= self.total:
                first = mine[0] if len(mine) >= self.per_client else self.hits[0][0]
                raise Refused(429, "잠시 동안 너무 많이 불렀습니다. 몇 분 뒤에 다시 눌러 주세요", int(WINDOW_S - (now - first)) + 1)
            if self.running >= self.parallel:
                raise Refused(429, "다른 계산이 돌고 있습니다. 잠시 뒤에 다시 눌러 주세요", 10)
            self.hits.append((now, client))
            self.running += 1

    def leave(self):
        with self.lock:
            self.running -= 1


class Recent:
    """방금 조회한 결과를 잠깐 기억한다. 같은 주소를 거듭 눌러도 공공 API 를 다시 부르지 않는다."""

    def __init__(self, size: int = 32, ttl_s: float = WINDOW_S, clock=time.monotonic):
        self.size, self.ttl_s, self.clock, self.d, self.lock = size, ttl_s, clock, OrderedDict(), threading.Lock()

    def get(self, key):
        with self.lock:
            t, v = self.d.get(key, (None, None))
            return v if t is not None and self.clock() - t < self.ttl_s else None

    def put(self, key, value):
        with self.lock:
            self.d[key] = (self.clock(), value)
            self.d.move_to_end(key)
            while len(self.d) > self.size:
                self.d.popitem(last=False)


def client_of(request) -> str:
    """이용자 구분값. Vercel 은 x-real-ip 를 직접 채운다(손님이 보낸 값은 덮어쓴다)."""
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")


def check_origin(request):
    """토큰 없이 연 서버에서는 같은 사이트의 화면에서 온 요청만 받는다. 토큰이 있으면 BearerAuth 가 이미 확인했다."""
    if os.environ.get("IMAGENT_TOKEN"):
        return
    site, origin = request.headers.get("sec-fetch-site"), request.headers.get("origin")
    same = site == "same-origin" if site else bool(origin) and urlsplit(origin).netloc == request.headers.get("host")
    if not same:
        raise Refused(403, "규모검토 화면에서만 쓸 수 있는 주소입니다")


async def read_json(request, limit: int = MAX_BODY) -> dict:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            raise Refused(413, "보낸 내용이 너무 깁니다")
    try:
        out = json.loads(body)
    except ValueError:
        out = None
    if not isinstance(out, dict):
        raise Refused(400, "JSON 본문이 필요합니다")
    return out


async def run(gate: Gate, request, work):
    """work() 를 다른 스레드에서 한도 안에서 돌린다."""
    from anyio import to_thread
    gate.enter(client_of(request))

    started = []

    def job():                    # 손님이 연결을 끊어도 계산은 끝까지 돌므로, 자리는 계산이 끝날 때 내준다
        started.append(1)
        try:
            return work()
        finally:
            gate.leave()
    try:
        return await to_thread.run_sync(job)
    finally:
        if not started:           # 스레드를 얻기 전에 요청이 취소된 경우
            gate.leave()


def guarded(handler):
    """라우트 감싸개: 거절·입력 오류·예상 못 한 오류를 모두 짧은 한국어 문장으로 돌려준다."""
    from functools import wraps

    from starlette.responses import PlainTextResponse

    @wraps(handler)
    async def route(request):
        try:
            check_origin(request)
            return await handler(request)
        except Refused as e:
            return PlainTextResponse(e.text, status_code=e.status, headers={"Retry-After": str(e.retry_s)} if e.retry_s else None)
        except (SystemExit, ValueError, CollectError) as e:
            return PlainTextResponse(str(e), status_code=422)
        except Exception:  # 화면에는 짧게, 자세한 내용은 서버 기록에
            log.exception("%s 실패", request.url.path)
            return PlainTextResponse("서버에서 계산하다 오류가 났습니다. 잠시 뒤에 다시 해 보고, 계속되면 값을 직접 넣어 주세요", status_code=500)
    return route
