"""색 지정: 기준 레이아웃(19종) 디자인의 색을 주 색상·강조 색상으로 바꾼다.

기준 레이아웃은 도형·글·표·차트가 모두 테마 색(schemeClr)을 쓴다. 그래서 테마의 색 세트만 바꾸면
장 전체 색이 따라 바뀐다. 기존 엔진에서 옮겨 온 본문처럼 색이 직접 적힌 곳은 먼저 테마 색 참조로 바꾼다
(tpl_fill.colors_to_theme). 레이아웃 모양·숫자·글은 그대로다.

색 칸의 쓰임(base19 기준)
- dk2·accent1: 주 색상(활성 탭, 표 머리, 진한 띠)
- accent2: 강조 색상(탭 아래 띠, 번호 원, 바닥선), accent5·hlink: 강조 색상의 진한 판(글자로 쓰는 강조)
- dk1·lt2·accent3·accent4·accent6·folHlink: 무채색 계열(본문 글, 연한 바탕, 선). 주 색상의 색조만 옮기고
  밝기·채도는 그대로 둬서 바탕이 주 색상과 어울리게 한다.
"""
from __future__ import annotations

import colorsys
import re

from lxml import etree
from pptx.opc.constants import RELATIONSHIP_TYPE as RT

_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"

# 이름으로 고르는 색 조합(주 색상, 강조 색상). 회사 고유색이 아닌 일반 색.
PRESETS: dict[str, tuple[str, str]] = {
    "charcoal": ("3E3A39", "FFB718"),   # 기본(기준 레이아웃 그대로)
    "navy": ("1F3A5F", "C9A227"),
    "blue": ("1E4E8C", "4FA3D9"),
    "green": ("1F5B4A", "8DBF4E"),
    "burgundy": ("6B1E2E", "D4A373"),
    "black": ("1A1A1A", "E04E39"),
    "teal": ("12545C", "F2A541"),
}
ALIASES = {"기본": "charcoal", "차콜": "charcoal", "네이비": "navy", "남색": "navy", "블루": "blue", "파랑": "blue",
           "그린": "green", "초록": "green", "버건디": "burgundy", "와인": "burgundy", "블랙": "black", "검정": "black",
           "틸": "teal", "청록": "teal"}
LABELS = {"charcoal": "차콜·옐로(기본)", "navy": "네이비·골드", "blue": "블루·스카이", "green": "그린·라임",
          "burgundy": "버건디·샌드", "black": "블랙·레드", "teal": "청록·오렌지"}

NEUTRAL_SLOTS = ("dk1", "lt2", "accent3", "accent4", "accent6", "folHlink")
HEX_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")


def list_presets() -> list[dict]:
    return [{"id": k, "label": LABELS[k], "primary": "#" + p, "accent": "#" + a} for k, (p, a) in PRESETS.items()]


def parse(value: str | None, which: str = "primary") -> str | None:
    """'#1F3A5F'·'1F3A5F' 또는 조합 이름(navy·네이비) → 'RRGGBB'. 비우면 None. 잘못된 값이면 ValueError."""
    if value is None or not str(value).strip():
        return None
    v = str(value).strip()
    m = HEX_RE.match(v)
    if m:
        return m.group(1).upper()
    key = ALIASES.get(v, v.lower())
    if key in PRESETS:
        return PRESETS[key][0 if which == "primary" else 1]
    raise ValueError(f"색은 #RRGGBB 또는 {', '.join(PRESETS)} 중 하나: {value}")


def resolve(color: str | None, accent: str | None = None) -> dict | None:
    """make_im 의 color·accent_color → {'primary','accent','preset'}. 둘 다 비면 None(기준 레이아웃 색 그대로)."""
    if not (color and str(color).strip()) and not (accent and str(accent).strip()):
        return None
    key = ALIASES.get(str(color or "").strip(), str(color or "").strip().lower())
    preset = key if key in PRESETS else None
    primary = parse(color, "primary") or PRESETS["charcoal"][0]
    acc = parse(accent, "accent") if accent and str(accent).strip() else (PRESETS[preset][1] if preset else None)
    return {"primary": primary, "accent": acc or PRESETS["charcoal"][1], "preset": preset}


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _hex(rgb):
    return "".join(f"{max(0, min(255, round(c * 255))):02X}" for c in rgb)


def _lum(h):
    def ch(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _darken_until(h: str, against: str = "FFFFFF", ratio: float = 4.5) -> str:
    """흰 글자가 읽히도록(대비 ratio 이상) 같은 색조로 어둡게 한다."""
    hh, l, s = colorsys.rgb_to_hls(*_rgb(h))
    while contrast(_hex(colorsys.hls_to_rgb(hh, l, s)), against) < ratio and l > 0.05:
        l -= 0.02
    return _hex(colorsys.hls_to_rgb(hh, l, s))


def scheme_for(base: dict, primary: str, accent: str) -> tuple[dict, list[str]]:
    """원래 테마 색 세트(base, {slot: hex}) → 새 색 세트와 메모."""
    notes = []
    p = _darken_until(primary)
    if p != primary:
        notes.append(f"주 색상 #{primary}는 흰 글자가 잘 안 읽혀 같은 색조로 어둡게 함(#{p})")
    new = dict(base)
    new["dk2"] = new["accent1"] = p
    new["accent2"] = accent
    ah, al, as_ = colorsys.rgb_to_hls(*_rgb(accent))
    a_dark = _hex(colorsys.hls_to_rgb(ah, al * 0.82, as_))
    a_dark = _darken_until(a_dark, ratio=3.0)          # 흰 바탕 위 강조 글자로 쓰임
    new["accent5"] = new["hlink"] = a_dark
    ph, _pl, ps = colorsys.rgb_to_hls(*_rgb(p))
    if ps >= 0.08:                                      # 무채색 주 색상이면 바탕 색은 그대로
        for k in NEUTRAL_SLOTS:
            if k in base:
                _h, l, s = colorsys.rgb_to_hls(*_rgb(base[k]))
                new[k] = _hex(colorsys.hls_to_rgb(ph, l, min(s, 0.18)))
    return new, notes


def _theme_parts(prs):
    seen, out = set(), []
    for m in prs.slide_masters:
        for r in m.part.rels.values():
            if r.reltype == RT.THEME and id(r.target_part) not in seen:
                seen.add(id(r.target_part))
                out.append(r.target_part)
    return out


def _set_scheme(part, scheme: dict, name: str):
    root = etree.fromstring(part.blob)
    cs = root.find(f".//{{{_A}}}clrScheme")
    if cs is None:
        return False
    cs.set("name", name)
    for child in cs:
        slot = etree.QName(child).localname
        if slot not in scheme:
            continue
        for c in list(child):
            child.remove(c)
        etree.SubElement(child, f"{{{_A}}}srgbClr", val=scheme[slot])
    blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    if hasattr(part, "_element"):
        part._element = etree.fromstring(blob)
    else:
        part._blob = blob
    return True


def apply(prs, palette: dict | None) -> dict:
    """프레젠테이션 색을 palette({'primary','accent'})로 바꾼다. 반환: {'ok', 'scheme', 'notes', 'left'}"""
    if not palette:
        return {"ok": False, "notes": [], "left": {}, "backgrounds": 0}
    from . import tpl_fill as tf
    base = tf._theme_colors(prs)
    conv = tf.colors_to_theme(prs)          # 직접 적힌 색 → 테마 색 참조(테마만 바꿔도 따라 바뀌게)
    scheme, notes = scheme_for(base, palette["primary"], palette["accent"])
    bg = _cover_backgrounds(prs)            # 표지·면책·목차·연락처 배경도 주 색상으로
    for part in _theme_parts(prs):
        _set_scheme(part, scheme, "IM " + (palette.get("preset") or "custom"))
    return {"ok": True, "scheme": scheme, "notes": notes, "left": conv.get("그대로", {}), "converted": conv.get("바꿈", 0),
            "backgrounds": bg}


def _cover_backgrounds(prs, ratio: float = 0.6) -> int:
    """장 대부분을 덮는 진한 배경 상자(tx1 채우기)를 주 색상(tx2) 채우기로 바꾼다. 본문 글색(tx1)은 그대로."""
    W, H = prs.slide_width, prs.slide_height
    n = 0
    for s in prs.slides:
        for sh in s.shapes:
            if not (sh.width and sh.height) or sh.width * sh.height < ratio * W * H:
                continue
            sppr = sh._element.find(f"{{{_P}}}spPr")
            if sppr is None:
                continue
            for el in sppr.findall(f"{{{_A}}}solidFill/{{{_A}}}schemeClr"):
                if el.get("val") in ("tx1", "dk1"):
                    el.set("val", "tx2")
                    n += 1
    return n


# ------------------------------------------------------------------ 글자·바탕 대비 맞추기

_SLOT_ALIAS = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}


def _color_of(el, theme: dict) -> str | None:
    """a:solidFill 아래 색 요소(schemeClr·srgbClr) → 'RRGGBB'. lumMod·lumOff·shade·tint 반영. 모르면 None."""
    tag = etree.QName(el).localname
    if tag == "srgbClr":
        h = el.get("val")
    elif tag == "schemeClr":
        h = theme.get(_SLOT_ALIAS.get(el.get("val"), el.get("val")))
    else:
        return None
    if not h:
        return None
    hh, l, s = colorsys.rgb_to_hls(*_rgb(h))
    mod = {etree.QName(c).localname: int(c.get("val", "100000")) / 100000 for c in el}
    if mod.get("alpha", 1) < 0.5:
        return None
    if "lumMod" in mod or "lumOff" in mod:
        l = min(1.0, max(0.0, l * mod.get("lumMod", 1) + mod.get("lumOff", 0)))
    rgb = colorsys.hls_to_rgb(hh, l, s)
    if "shade" in mod:
        rgb = tuple(c * mod["shade"] for c in rgb)
    if "tint" in mod:
        rgb = tuple(c + (1 - c) * (1 - mod["tint"]) for c in rgb)
    return _hex(rgb)


def _fill_hex(sh, theme: dict) -> str | None:
    sppr = sh._element.find(f"{{{_P}}}spPr")
    if sppr is None:
        return None
    sf = sppr.find(f"{{{_A}}}solidFill")
    if sf is None or not len(sf):
        return None
    return _color_of(sf[0], theme)


def fix_contrast(prs, min_ratio: float = 3.0) -> int:
    """채운 도형 위 글자가 바탕과 대비가 낮으면(예: 연회색 상자 위 흰 글자) 본문색(tx1)·흰색(bg1) 중
    더 잘 읽히는 쪽으로 글자색만 바꾼다. 도형 모양·채우기 색은 그대로. 반환: 바꾼 글 조각 수."""
    from . import tpl_fill as tf
    theme = tf._theme_colors(prs)
    dark, light = theme.get("dk1", "000000"), theme.get("lt1", "FFFFFF")
    n = 0

    def walk(shapes):
        nonlocal n
        items = list(shapes)
        for idx, sh in enumerate(items):
            if sh.shape_type == 6:                      # 그룹: 안쪽끼리만 비교
                walk(sh.shapes)
                continue
            if not getattr(sh, "has_text_frame", False) or not sh.has_text_frame or sh.width is None:
                continue
            bg = _fill_hex(sh, theme)
            if bg is None:
                cx, cy = sh.left + sh.width // 2, sh.top + sh.height // 2
                for under in reversed(items[:idx]):
                    if under.width is None or getattr(under, "has_table", False) or getattr(under, "has_chart", False):
                        continue
                    if under.left <= cx <= under.left + under.width and under.top <= cy <= under.top + under.height:
                        bg = _fill_hex(under, theme)
                        if bg is not None:
                            break
            if bg is None:
                continue
            for rpr in sh._element.iter(f"{{{_A}}}rPr"):
                sf = rpr.find(f"{{{_A}}}solidFill")
                if sf is None or not len(sf):
                    continue
                fg = _color_of(sf[0], theme)
                if fg is None or contrast(fg, bg) >= min_ratio:
                    continue
                pick = "tx1" if contrast(dark, bg) >= contrast(light, bg) else "bg1"
                for c in list(sf):
                    sf.remove(c)
                etree.SubElement(sf, f"{{{_A}}}schemeClr", val=pick)
                n += 1

    for s in prs.slides:
        walk(s.shapes)
    return n
