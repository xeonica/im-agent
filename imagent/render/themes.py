"""IM 디자인 테마. 색·글꼴·머리 모양·표지 모양만 담는다(원본 템플릿 파일·로고·회사 고유 내용 없음).

- velora(기본): 참고 IM 빈템플릿(VELORA Ver41 · 도산대로173)의 배치·색·글꼴. 지금까지 나오던 모양 그대로.
- velora_photo: 같은 색·장표에 VELORA Ver41 표지(전면 사진 + 왼쪽 그러데이션).
- navy · forest · mono: 현업 IM에서 흔한 구성(장 번호 머리, 색 패널 표지 등)을 유형으로만 참고한 테마.
  특정 회사의 색·로고·문구를 옮기지 않았다. 글꼴은 Windows 기본 '맑은 고딕'(KoPub 돋움이 없는 PC에서도 같게 보임).
"""
from __future__ import annotations

from dataclasses import replace

from .pptx_builder import Theme

DEFAULT = "velora"

_MALGUN = dict(font="맑은 고딕", font_bold="맑은 고딕", font_light="맑은 고딕", font_ea="맑은 고딕")

THEMES: dict[str, Theme] = {
    "velora": Theme(),
    "velora_photo": Theme(name="velora_photo", label="VELORA 사진 표지", cover="photo"),
    "navy": Theme(
        name="navy", label="네이비(장 번호 머리 · 색 패널 표지)", header="bar", cover="panel", panel="band",
        primary="1F3A5F", dark="14243A", text="1E2733", muted="5B6B7D", note="8796A8",
        light="EEF3F8", light2="F5F8FB", band="DCE6F0", rule="D5DEE8",
        accent="2E86C1", accent_text="1F6FA8", highlight="E3EEF9", grey4="B8C4D0", grey6="C9D3DD",
        cover_note="9EC5E8", heat_hi="BFD9F2", **_MALGUN),
    "forest": Theme(
        name="forest", label="포레스트(탭 머리 · 어두운 표지)", header="tabs", cover="dark",
        primary="24483A", dark="1A3329", text="1F2A24", muted="5F6E66", note="8A9890",
        light="EFF4EF", light2="F6F9F5", band="DDE7DD", rule="D3DED3",
        accent="8DB33A", accent_text="5E8A1F", highlight="EAF3D6", grey4="BACBBF", grey6="CCD8CF",
        cover_note="C9E08F", heat_hi="D4E8A8", **_MALGUN),
    "mono": Theme(
        name="mono", label="모노(흑백 + 주황 강조 · 색 패널 표지)", header="bar", cover="panel",
        primary="2B2B2B", dark="1A1A1A", text="222222", muted="666666", note="8C8C8C",
        light="F2F2F2", light2="F7F7F7", band="E5E5E5", rule="DADADA",
        accent="E4572E", accent_text="C2410C", highlight="FDE8DF", grey4="BFBFBF", grey6="CCCCCC",
        cover_note="F4A582", heat_hi="F9C9B5", **_MALGUN),
}


def get_theme(name: str | None) -> Theme:
    key = (name or DEFAULT).strip().lower()
    if key not in THEMES:
        raise ValueError(f"알 수 없는 테마 '{name}'. 고를 수 있는 테마: {', '.join(THEMES)}")
    return replace(THEMES[key])


def list_themes() -> list[dict]:
    return [{"id": k, "label": t.label, "header": t.header, "cover": t.cover, "font": t.font,
             "colors": {"primary": t.primary, "accent": t.accent}, "default": k == DEFAULT}
            for k, t in THEMES.items()]
