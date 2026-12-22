"""위치도가 들어간 IM 의 숫자 대조 — 이미지 경로를 숫자처럼 대조해 늘 실패하던 문제(2026-12-22)."""
import json
import struct
import zlib

from pptx import Presentation

import imagent.cli as cli
from imagent.collect import apis
from imagent.facts import Fact, Source
from imagent.render.check import check


def _png() -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff")) + chunk(b"IEND", b""))


def _run(tmp_path, monkeypatch):
    def fake(deal, address, **kw):
        p = tmp_path / "assets" / "location_map.png"
        p.parent.mkdir()
        p.write_bytes(_png())
        deal.add_source(Source(id="MAP", title="배경지도", method="api"))
        deal.set("images.location_map", Fact("assets/location_map.png", None, "MAP", None, "api"))
        return {"map": "ok"}
    monkeypatch.setattr(cli, "collect", fake)
    return cli.run(tmp_path, "서울 중구 인현동2가 181-22", "시험", "dev_office", log=lambda *_: None)


def test_map_image_passes_and_removal_is_caught(tmp_path, monkeypatch):
    res = _run(tmp_path, monkeypatch)
    assert res["check"]["pass"], res["check"]["mismatch"]
    trace = json.loads(res["pptx"].with_suffix(".trace.json").read_text(encoding="utf-8"))["slides"]
    no = next(int(k) for k, t in trace.items() if any(v.get("kind") == "image" for v in t["values"]))
    prs = Presentation(str(res["pptx"]))
    for sh in list(prs.slides[no - 1].shapes):
        if sh.shape_type == 13:
            sh._element.getparent().remove(sh._element)
    prs.save(str(res["pptx"]))
    rep = check(res["pptx"], xlsx_path=res["xlsx"])
    assert [x["path"] for x in rep["lost"]] == ["images.location_map"]


def test_failure_lines_name_the_slide():
    rep = {"lost": [], "unexplained": [], "mismatch": [
        {"slide": 8, "path": "a.b", "slide_text": "1", "model_text": "2"}]}
    assert cli.check_failures(rep) == ["8쪽 `a.b`: PPT '1' ≠ 모델 '2'"]


def test_building_blank_fields_are_stripped(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "x" * 12)

    class C:
        def get(self, *a, **k):
            return {"response": {"body": {"items": {"item": {"bldNm": " ", "useAprDay": " "}}}}}, "2026-12-22T00:00:00"
    out, _ = apis.building_titles(C(), "1114013400101810022")
    assert out[0]["name"] == "" and out[0]["approved"] == ""
