"""리서치 회사 웹페이지에서 임대안내문·마켓 리포트(PDF)를 모아 오는 수집기.

- 출처 목록: data/leasing/sources.yaml (rank 1 = 리서치 회사, 사용자 규칙 2026-12-17에 따라 최우선).
- 지키는 것: robots.txt 확인, 요청 사이 간격(기본 3초), 같은 사이트 안의 링크만, 일반 User-Agent, 캐시.
- 로그인·결제·약관 동의가 필요한 페이지, 다운로드에 개인정보 입력을 요구하는 페이지는 건너뛴다.
- 받은 PDF → pdftotext → leasing.build_dataset(건물별 임대 조건) + market_notes(권역 공실률·임대료 문장, 사람 검토용).
- 이 작업 환경(클라우드)은 프록시가 리서치사 사이트를 막아 둬서, 사용자 컴퓨터에서 실행하는 걸 전제로 한다.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import yaml

from . import leasing

UA = "im-agent-research-crawler/0.1"
SOURCES = leasing.DATA_DIR / "sources.yaml"
_BLOCK_WORDS = ("login", "signin", "sign-in", "register", "subscribe", "checkout", "회원가입", "로그인")


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href, self._text = None, []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


def links_of(html: str, base: str) -> list[tuple[str, str]]:
    p = _Links()
    p.feed(html)
    return [(urllib.parse.urljoin(base, h), t) for h, t in p.links if h and not h.startswith(("javascript:", "mailto:", "tel:", "#"))]


@dataclass
class Fetcher:
    """HTTP 가져오기(캐시·간격·robots). 테스트에서는 get 을 바꿔 끼운다."""
    cache_dir: Path
    delay: float = 3.0
    timeout: float = 30.0
    _last: float = 0.0
    _robots: dict = field(default_factory=dict)

    def allowed(self, url: str) -> bool:
        u = urllib.parse.urlparse(url)
        root = f"{u.scheme}://{u.netloc}"
        if root not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                body = self.get(root + "/robots.txt", use_robots=False).decode("utf-8", "ignore")
                rp.parse(body.splitlines())
            except urllib.error.HTTPError as e:
                rp = None if e.code in (404, 410) else False   # 없으면 허용, 401·403·5xx 면 막힌 것으로
            except Exception:
                rp = False                                     # 확인 못 하면 수집하지 않음
            self._robots[root] = rp
        rp = self._robots[root]
        if rp is False:
            return False
        return True if rp is None else rp.can_fetch(UA, url)

    def get(self, url: str, use_robots: bool = True) -> bytes:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        key = self.cache_dir / hashlib.sha1(url.encode()).hexdigest()
        if key.exists():
            return key.read_bytes()
        if use_robots and not self.allowed(url):
            raise PermissionError(f"robots.txt 가 막음: {url}")
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            body = r.read()
        self._last = time.time()
        key.write_bytes(body)
        return body


def load_sources(path: Path = SOURCES) -> list[dict]:
    d = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return sorted([s for s in d.get("sources", []) if s.get("enabled", True)], key=lambda s: s.get("rank", 9))


def find_documents(src: dict, html: str) -> list[dict]:
    """목록 페이지에서 PDF·리포트 상세 링크를 고른다(같은 사이트만, 로그인·구독 링크 제외)."""
    base_host = urllib.parse.urlparse(src["url"]).netloc
    pat = re.compile(src.get("link_pattern") or r"\.pdf($|\?)", re.I)
    kw = re.compile(src.get("title_pattern") or r"오피스|Office|임대|Leasing|Market|마켓|리포트|Report|Figures", re.I)
    out, seen = [], set()
    for url, text in links_of(html, src["url"]):
        host = urllib.parse.urlparse(url).netloc
        allowed_hosts = {base_host, *src.get("extra_hosts", [])}
        if host not in allowed_hosts or url in seen:
            continue
        low = url.lower()
        if any(w in low or w in text.lower() for w in _BLOCK_WORDS):
            continue
        dlp = src.get("download_pattern")
        if pat.search(url) or (dlp and re.search(dlp, url, re.I)) or (kw.search(text) and src.get("follow_detail")):
            seen.add(url)
            dl = src.get("download_pattern")
            is_pdf = bool(re.search(r"\.pdf($|\?)", url, re.I) or (dl and re.search(dl, url, re.I)))
            out.append({"url": url, "title": text[:120], "pdf": is_pdf})
    return out[: src.get("max_docs", 20)]


OCR_MIN_CHARS = 200          # 글자층에서 이보다 적게 나오면 그림 PDF로 보고 OCR
OCR_MAX_PAGES = 120


def find_nav(src: dict, html: str) -> str | None:
    """첫 화면에서 글자가 nav_text 와 같은(공백 무시) 같은 사이트 링크 하나를 찾는다."""
    want = "".join(str(src["nav_text"]).split())
    base_host = urllib.parse.urlparse(src["url"]).netloc
    for url, text in links_of(html, src["url"]):
        if urllib.parse.urlparse(url).netloc != base_host:
            continue
        if want and want in "".join(text.split()) and not any(w in url.lower() for w in _BLOCK_WORDS):
            return url
    return None


def pdf_to_text(pdf: Path, out_txt: Path, ocr: bool = True) -> bool:
    """PDF → 텍스트. 글자층이 없으면(그림 PDF) tesseract 로 쪽마다 읽는다(한국어+영어).
    OCR로 읽은 파일은 첫 줄에 '[OCR]' 표시를 남겨 사람이 검토할 때 알 수 있게 한다."""
    ok = False
    if shutil.which("pdftotext"):
        r = subprocess.run(["pdftotext", "-layout", str(pdf), str(out_txt)], capture_output=True, timeout=120)
        ok = r.returncode == 0 and out_txt.exists()
    text = out_txt.read_text(encoding="utf-8", errors="ignore") if ok else ""
    if len("".join(text.split())) >= OCR_MIN_CHARS or not ocr:
        return ok
    o = ocr_pdf(pdf)
    if o is None:
        return ok
    out_txt.write_text("[OCR] 그림 PDF를 글자 인식으로 읽음 — 숫자 확인 필요\n" + o, encoding="utf-8")
    return True


def ocr_available() -> bool:
    return bool(shutil.which("tesseract") and shutil.which("pdftoppm"))


def ocr_pdf(pdf: Path, lang: str = "kor+eng", dpi: int = 200, max_pages: int = OCR_MAX_PAGES) -> str | None:
    """쪽마다 그림으로 바꿔 tesseract(--psm 6, 표 배치 유지)로 읽는다. 도구가 없으면 None."""
    if not ocr_available():
        return None
    import tempfile
    pages = []
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(["pdftoppm", "-r", str(dpi), "-l", str(max_pages), "-png", str(pdf), f"{td}/p"],
                       capture_output=True, timeout=1800)
        for img in sorted(Path(td).glob("p-*.png"), key=lambda x: int(x.stem.split("-")[-1])):
            r = subprocess.run(["tesseract", str(img), "-", "-l", lang, "--psm", "6"],
                               capture_output=True, timeout=300)
            pages.append(r.stdout.decode("utf-8", "ignore"))
    return "\f".join(pages)


_MARKET = re.compile(r"(CBD|GBD|YBD|BBD|도심|강남|여의도|분당|판교|서울|수도권|물류|호텔|데이터센터|Seoul|logistics|hotel|data cent(?:re|er))[^\n]{0,80}?(공실률|임대료|실질임대료|명목임대료|NOC|[Cc]ap\.? ?[Rr]ate|Cap|캡레이트|자본환원율|수익률)[^\n]{0,60}?(\d+(?:\.\d+)?)\s*(%|원|만원)")


_PERIOD = [re.compile(r"(20\d\d)\s*년\s*([1-4])\s*분기"), re.compile(r"\b([1-4])Q\s*'?(?:20)?(\d\d)\b"),
           re.compile(r"\bQ([1-4])\s*(20\d\d)\b")]
_ZONE_KO = {"CBD": "CBD", "도심": "CBD", "GBD": "GBD", "강남": "GBD", "YBD": "YBD", "여의도": "YBD", "BBD": "BBD", "분당": "BBD"}
_VAC = re.compile(r"(CBD|GBD|YBD|BBD|도심|강남|여의도|분당)(?:권역)?[^\n%]{0,40}?공실률[^\n%\d]{0,20}(\d{1,2}(?:\.\d)?)\s*%")


def report_period(text: str):
    """리포트 기간(가장 먼저 나오는 '2026년 3분기' / '3Q26' / 'Q3 2026') → ('2026-09', '2026년 3분기')."""
    best = None
    for i, pat in enumerate(_PERIOD):
        m = pat.search(text[:5000])
        if not m:
            continue
        if i == 0:
            y, q = int(m.group(1)), int(m.group(2))
        elif i == 1:
            q, y = int(m.group(1)), 2000 + int(m.group(2))
        else:
            q, y = int(m.group(1)), int(m.group(2))
        if best is None or m.start() < best[0]:
            best = (m.start(), y, q)
    if not best:
        return None
    _, y, q = best
    return f"{y}-{q * 3:02d}", f"{y}년 {q}분기"


def vacancy_from_text(text: str) -> dict:
    """리포트 문장에서 권역별 공실률(첫 값)을 뽑는다. 권역 2개 이상일 때만 의미 있는 값으로 본다."""
    out = {}
    for m in _VAC.finditer(leasing.scrub(text)):
        z = _ZONE_KO[m.group(1)]
        v = float(m.group(2))
        if z not in out and 0 <= v < 50:
            out[z] = v
    return out


def update_vacancy(text: str, src: dict, doc: str, log=print) -> bool:
    """리서치사 리포트에서 분기·권역별 공실률을 찾으면 자동 최신화 목록에 더한다(사람 확인 전 표시)."""
    from ..estimate import estimator
    per = report_period(text)
    vac = vacancy_from_text(text)
    if not per or len(vac) < 2:
        return False
    as_of, label = per
    sid = re.sub(r"\W+", "_", f"AUTO_{src['id']}_{as_of}").upper()
    ok = estimator.add_vacancy_observation(sid, f"{src['name']} {label} 리포트({doc}) — 권역별 공실률 자동 추출", as_of,
                                           label, vac, src["name"], src.get("url"))
    if ok:
        log(f"  [{src['id']}] 공실률 {label} {vac} → 자동 최신화 목록에 추가")
    return ok


def market_notes(text: str, source: str) -> list[dict]:
    """리포트 문장에서 권역·지표·숫자를 뽑아 사람이 검토할 목록으로(자동 반영하지 않음)."""
    text = leasing.scrub(text)
    out = []
    for m in _MARKET.finditer(text):
        out.append({"source": source, "zone": m.group(1), "metric": m.group(2), "value": m.group(3),
                    "unit": m.group(4), "snippet": " ".join(m.group(0).split())[:160]})
    return out


def crawl(out_dir: Path, sources_path: Path = SOURCES, fetcher: Fetcher | None = None, log=print) -> dict:
    """출처 목록 순서(rank)대로 PDF를 받아 텍스트로 바꾸고 데이터셋·검토 목록을 만든다."""
    out_dir = Path(out_dir)
    pdf_dir, txt_dir = out_dir / "pdf", out_dir / "text"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    txt_dir.mkdir(parents=True, exist_ok=True)
    f = fetcher or Fetcher(cache_dir=out_dir / "cache")
    report = {"sources": [], "notes": []}
    for src in load_sources(sources_path):
        row = {"id": src["id"], "name": src["name"], "rank": src.get("rank"), "docs": 0, "errors": []}
        try:
            html = f.get(src["url"]).decode("utf-8", "ignore")
        except Exception as e:                      # 막힘·없음·robots — 기록하고 다음 출처로
            row["errors"].append(f"목록 페이지: {type(e).__name__}: {e}")
            report["sources"].append(row)
            log(f"  [{src['id']}] 목록 페이지 실패: {e}")
            continue
        if src.get("nav_text"):
            nav = find_nav(src, html)
            if not nav:
                row["errors"].append(f"메뉴 '{src['nav_text']}' 를 첫 화면에서 못 찾음")
                report["sources"].append(row)
                log(f"  [{src['id']}] 메뉴 못 찾음")
                continue
            try:
                html = f.get(nav).decode("utf-8", "ignore")
                src = {**src, "url": nav}
            except Exception as e:
                row["errors"].append(f"메뉴 페이지: {type(e).__name__}: {e}")
                report["sources"].append(row)
                continue
        docs = find_documents(src, html)
        if src.get("follow_detail"):
            more = []
            for d in [x for x in docs if not x["pdf"]][: src.get("max_detail", 10)]:
                try:
                    sub = f.get(d["url"]).decode("utf-8", "ignore")
                    more += [x for x in find_documents({**src, "follow_detail": False}, sub) if x["pdf"]]
                except Exception as e:
                    row["errors"].append(f"상세 페이지: {e}")
            docs = [x for x in docs if x["pdf"]] + more
        for d in docs:
            if not d["pdf"]:
                continue
            name = re.sub(r"[^\w가-힣.\-]+", "_", Path(urllib.parse.urlparse(d["url"]).path).name)[:80] or "doc.pdf"
            if not name.lower().endswith(".pdf"):
                name = f"{name}_{hashlib.sha1(d['url'].encode()).hexdigest()[:8]}.pdf"
            pdf = pdf_dir / f"{src['id']}__{name}"
            try:
                if not pdf.exists():
                    data = f.get(d["url"])
                    if not data.startswith(b"%PDF"):
                        row["errors"].append(f"{d['url']}: PDF 아님(건너뜀)")
                        continue
                    pdf.write_bytes(data)
                txt = txt_dir / (pdf.stem + ".txt")
                if pdf_to_text(pdf, txt):
                    body = txt.read_text(encoding="utf-8", errors="ignore")
                    report["notes"] += market_notes(body, pdf.stem)
                    if update_vacancy(body, src, pdf.name, log=log):
                        report.setdefault("vacancy_updates", []).append(pdf.name)
                row["docs"] += 1
            except Exception as e:
                row["errors"].append(f"{d['url']}: {e}")
        report["sources"].append(row)
        log(f"  [{src['id']}] 문서 {row['docs']}개")
    report["dataset"] = leasing.build_dataset(txt_dir, out_dir / "office_leasing_crawled.csv")
    (out_dir / "crawl_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def import_folder(in_dir: Path, out_csv: Path = leasing.DATASET) -> dict:
    """사용자가 받은 안내문 폴더(PDF·txt)를 데이터셋으로. PDF는 같은 폴더의 text/ 아래로 변환."""
    in_dir = Path(in_dir)
    txt_dir = in_dir / "text"
    txt_dir.mkdir(exist_ok=True)
    for pdf in sorted(in_dir.rglob("*.pdf")):
        t = txt_dir / (pdf.stem + ".txt")
        if not t.exists():
            pdf_to_text(pdf, t)
    for t in in_dir.glob("*.txt"):
        dst = txt_dir / t.name
        if not dst.exists():
            dst.write_bytes(t.read_bytes())
    return leasing.build_dataset(txt_dir, out_csv)
