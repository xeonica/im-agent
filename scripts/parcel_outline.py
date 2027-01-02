"""PNU 로 실제 필지 경계 받기(인증키 필요 없음). 토지이음 확인도면을 받아 web/parcel_image.js 로 윤곽을 뽑는다.

  python scripts/parcel_outline.py PNU [PNU …] > site.json      맞닿은 필지 여럿은 하나로 합친다. node 와 Pillow 가 필요하다.
결과의 도로(edges[].road)는 길쭉한 이웃 필지를 도로로 본 추정(guess)이라 도면으로 확인해야 한다. 한 번에 몇 필지만 조회할 것.
"""
import http.cookiejar
import io
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image

BASE = "http://www.eum.go.kr/web/ar/lu"
MOD = Path(__file__).resolve().parents[1] / "imagent" / "web" / "parcel_image.js"
SCALES = [500, 600, 1000, 1200, 2400, 3000, 6000]


def opener():
    o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    o.addheaders = [("User-Agent", "Mozilla/5.0")]
    return o


def text(o, url):
    return o.open(url, timeout=40).read().decode("cp949", "ignore")


def land(o, pnu):
    s = text(o, f"{BASE}/luLandDet.jsp?isNoScr=script&mode=search&pnu={pnu}&selGbn=umd")
    a, ad = re.search(r"([\d,]+(?:\.\d+)?)\s*㎡", s), re.search(r"소재지</th>(.*?)</td>", s, re.S)
    if not a or not ad:
        raise SystemExit(f"{pnu}: 토지이음에 없는 필지")
    return {"pnu": pnu, "address": re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", ad[1])).strip(), "area_m2": float(a[1].replace(",", ""))}


def drawing(o, pnu, scale, tries=3):
    for n in range(tries):                                   # 도면 주소는 한 번 쓰면 없어지고 가끔 503 이 난다
        key = re.search(r'images\?key=[^"]+', text(o, f"{BASE}/luLandPop.jsp?pnu={pnu}&sMode=search&default_scale=1200&scale={scale}"))
        try:
            b = o.open(f"{BASE}/{key[0]}", timeout=40).read() if key else b""
            if b[:4] == b"\x89PNG":
                return Image.open(io.BytesIO(b)).convert("RGBA")
        except OSError:
            pass
        time.sleep(1.5 * (n + 1))
    raise SystemExit(f"{pnu}: 도면을 받지 못함")


def outline(pnus):
    o = opener()
    lots = [land(o, p) for p in pnus]
    js = ("const P=require(process.argv[1]),fs=require('fs'),q=JSON.parse(process.argv[2]);"
          "console.log(JSON.stringify(q.items?P.site(q.items.map(i=>({area_m2:i.area_m2,img:{width:i.w,height:i.h,data:fs.readFileSync(i.f)}})),q.scale):P.pick(q.area)))")
    node = lambda q: json.loads(subprocess.run(["node", "-e", js, str(MOD), json.dumps(q)], capture_output=True, text=True, check=True).stdout)  # noqa: E731
    scale = node({"area": max(x["area_m2"] for x in lots)})
    if len(lots) > 1:                                         # 이웃 도면끼리 겹치는 부분이 있어야 위치를 맞춘다
        scale = max(scale, 1000)
    with tempfile.TemporaryDirectory() as tmp:
        for s in SCALES[SCALES.index(scale):]:
            items = []
            for i, x in enumerate(lots):
                im = drawing(o, x["pnu"], s)
                f = Path(tmp) / f"{i}.raw"
                f.write_bytes(im.tobytes())
                items.append({"f": str(f), "w": im.width, "h": im.height, "area_m2": x["area_m2"]})
            r = node({"items": items, "scale": s})
            if "why" not in r or (not r.get("open") and len(lots) == 1):
                break
    if len(lots) > 1 and "why" not in r:
        r["warn"] = "필지끼리의 위치는 도면을 겹쳐 맞춘 추정. 떨어진 필지도 맞닿은 것으로 붙을 수 있으니 lookup_site 의 경계로 확인할 것"
    return {**r, "scale": s, "lots": lots}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    print(json.dumps(outline(sys.argv[1:]), ensure_ascii=False))
