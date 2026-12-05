#!/usr/bin/env python3
"""포트폴리오 PDF 생성기. portfolio.json 하나로 16:9 장표 PDF를 만든다.

사용:
  python3 -I build_portfolio.py portfolio.json [-o out.pdf | -o 폴더]
         [--html out.html] [--text out.txt] [--experiences 채용/_공통/experiences.json]
         [--accent "#1F5FBF"] [--chrome PATH] [--no-check]
  python3 -I build_portfolio.py --selftest

- 쪽 종류와 JSON 모양은 references/page-patterns.md에 있다.
- 그림 경로는 portfolio.json이 있는 폴더 기준이다. 그림은 모두 HTML 안에 넣어 파일 하나로 만든다.
- 글자 크기는 고정이다. 넘치면 글씨를 줄이지 말고 내용을 덜어 낸다.
- -o를 빼거나 폴더를 주면 파일 이름을 「<만든 사람>_포트폴리오_<회사>.pdf」로 짓는다.
  PDF 제목 속성은 meta.title, 만든 사람 속성은 meta.author(없으면 표지 이름)에서 온다.
- --text: 쪽에 보이는 글만 뽑아 쓴다. 문체·숫자·회사 이름 검사는 이 파일로 한다.
- --experiences: 경험 은행과 맞춰 share=private 경험이 들어갔는지, 가릴 말(mask)과 가려야 할 소속이 남았는지 본다.
- 자동 점검: 틀 밖으로 넘친 글, 이웃한 칸끼리 겹친 글, 쪽 밖으로 나간 글, 14px보다 작은 글씨,
  원본의 절반보다 작게 줄어든 그림(캡처 속 글씨가 읽히지 않는다)을 찾는다.

종료 코드: 0 깨끗함, 1 점검에서 고칠 것 발견(PDF는 만든다), 2 입력 오류(만들지 않는다), 3 Chrome 문제.
"""
import argparse
import base64
import html as H
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

PW, PH = 1280, 720            # 16:9, PDF에서는 960×540pt
CONTENT_W = PW - 112          # 쪽 좌우 여백을 뺀 너비. wide 그림이 이 너비를 다 쓴다
MIN_FONT_PX = 14              # 이보다 작은 글자는 어디에도 두지 않는다
MIN_IMG_SCALE = 0.5           # 그림이 원본 픽셀의 이 배율보다 작게 그려지면 캡처 속 글씨가 읽히지 않는다
MAX_IMG_SIDE = 2000           # Pillow가 있으면 긴 변을 이 크기로 줄인다
FIG_KEYS = {"src", "caption", "crop", "zoom", "mask", "marks", "boxes", "wide", "place", "photo"}
DEFAULT_ACCENT = "#1F5FBF"
INK, INK2, INK3, RULE, WASH = "#16191D", "#454E59", "#6E7782", "#D3D9DF", "#F3F5F7"
FONT_STACK = ('"Pretendard Variable", Pretendard, "Apple SD Gothic Neo", "Noto Sans KR", '
              '"Noto Sans CJK KR", "Malgun Gothic", sans-serif')
PIL_HINT = ("Pillow가 필요합니다. 설치: python3 -m pip install Pillow. "
            "pip install --user로 깔았다면 python3 -I에서는 보이지 않으니 python3 -E로 돌리세요.")
PNG_SIG = b"\x89PNG\r\n\x1a\n"


class InputError(Exception):
    pass


# ── 색 ─────────────────────────────────────────────────────────
def _rgb(h):
    s = str(h).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise InputError(f"색 값을 읽지 못했습니다: {h!r} (예: #1F5FBF)")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(v))) for v in rgb)


def mix(a, b, t):
    return _hex([x + (y - x) * t for x, y in zip(_rgb(a), _rgb(b))])


def _lum(h):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def palette(accent):
    """강조색 하나에서 글자용(흰 바탕 대비 4.5 이상), 옅은 바탕, 강조색 위 글자색을 만든다."""
    acc = _hex(_rgb(accent))
    text, t = acc, 0.0
    while contrast(text, "#FFFFFF") < 4.5 and t < 1:
        t += 0.05
        text = mix(acc, "#000000", t)
    return {"acc": acc, "acct": text, "accs": mix(acc, "#FFFFFF", 0.89),
            "onacc": "#FFFFFF" if contrast(acc, "#FFFFFF") >= 4.5 else INK}


# ── 글 ─────────────────────────────────────────────────────────
def fmt(s):
    """HTML로 바꾼다. **굵게**와 줄바꿈(\\n)만 받는다."""
    s = H.escape(str(s), quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return s.replace("\n", "<br>")


def plain(s):
    return re.sub(r"\*\*(.+?)\*\*", r"\1", str(s)).replace("\n", " ").strip()


def is_sentence(s):
    return bool(re.search(r"(다|요)[.!]?$", plain(s)))


# ── 그림 ───────────────────────────────────────────────────────
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def raster_size(b):
    """PNG, GIF, JPEG 머리에서 (가로, 세로)를 읽는다. 모르면 None."""
    if b[:8] == PNG_SIG and len(b) >= 24:
        return struct.unpack(">II", b[16:24])
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return struct.unpack("<HH", b[6:10])
    if b[:2] == b"\xff\xd8":
        i = 2
        while i + 9 <= len(b):
            if b[i] != 0xFF:
                i += 1
                continue
            m = b[i + 1]
            if m == 0xFF:
                i += 1
                continue
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
                i += 2
                continue
            if m in _SOF:
                h, w = struct.unpack(">HH", b[i + 5:i + 9])
                return w, h
            i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    return None


def _mime(b):
    if b[:8] == PNG_SIG:
        return "image/png"
    if b[:2] == b"\xff\xd8":
        return "image/jpeg"
    if b[:4] == b"GIF8":
        return "image/gif"
    return None


def svg_size(text):
    m = re.search(r'viewBox\s*=\s*["\']\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', text)
    if m:
        return float(m.group(1)), float(m.group(2))
    w = re.search(r'<svg[^>]*?\swidth\s*=\s*["\']([\d.]+)', text)
    h = re.search(r'<svg[^>]*?\sheight\s*=\s*["\']([\d.]+)', text)
    if w and h:
        return float(w.group(1)), float(h.group(1))
    return None


def _pil():
    try:
        from PIL import Image, ImageDraw, ImageOps
        return Image, ImageDraw, ImageOps
    except ImportError:
        return None


def _frac(v, where, what):
    if not isinstance(v, (int, float)) or not 0 <= v <= 1:
        raise InputError(f"{where}: {what} 좌표는 0에서 1 사이 비율로 적습니다(그림 원본 기준). 받은 값: {v!r}")
    return float(v)


def _rect(v, where, what):
    if isinstance(v, dict):
        v = [v.get("x"), v.get("y"), v.get("w"), v.get("h")]
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        raise InputError(f"{where}: {what}는 {{\"x\",\"y\",\"w\",\"h\"}}로 적습니다")
    return [_frac(x, where, what) for x in v]


def _mark(v, where):
    if isinstance(v, dict):
        v = [v.get("n"), v.get("x"), v.get("y")]
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise InputError(f"{where}: marks는 {{\"n\",\"x\",\"y\"}}로 적습니다")
    return str(v[0]), _frac(v[1], where, "marks"), _frac(v[2], where, "marks")


def zoom_box(z, where):
    """zoom {"x","y","scale"}을 crop 범위 [왼쪽, 위, 오른쪽, 아래]로 바꾼다.
    (x, y)를 가운데에 두고 가로세로를 1/scale만 남긴다. 그림 밖으로 나가면 안쪽으로 민다."""
    if not isinstance(z, dict):
        raise InputError(f"{where}: zoom은 {{\"x\": 0.3, \"y\": 0.2, \"scale\": 2}}처럼 적습니다")
    x, y = _frac(z.get("x"), where, "zoom"), _frac(z.get("y"), where, "zoom")
    s = z.get("scale")
    if not isinstance(s, (int, float)) or not 1 <= s <= 20:
        raise InputError(f"{where}: zoom의 scale은 1에서 20 사이 배율입니다(2면 가로세로 절반만 남깁니다). 받은 값: {s!r}")
    half = 0.5 / s
    cx, cy = min(max(x, half), 1 - half), min(max(y, half), 1 - half)
    return [round(cx - half, 6), round(cy - half, 6), round(cx + half, 6), round(cy + half, 6)]


def load_image(spec, base, where, warn):
    """그림을 data URI로 바꾼다. (uri, (가로, 세로), 잘라 낸 범위, 원본 너비)를 돌려준다.
    원본 너비는 잘라 낸 부분의 원래 픽셀 너비다. 줄여 넣기 전 값이라 캡처 속 글씨가 얼마나 줄었는지 재는 데 쓴다."""
    src = spec.get("src") if isinstance(spec, dict) else spec
    if not src:
        raise InputError(f"{where}: 그림에 src가 없습니다")
    if re.match(r"^[a-z]+://", str(src), re.I):
        raise InputError(f"{where}: 그림은 사용자 컴퓨터에 있는 파일만 씁니다({src})")
    p = Path(src).expanduser()
    if not p.is_absolute():
        p = base / p
    if not p.is_file():
        raise InputError(f"{where}: 그림 파일이 없습니다: {p}")
    crop = spec.get("crop") if isinstance(spec, dict) else None
    zoom = spec.get("zoom") if isinstance(spec, dict) else None
    masks = (spec.get("mask") or []) if isinstance(spec, dict) else []
    if crop is not None and zoom is not None:
        raise InputError(f"{where}: crop과 zoom은 하나만 씁니다")
    if zoom is not None:
        crop = zoom_box(zoom, where)
    elif crop is not None:
        crop = [_frac(x, where, "crop") for x in crop] if isinstance(crop, list) and len(crop) == 4 else None
        if not crop or crop[2] <= crop[0] or crop[3] <= crop[1]:
            raise InputError(f"{where}: crop은 [왼쪽, 위, 오른쪽, 아래] 비율로 적습니다")
    masks = [_rect(m, where, "mask") for m in masks]
    raw = p.read_bytes()

    if p.suffix.lower() == ".svg":
        if crop or masks:
            raise InputError(f"{where}: SVG 그림에는 crop, zoom, mask를 쓰지 않습니다. 원본에서 지우거나 PNG로 바꿔 쓰세요")
        size = svg_size(raw.decode("utf-8", "replace"))
        if not size:
            warn(f"{where}: SVG 크기를 읽지 못해 800×600으로 봤습니다")
            size = (800.0, 600.0)
        return "data:image/svg+xml;base64," + base64.b64encode(raw).decode(), size, (0, 0, 1, 1), size[0]

    pil = _pil()
    if pil is None:
        if crop or masks:
            raise InputError(f"{where}: crop, zoom, mask는 그림을 실제로 잘라 내고 칠해야 해서 {PIL_HINT}")
        size, mime = raster_size(raw), _mime(raw)
        if not size or not mime:
            raise InputError(f"{where}: Pillow 없이는 PNG, JPEG, GIF만 넣을 수 있습니다. {PIL_HINT}")
        if len(raw) > 3_000_000:
            warn(f"{where}: 그림이 {len(raw) / 1e6:.1f}MB라 PDF가 커집니다. Pillow가 있으면 줄여서 넣습니다")
        return f"data:{mime};base64," + base64.b64encode(raw).decode(), size, (0, 0, 1, 1), size[0]

    Image, ImageDraw, ImageOps = pil
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    except Exception as e:  # 손상된 파일, 모르는 형식
        raise InputError(f"{where}: 그림을 열지 못했습니다({e})")
    alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
    im = im.convert("RGBA" if alpha else "RGB")
    W, Hh = im.size
    if masks:   # 덮개가 아니라 픽셀을 칠한다. 가린 글자가 PDF 안에 남지 않게 하려는 것이다.
        d = ImageDraw.Draw(im)
        fill = (43, 47, 54, 255) if alpha else (43, 47, 54)
        for x, y, w, h in masks:
            d.rectangle([x * W, y * Hh, (x + w) * W, (y + h) * Hh], fill=fill)
    box = (0, 0, 1, 1)
    if crop:
        im = im.crop((round(crop[0] * W), round(crop[1] * Hh), round(crop[2] * W), round(crop[3] * Hh)))
        box = tuple(crop)
    nat_w = im.size[0]
    if max(im.size) > MAX_IMG_SIDE:
        im.thumbnail((MAX_IMG_SIDE, MAX_IMG_SIDE))
    buf, mime = io.BytesIO(), "image/png"
    if alpha or raw[:8] == PNG_SIG:
        im.save(buf, "PNG", optimize=True)
        if buf.tell() > 1_500_000 and not alpha:
            buf, mime = io.BytesIO(), "image/jpeg"
            im.save(buf, "JPEG", quality=88, optimize=True)
    else:
        mime = "image/jpeg"
        im.save(buf, "JPEG", quality=86, optimize=True)
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode(), im.size, box, nat_w


def is_wide(spec):
    return isinstance(spec, dict) and bool(spec.get("wide"))


def figure(spec, ctx, where, slot):
    """그림 한 장. 번호 표시(marks)와 테두리 강조(boxes)는 원본 그림 기준 비율 좌표로 받는다.
    svg에 원본 너비(data-nat)를 적어 두면 자동 점검이 실제로 그려진 배율을 잰다."""
    uri, (W, Hh), box, nat_w = load_image(spec, ctx.base, where, ctx.warn)
    bx, by, bw, bh = box[0], box[1], box[2] - box[0], box[3] - box[1]
    s = min(slot[0] / W, slot[1] / Hh)          # 화면에 그려질 배율(대략). 표시 크기를 맞추는 데만 쓴다.
    pal = ctx.pal
    parts = [f'<image href="{uri}" x="0" y="0" width="{W}" height="{Hh}" preserveAspectRatio="xMidYMid meet"/>',
             f'<rect x="0" y="0" width="{W}" height="{Hh}" fill="none" stroke="{RULE}" stroke-width="{2 / s:.2f}"/>']
    for b in spec.get("boxes", []) if isinstance(spec, dict) else []:
        x, y, w, h = _rect(b, where, "boxes")
        x0, y0 = (x - bx) / bw * W, (y - by) / bh * Hh
        parts.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w / bw * W:.1f}" height="{h / bh * Hh:.1f}" '
                     f'rx="{4 / s:.1f}" fill="none" stroke="{pal["acc"]}" stroke-width="{3 / s:.2f}"/>')
    for m in spec.get("marks", []) if isinstance(spec, dict) else []:
        n, x, y = _mark(m, where)
        cx, cy = (x - bx) / bw * W, (y - by) / bh * Hh
        if not (0 <= cx <= W and 0 <= cy <= Hh):
            ctx.warn(f"{where}: 번호 {n} 표시가 잘라 낸 범위 밖에 있습니다")
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{15 / s:.1f}" fill="{pal["acc"]}" stroke="#FFFFFF" '
                     f'stroke-width="{2.5 / s:.2f}"/><text x="{cx:.1f}" y="{cy:.1f}" font-size="{17 / s:.1f}" '
                     f'font-weight="700" fill="{pal["onacc"]}" text-anchor="middle" dominant-baseline="central">{H.escape(n)}</text>')
    cap = spec.get("caption", "") if isinstance(spec, dict) else ""
    label = H.escape(plain(cap)) if cap else "그림"
    capt = f"<figcaption>{ctx.t(cap)}</figcaption>" if cap else ""
    photo = ' data-photo="1"' if isinstance(spec, dict) and spec.get("photo") else ""
    # 넓은 그림은 왼쪽에 붙여 그림 설명과 줄을 맞춘다
    par = ' preserveAspectRatio="xMinYMin meet"' if is_wide(spec) else ""
    return (f'<figure class="fig"><svg class="shot" viewBox="0 0 {W} {Hh}"{par} data-nat="{nat_w:g}"{photo} '
            f'role="img" aria-label="{label}">{"".join(parts)}</svg>{capt}</figure>')


# ── 쪽 ─────────────────────────────────────────────────────────
class Ctx:
    def __init__(self, base, meta, pal, refs):
        self.base, self.meta, self.pal, self.refs = base, meta, pal, refs
        self.company = meta.get("company", "")
        self.warnings, self.page_texts, self.no = [], [], 0

    def start(self, no):
        self.no = no
        self.page_texts.append([])

    def t(self, s):
        """쪽에 보이는 글. 글 뽑기(--text)에도 같이 쌓는다."""
        if s is None or str(s).strip() == "":
            return ""
        self.page_texts[-1].append(plain(s))
        return fmt(s)

    def warn(self, msg):
        self.warnings.append(msg)

    def ref(self, rid):
        return f"{self.refs[rid]}쪽" if rid else ""


def _box(ctx, v, default_label):
    if not v:
        return ""
    label, text = (v.get("label") or default_label, v.get("text", "")) if isinstance(v, dict) else (default_label, v)
    return f'<div class="box"><div class="lb">{ctx.t(label)}</div><p>{ctx.t(text)}</p></div>'


def _page(cls, ctx, p, tag, body, sub=""):
    title = f'<h2 class="t">{ctx.t(p["title"])}</h2>'
    lead = f'<p class="lead">{ctx.t(p["lead"])}</p>' if p.get("lead") else ""
    note = f'<p class="note">{ctx.t(p["note"])}</p>' if p.get("note") else ""
    hd = f'<div class="hd"><span class="tag">{ctx.t(p.get("tag") or tag)}</span><span class="no">{ctx.no:02d}</span></div>'
    return (f'<section class="pg {cls}"><div class="frame chk">{hd}{title}{lead}{sub}'
            f'<div class="bd">{body}</div>{note}</div></section>')


def r_cover(p, ctx):
    prof = "".join(f"<div>{ctx.t(x)}</div>" for x in p.get("profile", []))
    en = f'<small>{ctx.t(p["name_en"])}</small>' if p.get("name_en") else ""
    items = "".join(f'<div><b>{ctx.t(c.get("head", ""))}</b><i>{ctx.t(c.get("line", ""))}</i></div>'
                    for c in p.get("contents", []))
    right = f'<div class="r chk"><h4>{ctx.t(p.get("contents_label") or "담은 것")}</h4>{items}</div>' if items else ""
    kick = f'<div class="kick">{ctx.t(p["kicker"])}</div>' if p.get("kicker") else ""
    ct = f'<div class="ct">{ctx.t(p["contact"])}</div>' if p.get("contact") else ""
    return (f'<section class="pg cover"><div class="cv{" one" if not right else ""}"><div class="l chk">{kick}'
            f'<h1>{ctx.t(p["headline"])}</h1><div class="bar"></div>'
            f'<div class="who">{ctx.t(p["name"])}{en}</div><div class="prof">{prof}</div>{ct}</div>{right}</div></section>')


def r_summary(p, ctx):
    rows = ""
    for i, it in enumerate(p["items"], 1):
        rows += (f'<div class="it"><span class="n">{i:02d}</span><div><b>{ctx.t(it.get("head", ""))}</b>'
                 f'<span>{ctx.t(it.get("line", ""))}</span></div><span class="p">{ctx.ref(it.get("ref"))}</span></div>')
    nums = "".join(f'<div class="num"><b>{ctx.t(n.get("value", ""))}</b><span>{ctx.t(n.get("label", ""))}</span></div>'
                   for n in p.get("numbers", []))
    body = f'<div class="items">{rows}</div>' + (f'<div class="nums">{nums}</div>' if nums else "")
    return _page("sm", ctx, p, "한눈에 보기", body)


def fig_list(p):
    return p.get("figures") or ([p["figure"]] if p.get("figure") else [])


def _figs(figs, ctx, slot_w, slot_h, cls=""):
    if not figs:
        return ""
    h = (slot_h - 16 * (len(figs) - 1)) / len(figs) - 32
    return f'<div class="figs{cls}">' + "".join(
        figure(f, ctx, f"{ctx.no}쪽 그림", (slot_w, h)) for f in figs) + "</div>"


def _with_wide(row, wides, ctx):
    """넓은 그림(wide)이 있는 쪽. 글 묶음(row)을 한 줄로 두고, 그림은 쪽 너비를 다 써서 위나 아래에 둔다."""
    top = [f for f in wides if f.get("place") == "above"]
    bottom = [f for f in wides if f.get("place") != "above"]
    return (_figs(top, ctx, CONTENT_W, 300, " wide") + f'<div class="row">{row}</div>' +
            _figs(bottom, ctx, CONTENT_W, 300, " wide"))


def r_experience(p, ctx):
    did = "".join(f"<li>{ctx.t(d)}</li>" for d in p["did"])
    big = f'<span class="big">{ctx.t(p["result_value"])}</span>' if p.get("result_value") else ""
    link_label = f'{ctx.company}에서' if ctx.company else "지원 회사에서"
    figs = fig_list(p)
    wides = [f for f in figs if is_wide(f)]
    side = [f for f in figs if not is_wide(f)]
    head = (f'<dt>{ctx.t("문제")}</dt><dd>{ctx.t(p["problem"])}</dd>'
            f'<dt>{ctx.t("역할")}</dt><dd>{ctx.t(p["role"])}</dd>'
            f'<dt>{ctx.t("한 일")}</dt><dd><ul>{did}</ul></dd>')
    res = f'<dt>{ctx.t("결과")}</dt><dd class="res">{big}{ctx.t(p["result"])}</dd>'
    sub = f'<p class="meta">{ctx.t(p["meta"])}</p>' if p.get("meta") else ""
    if wides and not side:
        # 넓은 그림만 있으면 네 칸을 두 줄로 나눠 글 높이를 줄인다: 왼쪽 문제·역할·한 일, 오른쪽 결과와 회사 연결 칸
        left = (f'<div class="four two"><dl>{head}</dl><div class="rc"><dl>{res}</dl>'
                f'{_box(ctx, p["link"], link_label)}</div></div>')
        return _page("ex wd", ctx, p, "경험", _with_wide(left, wides, ctx), sub)
    left = f'<div class="four"><dl>{head}{res}</dl>{_box(ctx, p["link"], link_label)}</div>'
    if wides:
        return _page("ex wd", ctx, p, "경험", _with_wide(left + _figs(side, ctx, 400, 260), wides, ctx), sub)
    figs_html = _figs(side, ctx, 500, 430)
    return _page("ex" + ("" if figs_html else " nofig"), ctx, p, "경험", left + figs_html, sub)


def _says(ctx, items):
    out = ""
    for i, it in enumerate(items, 1):
        n, text = (it.get("n", i), it.get("text", "")) if isinstance(it, dict) else (i, it)
        out += f'<div class="say"><span class="mk">{H.escape(str(n))}</span><div>{ctx.t(text)}</div></div>'
    return f'<div class="says">{out}</div>'


def _fig_and_side(cls, p, ctx, side, slot_h, tag):
    if is_wide(p["figure"]):
        return _page(cls + " wd", ctx, p, tag, _with_wide(side, [p["figure"]], ctx))
    return _page(cls, ctx, p, tag, _figs([p["figure"]], ctx, 640, slot_h) + side)


def r_company_problem(p, ctx):
    side = f'<div class="side">{_says(ctx, p["observations"])}{_box(ctx, p.get("why"), "왜 중요한가")}</div>'
    return _fig_and_side("pr", p, ctx, side, 470, "제안 · 직접 써 보고 찾은 문제")


def r_demo(p, ctx):
    kpis = "".join(f'<div class="kpi"><b>{ctx.t(k.get("name", ""))}</b><span>{ctx.t(k.get("how", ""))}</span></div>'
                   for k in p.get("kpis", []))
    kpis = f'<div><div class="lab">{ctx.t(p.get("kpis_label") or "볼 지표")}</div><div class="kpis">{kpis}</div></div>' if kpis else ""
    url = ""
    if p.get("url") or p.get("qr"):
        qr = ""
        if p.get("qr"):
            uri = load_image({"src": p["qr"]}, ctx.base, f"{ctx.no}쪽 QR", ctx.warn)[0]
            qr = f'<img src="{uri}" alt="">'
        url = f'<div class="url">{qr}<span>{ctx.t(p.get("url", ""))}</span></div>'
    side = f'<div class="side">{_says(ctx, p["steps"])}{kpis}{url}</div>'
    return _fig_and_side("dm", p, ctx, side, 450, "제안 · 만들어 본 해결안")


def r_business_flow(p, ctx):
    rows = p.get("rows") or ["이 단계에서 하는 일", "제가 볼 질문"]
    cols = ""
    for st in p["stages"]:
        cells = st.get("cells", [])
        if len(cells) != len(rows):
            raise InputError(f"{ctx.no}쪽: 단계 「{st.get('name', '')}」의 cells 수({len(cells)})가 rows 수({len(rows)})와 다릅니다")
        cs = "".join(f'<div class="c"><small>{ctx.t(r)}</small><p>{ctx.t(c)}</p></div>' for r, c in zip(rows, cells))
        cols += f'<div class="st"><h3>{ctx.t(st.get("name", ""))}</h3>{cs}</div>'
    body = (f'<div class="stages" style="grid-template-columns:repeat({len(p["stages"])},1fr)">{cols}</div>'
            f'{_box(ctx, p.get("takeaway"), "제가 할 일")}')
    tag = f"제가 보는 {ctx.company} 사업의 흐름" if ctx.company else "제가 보는 사업의 흐름"
    return _page("fl", ctx, p, tag, body)


def r_role_fit(p, ctx):
    tr = ""
    for r in p["rows"]:
        jd = f'<span>{ctx.t(r["jd"])}</span>' if r.get("jd") else ""
        ref = f' <em>{ctx.ref(r.get("ref"))}</em>' if r.get("ref") else ""
        tr += (f'<tr><td class="w"><b>{ctx.t(r.get("work", ""))}</b>{jd}</td><td class="a">{ctx.t(r.get("add", ""))}</td>'
               f'<td class="p">{ctx.t(r.get("proof", ""))}{ref}</td></tr>')
    heads = p.get("columns") or ["공고의 일", "제가 보탤 것", "해 본 비슷한 일"]
    th = "".join(f'<th{" class=a" if i == 1 else ""}>{ctx.t(h)}</th>' for i, h in enumerate(heads))
    body = (f'<table class="fit"><colgroup><col style="width:30%"><col style="width:38%"><col style="width:32%">'
            f'</colgroup><tr>{th}</tr>{tr}</table>')
    return _page("rf", ctx, p, "직무의 일과 제가 보탤 수 있는 것", body)


def r_closing(p, ctx):
    lines = "".join(f"<li>{ctx.t(x)}</li>" for x in p.get("lines", []))
    links = " · ".join(f'{ctx.t(k.get("label", ""))} {ctx.t(k.get("url", ""))}' for k in p.get("links", []))
    ct = " · ".join(x for x in (ctx.t(p.get("contact", "")), links) if x)
    body = (f'<ul>{lines}</ul>' if lines else "") + (f'<div class="ct">{ct}</div>' if ct else "")
    return _page("cl", ctx, p, "마무리", body)


RENDER = {"cover": r_cover, "summary": r_summary, "experience": r_experience,
          "company_problem": r_company_problem, "demo": r_demo, "business_flow": r_business_flow,
          "role_fit": r_role_fit, "closing": r_closing}

# 종류별 (꼭 있어야 하는 칸, 있어도 되는 칸)
SPEC = {
    "cover": (("headline", "name"), ("kicker", "name_en", "profile", "contact", "contents", "contents_label")),
    "summary": (("title", "items"), ("lead", "numbers")),
    "experience": (("title", "problem", "role", "did", "result", "link"),
                   ("from", "meta", "lead", "result_value", "figure", "figures")),
    "company_problem": (("title", "figure", "observations", "note"), ("lead", "why")),
    "demo": (("title", "figure", "steps"), ("lead", "kpis", "kpis_label", "url", "qr")),
    "business_flow": (("title", "stages"), ("lead", "rows", "takeaway")),
    "role_fit": (("title", "rows"), ("lead", "columns")),
    "closing": (("title",), ("lines", "contact", "links")),
}
COMMON = {"type", "id", "tag", "note"}
# 한 쪽에 하나의 요점만 남기려고 개수를 묶어 둔다
LIMITS = {("cover", "contents"): (0, 6), ("cover", "profile"): (0, 3), ("summary", "items"): (2, 5),
          ("summary", "numbers"): (0, 3), ("experience", "did"): (1, 4), ("experience", "figures"): (0, 2),
          ("company_problem", "observations"): (1, 4), ("demo", "steps"): (1, 4), ("demo", "kpis"): (0, 3),
          ("business_flow", "stages"): (2, 4), ("business_flow", "rows"): (1, 3), ("role_fit", "rows"): (2, 5),
          ("closing", "lines"): (0, 4), ("closing", "links"): (0, 3)}


def validate(doc):
    """입력 오류는 InputError로 멈추고, 고칠 만한 것은 경고 목록으로 돌려준다."""
    warns = []
    if not isinstance(doc, dict) or not isinstance(doc.get("pages"), list) or not doc["pages"]:
        raise InputError("portfolio.json에 pages 목록이 없습니다")
    meta = doc.get("meta", {})
    if not meta.get("company"):
        warns.append("meta.company가 비어 있습니다. 회사 연결 칸의 이름과 PDF 제목에 쓰입니다")
    ids = set()
    for i, p in enumerate(doc["pages"], 1):
        if not isinstance(p, dict) or p.get("type") not in SPEC:
            raise InputError(f"{i}쪽: type은 {', '.join(SPEC)} 가운데 하나여야 합니다")
        ty = p["type"]
        req, opt = SPEC[ty]
        miss = [k for k in req if not p.get(k)]
        if miss:
            raise InputError(f"{i}쪽({ty}): {', '.join(miss)} 칸이 비었습니다")
        extra = sorted(set(p) - set(req) - set(opt) - COMMON)
        if extra:
            warns.append(f"{i}쪽({ty}): 모르는 칸 {', '.join(extra)} 은 쓰지 않습니다(오타인지 확인)")
        for (t, k), (lo, hi) in LIMITS.items():
            if t == ty and k in p:
                n = len(p[k]) if isinstance(p[k], list) else -1
                if not lo <= n <= hi:
                    raise InputError(f"{i}쪽({ty}): {k}는 {lo}~{hi}개여야 합니다(지금 {n}). "
                                     "한 쪽에 요점 하나만 남기고 나머지는 덜어 내세요")
        if p.get("id"):
            if p["id"] in ids:
                raise InputError(f"{i}쪽: id {p['id']}가 두 번 나옵니다")
            ids.add(p["id"])
        if ty != "cover" and not is_sentence(p["title"]):
            warns.append(f"{i}쪽 제목이 결론 문장이 아닙니다. 제목만 읽어도 이야기가 이어지게 「~했습니다」로 써 보세요: {plain(p['title'])}")
        if ty == "experience" and not (p.get("figure") or p.get("figures")):
            warns.append(f"{i}쪽: 사진이나 화면이 없습니다. 사용자 파일에서 실물 근거를 찾아 넣으세요")
        for f in fig_list(p) if ty in ("experience", "company_problem", "demo") else []:
            if not isinstance(f, dict):
                continue
            odd = sorted(set(f) - FIG_KEYS)
            if odd:
                warns.append(f"{i}쪽 그림: 모르는 칸 {', '.join(odd)} 은 쓰지 않습니다(오타인지 확인)")
            if f.get("place") not in (None, "above", "below"):
                raise InputError(f"{i}쪽 그림: place는 above(글 위)나 below(글 아래)입니다. 받은 값: {f.get('place')!r}")
            if f.get("place") and not f.get("wide"):
                warns.append(f"{i}쪽 그림: place는 wide 그림에만 씁니다")
    for i, p in enumerate(doc["pages"], 1):
        refs = [it.get("ref") for it in p.get("items", []) + (p.get("rows", []) if p["type"] == "role_fit" else [])
                if isinstance(it, dict)]
        for r in refs:
            if r and r not in ids:
                raise InputError(f"{i}쪽: ref {r}에 해당하는 쪽 id가 없습니다")
    if not 3 <= len(doc["pages"]) <= 12:
        warns.append(f"쪽 수가 {len(doc['pages'])}쪽입니다. 지원 사이트의 쪽 수 한도를 확인하세요")
    return warns


CSS = """
@page{size:1280px 720px;margin:0}
:root{--ink:%(INK)s;--ink2:%(INK2)s;--ink3:%(INK3)s;--rule:%(RULE)s;--wash:%(WASH)s;
--acc:%(acc)s;--acct:%(acct)s;--accs:%(accs)s;--onacc:%(onacc)s}
*{box-sizing:border-box;margin:0;padding:0}
html,body{background:#fff}
body{color:var(--ink);font-family:%(FONT)s;font-size:20px;line-height:1.5;word-break:keep-all;overflow-wrap:break-word;
-webkit-font-smoothing:antialiased;-webkit-print-color-adjust:exact;print-color-adjust:exact;font-variant-numeric:tabular-nums}
b{font-weight:700}
.pg{width:1280px;height:720px;position:relative;overflow:hidden;break-after:page;page-break-after:always}
.pg:last-child{break-after:auto;page-break-after:auto}
.frame{position:absolute;left:56px;right:56px;top:40px;bottom:32px;display:flex;flex-direction:column}
.hd{display:flex;align-items:baseline;gap:16px;padding-bottom:10px;border-bottom:1.5px solid var(--ink);
font-size:15px;line-height:1.3;font-weight:600;color:var(--ink3)}
.hd .tag{color:var(--acct);font-weight:700}
.hd .no{margin-left:auto}
.t{margin-top:20px;font-size:32px;line-height:1.32;font-weight:700;letter-spacing:-.02em}
.t b{color:var(--acct)}
.lead{margin-top:8px;font-size:20px;color:var(--ink2)}
.meta{margin-top:6px;font-size:17px;color:var(--ink3)}
.bd{flex:1 1 0;min-height:0;margin-top:24px;display:flex;gap:40px}
.note{flex:none;margin-top:12px;font-size:14px;line-height:1.4;color:var(--ink3)}
.box{background:var(--accs);border-left:5px solid var(--acc);padding:14px 18px}
.box .lb{font-size:16px;font-weight:700;color:var(--acct);line-height:1.3}
.box p{margin-top:4px;font-size:20px;line-height:1.5;font-weight:600}
.lab{font-size:16px;font-weight:700;color:var(--ink3);margin-bottom:6px}
.figs{flex:none;display:flex;flex-direction:column;gap:16px;min-height:0}
.fig{flex:1 1 0;min-height:0;display:flex;flex-direction:column}
.fig .shot{display:block;width:100%%;height:auto;min-height:0;flex:0 1 auto}
.fig figcaption{flex:none;margin-top:8px;font-size:16px;line-height:1.4;color:var(--ink2)}
.ex .figs{width:43%%}
.four{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:16px}
.four dl{display:grid;grid-template-columns:60px 1fr;gap:12px 16px;align-content:start}
.four dt{align-self:start;margin-top:3px;padding:2px 0;border-radius:4px;background:var(--ink);color:#fff;font-size:16px;
font-weight:700;text-align:center;line-height:1.5}
.four dd{font-size:20px;line-height:1.5}
.four ul{list-style:none}
.four li{position:relative;padding-left:16px}
.four li+li{margin-top:4px}
.four li::before{content:"";position:absolute;left:2px;top:.72em;width:6px;height:6px;border-radius:50%%;background:var(--ink3)}
.four .res{font-weight:700}
.four .big{display:block;font-size:40px;line-height:1.15;font-weight:800;color:var(--acct);letter-spacing:-.02em}
.four .box{margin-top:auto}
.pr .figs,.dm .figs{width:56%%}
.wd .bd{flex-direction:column;gap:18px}
.wd .row{flex:none;display:flex;gap:40px;min-height:0}
.wd .figs.wide{width:100%%;flex:1 1 0;min-height:0}
.wd .row .figs{width:34%%}
.four.two{flex-direction:row;gap:36px}
.four.two>dl{flex:1.3 1 0;min-width:0}
.four.two .rc{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:16px}
.wd .side{flex-direction:row;gap:32px}
.wd .side>*{flex:1 1 0;min-width:0}
.wd .side .box,.wd .url{margin-top:0}
.side{flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:20px}
.says{display:flex;flex-direction:column;gap:14px}
.say{display:grid;grid-template-columns:30px 1fr;gap:12px;font-size:20px;line-height:1.5}
.mk{display:flex;align-items:center;justify-content:center;width:30px;height:30px;border-radius:50%%;
background:var(--acc);color:var(--onacc);font-size:16px;font-weight:700;line-height:1}
.side .box{margin-top:auto}
.kpis{border-top:1.5px solid var(--ink)}
.kpi{padding:9px 0;border-bottom:1px solid var(--rule)}
.kpi b{display:block;font-size:19px;line-height:1.4}
.kpi span{display:block;font-size:17px;line-height:1.45;color:var(--ink2)}
.url{margin-top:auto;display:flex;align-items:center;gap:14px;font-size:16px;color:var(--ink2)}
.url img{width:88px;height:88px;flex:none}
.sm .bd{gap:48px}
.items{flex:1 1 0;min-width:0;display:flex;flex-direction:column;border-top:1.5px solid var(--ink)}
.it{flex:1 1 auto;display:grid;grid-template-columns:48px 1fr auto;gap:0 16px;padding:18px 0;border-bottom:1px solid var(--rule);align-items:baseline;align-content:center}
.it .n{font-size:24px;font-weight:800;color:var(--acct)}
.it b{display:block;font-size:24px;line-height:1.35}
.it span{display:block;margin-top:4px;font-size:18px;line-height:1.45;color:var(--ink2)}
.it .p{margin:0;font-size:15px;color:var(--ink3);white-space:nowrap}
.nums{flex:none;width:300px;display:flex;flex-direction:column;justify-content:center;gap:30px;padding-left:40px;border-left:1px solid var(--rule)}
.num b{display:block;font-size:46px;line-height:1.1;font-weight:800;color:var(--acct);letter-spacing:-.02em}
.num span{display:block;margin-top:6px;font-size:17px;line-height:1.4;color:var(--ink2)}
.fl .bd{flex-direction:column;gap:20px}
.stages{flex:1 1 0;min-height:0;display:grid;gap:16px}
.st{display:flex;flex-direction:column;min-width:0}
.st h3{background:var(--acc);color:var(--onacc);font-size:20px;line-height:1.35;font-weight:700;padding:10px 14px}
.st .c{flex:1 1 0;padding:14px 2px;border-bottom:1px solid var(--rule)}
.st .c small{display:block;font-size:15px;font-weight:700;color:var(--ink3);line-height:1.3}
.st .c p{margin-top:6px;font-size:19px;line-height:1.5}
table.fit{width:100%%;height:100%%;border-collapse:collapse;table-layout:fixed}
.fit th{height:1px;text-align:left;font-size:16px;font-weight:700;color:var(--ink3);padding:0 20px 10px 0;border-bottom:1.5px solid var(--ink)}
.fit th.a{padding-left:16px}
.fit td{padding:16px 20px 16px 0;border-bottom:1px solid var(--rule);vertical-align:middle;font-size:19px;line-height:1.5}
.fit td.w b{display:block;font-size:20px}
.fit td.w span{display:block;margin-top:4px;font-size:16px;color:var(--ink2);line-height:1.4}
.fit td.a{background:var(--accs);padding-left:16px;font-weight:600}
.fit td.p{color:var(--ink2);padding-left:20px}
.fit th:last-child{padding-left:20px}
.fit td.p em{font-style:normal;font-size:16px;color:var(--ink3);white-space:nowrap}
.cl .t{font-size:40px;margin-top:48px}
.cl .bd{flex-direction:column;gap:0}
.cl ul{list-style:none;display:flex;flex-direction:column;gap:14px}
.cl li{position:relative;padding-left:22px;font-size:21px;line-height:1.5}
.cl li::before{content:"";position:absolute;left:0;top:.35em;width:5px;height:.85em;background:var(--acc)}
.cl .ct{margin-top:auto;font-size:18px;color:var(--ink2)}
.cv{display:grid;grid-template-columns:1fr 460px;height:100%%}
.cv.one{grid-template-columns:1fr}
.cv .l{padding:72px 56px 52px 72px;display:flex;flex-direction:column;min-width:0}
.cv .kick{font-size:18px;font-weight:700;color:var(--acct)}
.cv h1{margin-top:22px;font-size:46px;line-height:1.3;font-weight:800;letter-spacing:-.025em}
.cv h1 b{color:var(--acct)}
.cv .bar{width:64px;height:6px;margin-top:30px;background:var(--acc)}
.cv .who{margin-top:auto;font-size:28px;font-weight:800;line-height:1.3}
.cv .who small{margin-left:12px;font-size:17px;font-weight:600;color:var(--ink3)}
.cv .prof{margin-top:10px;font-size:17px;line-height:1.55;color:var(--ink2)}
.cv .ct{margin-top:6px;font-size:16px;color:var(--ink3)}
.cv .r{background:var(--accs);padding:72px 44px 52px;display:flex;flex-direction:column;min-width:0}
.cv .r h4{font-size:16px;font-weight:700;color:var(--acct);margin-bottom:6px}
.cv .r div{padding:20px 0;border-top:1px solid var(--rule)}
.cv .r b{display:block;font-size:22px;line-height:1.35}
.cv .r i{display:block;margin-top:6px;font-style:normal;font-size:18px;line-height:1.45;color:var(--ink2)}
"""

# 점검 스크립트. 점검용 사본에만 넣고 PDF용 HTML에는 넣지 않는다. 쪽마다 찾는 것:
#  over  틀(.chk) 밖으로 넘친 글과 그림
#  overlap  이웃한 칸끼리 겹친 글. 칸마다 실제로 보이는 것(글 줄, 그림, 바탕색이나 테두리가 있는 상자)의
#           범위를 재고, 같은 부모 아래 이웃 칸의 범위와 겹치는지 본다. 본문이 칸 높이를 넘어 각주 위에 그려지는 일을 잡는다
#  out  쪽(1280×720) 밖으로 나가 잘린 글과 그림
#  small  14px보다 작은 글씨
#  scale  원본 픽셀보다 MIN_IMG_SCALE배 넘게 줄어 그려진 그림(data-photo가 있는 사진은 뺀다)
CHECK_JS = """(async()=>{try{await document.fonts.ready}catch(e){}
const MIN=%(min)s,MINSCALE=%(scale)s,TOL=3,out=[];
const own=el=>[...el.childNodes].some(n=>n.nodeType===3&&n.textContent.trim());
const name=el=>((el.textContent||'').trim().replace(/\\s+/g,' ').slice(0,24))||el.getAttribute('aria-label')||'그림';
const hit=(a,b)=>Math.min(a.right,b.right)-Math.max(a.left,b.left)>TOL&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>TOL;
const shown=el=>el.getClientRects().length>0;
const skipBox=el=>{const d=getComputedStyle(el).display;return d==='none'||d==='contents'||d.startsWith('table-column')};
const grow=(e,q)=>{if(!q)return e;if(!e)return{left:q.left,top:q.top,right:q.right,bottom:q.bottom};
 e.left=Math.min(e.left,q.left);e.top=Math.min(e.top,q.top);e.right=Math.max(e.right,q.right);e.bottom=Math.max(e.bottom,q.bottom);return e};
const painted=el=>{const cs=getComputedStyle(el);
 if(!/rgba\\(\\d+, \\d+, \\d+, 0\\)|transparent/.test(cs.backgroundColor))return true;
 return['Top','Right','Bottom','Left'].some(s=>parseFloat(cs['border'+s+'Width'])>0&&cs['border'+s+'Style']!=='none')};
const visMemo=new Map();
function vis(el){if(visMemo.has(el))return visMemo.get(el);let e=null;
 const tag=el.tagName.toLowerCase();
 if(shown(el)&&!skipBox(el)){
  if(tag==='svg'||tag==='img'||painted(el))e=grow(e,el.getBoundingClientRect());
  if(tag!=='svg'&&tag!=='img'){
   for(const n of el.childNodes){if(n.nodeType===3&&n.textContent.trim()){const rg=document.createRange();rg.selectNodeContents(n);
    for(const q of rg.getClientRects())if(q.width&&q.height)e=grow(e,q)}}
   for(const c of el.children)e=grow(e,vis(c))}}
 visMemo.set(el,e);return e}
function culprit(el,box){for(const c of [el,...el.querySelectorAll('*')]){const t=c.tagName.toLowerCase();
  if(c.closest('svg')&&t!=='svg')continue;
  if(t==='svg'||t==='img'){if(hit(c.getBoundingClientRect(),box))return name(c);continue}
  for(const n of c.childNodes){if(n.nodeType===3&&n.textContent.trim()){const rg=document.createRange();rg.selectNodeContents(n);
   for(const q of rg.getClientRects())if(hit(q,box))return n.textContent.trim().replace(/\\s+/g,' ').slice(0,24)}}}
 return name(el)}
document.querySelectorAll('section.pg').forEach((pg,i)=>{
 const r={page:i+1,over:[],overlap:[],out:[],small:[],scale:[]},seen=new Set(),pr=pg.getBoundingClientRect();
 pg.querySelectorAll('.chk').forEach(f=>{const fr=f.getBoundingClientRect();
  f.querySelectorAll('*').forEach(el=>{const sv=el.closest('svg');if(sv&&sv!==el)return;
   if(!(own(el)||el.tagName.toLowerCase()==='svg'||el.tagName==='IMG'))return;
   const b=el.getBoundingClientRect();if(!b.width&&!b.height)return;
   if(b.bottom>fr.bottom+2||b.right>fr.right+2||b.left<fr.left-2||b.top<fr.top-2){
    const s=(el.textContent||'').trim().slice(0,30)||'그림';if(!seen.has(s)){seen.add(s);r.over.push(s)}}})});
 pg.querySelectorAll('*').forEach(el=>{const sv=el.closest('svg');if(sv&&sv!==el)return;
  if(!(own(el)||el.tagName.toLowerCase()==='svg'||el.tagName==='IMG'))return;
  const b=el.getBoundingClientRect();if(!b.width&&!b.height)return;
  if(b.bottom>pr.bottom+1||b.right>pr.right+1||b.left<pr.left-1||b.top<pr.top-1)r.out.push(name(el))});
 [pg,...pg.querySelectorAll('*')].forEach(par=>{if(par.closest('svg')||!shown(par))return;
  const kids=[...par.children].filter(c=>shown(c)&&!skipBox(c));
  for(let a=0;a<kids.length;a++)for(let b=a+1;b<kids.length;b++){
   const ea=grow(grow(null,kids[a].getBoundingClientRect()),vis(kids[a])),eb=grow(grow(null,kids[b].getBoundingClientRect()),vis(kids[b]));
   if(hit(ea,eb)){const k=culprit(kids[a],eb)+' / '+culprit(kids[b],ea);if(!seen.has(k)){seen.add(k);r.overlap.push(k)}}}});
 pg.querySelectorAll('*').forEach(el=>{if(el.closest('svg')||!own(el))return;
  const fs=parseFloat(getComputedStyle(el).fontSize);
  if(fs<MIN-0.01)r.small.push(fs+'px '+el.textContent.trim().slice(0,20))});
 pg.querySelectorAll('svg.shot[data-nat]').forEach(sv=>{if(sv.hasAttribute('data-photo'))return;
  const b=sv.getBoundingClientRect(),vb=sv.viewBox.baseVal,nat=parseFloat(sv.getAttribute('data-nat'));
  if(!b.width||!vb||!vb.width||!nat)return;
  const w=Math.min(b.width,b.height*vb.width/vb.height),s=w/nat;
  if(s<MINSCALE)r.scale.push({name:sv.getAttribute('aria-label')||'그림',scale:Math.round(s*100)/100})});
 out.push(r)});
document.body.setAttribute('data-check',JSON.stringify(out));})();"""


def build(doc, base, accent=None):
    """HTML과 쪽별 글을 만든다. 돌려주는 값: dict(html, title, text, page_texts, warnings)."""
    warns = validate(doc)
    meta = doc.get("meta", {})
    pal = palette(accent or meta.get("accent") or DEFAULT_ACCENT)
    refs = {p["id"]: i for i, p in enumerate(doc["pages"], 1) if p.get("id")}
    ctx = Ctx(Path(base), meta, pal, refs)
    ctx.warnings = warns
    sections = []
    for i, p in enumerate(doc["pages"], 1):
        ctx.start(i)
        sections.append(RENDER[p["type"]](p, ctx))
    cover = next((p for p in doc["pages"] if p["type"] == "cover"), {})
    title = meta.get("title") or " ".join(x for x in (
        f'{cover.get("name", "")} 포트폴리오'.strip(), "—", meta.get("company", ""), meta.get("role", "")) if x)
    author = doc_author(doc)
    css = CSS % dict(INK=INK, INK2=INK2, INK3=INK3, RULE=RULE, WASH=WASH, FONT=FONT_STACK, **pal)
    who = f'<meta name="author" content="{H.escape(author)}">' if author else ""
    html = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{H.escape(title)}</title>{who}'
            f'<style>{css}</style></head><body>{"".join(sections)}</body></html>')
    page_texts = ["\n".join(t) for t in ctx.page_texts]
    return {"html": html, "title": title, "author": author, "page_texts": page_texts, "warnings": ctx.warnings,
            "text": title + "\n\n" + "\n\n".join(page_texts) + "\n"}


def term_re(term):
    """가릴 말을 찾는 정규식. 띄어쓰기와 영문 대소문자는 무시하고, 영문·숫자로 끝나는 말은 낱말 경계를 본다
    (「GNA」는 「GNA는」을 잡지만 「GNAX」는 잡지 않는다). resume, claims_lint와 같은 규칙이다."""
    chars = [c for c in str(term) if not c.isspace()]
    if not chars:
        return None
    word = lambda c: c.isascii() and c.isalnum()
    return re.compile(("(?<![A-Za-z0-9])" if word(chars[0]) else "") + r"\s*".join(re.escape(c) for c in chars) +
                      ("(?![A-Za-z0-9])" if word(chars[-1]) else ""), re.I)


def share_rules(e):
    """경험 하나의 공개 규칙: (보여 줄 소속, 가릴 말 목록, 이 경험의 글에서 가릴 소속 낱말, 새 칸을 썼는지).
    - mask나 public_where가 있으면 그 두 칸만 따른다. public_where가 비어 있으면 where를 그대로 보여 주고,
      채워 있으면 where 대신 보여 주며 where의 첫 낱말(회사 이름)을 이 경험의 글에서 가린다.
    - 두 칸이 없고 share가 anonymize면 예전대로 where를 빼고 where의 첫 낱말을 가린다. resume와 같은 규칙이다."""
    where = str(e.get("where") or "").strip()
    org = where.split()[0] if where.split() else ""
    org = org if len(org) >= 2 else ""
    if "mask" in e or "public_where" in e:
        mask = e.get("mask") or []
        mask = [str(x).strip() for x in (mask if isinstance(mask, list) else [mask]) if str(x).strip()]
        pw = str(e.get("public_where") or "").strip()
        hide = [org] if pw and org and org not in pw else []
        return (pw or where), mask, hide, True
    if e.get("share") == "anonymize":
        return "", [], [org] if org else [], False
    return where, [], [], False


def check_sources(doc, page_texts, exp_path, title=""):
    """경험 은행의 share, mask, public_where와 맞춘다. private이 들어갔거나 가릴 말이 남았으면 InputError.
    mask에 적은 말은 문서 전체(제목 속성, 모든 쪽)에서 찾고, 소속 낱말은 그 경험의 쪽에서만 찾는다."""
    try:
        data = json.loads(Path(exp_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise InputError(f"experiences.json을 읽지 못했습니다: {e}")
    by = {e.get("id"): e for e in data.get("experiences", []) if isinstance(e, dict)}
    warns, masks = [], []
    for i, p in enumerate(doc["pages"], 1):
        fid = p.get("from")
        if not fid:
            if p.get("type") == "experience":
                warns.append(f"{i}쪽: from이 없어 경험 은행과 맞춰 보지 못했습니다")
            continue
        e = by.get(fid)
        if e is None:
            warns.append(f"{i}쪽: 경험 은행에 {fid}가 없습니다")
            continue
        if e.get("share", "ok") == "private":
            raise InputError(f"{i}쪽: {fid}는 share가 private입니다. 외부에 내는 문서에 쓰지 않습니다")
        shown, mask, hide, structured = share_rules(e)
        for w in hide:
            if term_re(w).search(page_texts[i - 1]):
                instead = f"「{shown}」처럼 public_where대로 바꿔 쓰세요" if structured else "「IT 서비스 회사」처럼 바꿔 쓰세요"
                raise InputError(f"{i}쪽: {fid}는 소속을 가려야 하는 경험인데 「{w}」가 그대로 있습니다. {instead}")
        masks += [(m, fid) for m in mask]
        if (mask or hide) and fig_list(p):
            warns.append(f"{i}쪽: 가릴 말이 있는 경험입니다. 화면 속 회사·고객·사내 시스템 이름을 그림 mask로 칠했는지 눈으로 확인하세요")
    for m, fid in masks:
        rx = term_re(m)
        where = (["PDF 제목"] if rx.search(title) else []) + [f"{k}쪽" for k, t in enumerate(page_texts, 1) if rx.search(t)]
        if where:
            raise InputError(f"{', '.join(where)}: 「{m}」는 {fid}의 mask에 적은 가릴 말입니다. 지우거나 바꿔 쓰세요")
    return warns


# ── Chrome ─────────────────────────────────────────────────────
def find_chrome(explicit=None):
    if explicit:
        p = Path(explicit).expanduser()
        return str(p) if p.is_file() else shutil.which(explicit)
    cands = [os.environ.get("CHROME_PATH"),
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
             str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
             "/Applications/Chromium.app/Contents/MacOS/Chromium",
             "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    cands += [shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                                        "microsoft-edge", "msedge", "chrome")]
    for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
        if root:
            cands += [str(Path(root) / "Google/Chrome/Application/chrome.exe"),
                      str(Path(root) / "Microsoft/Edge/Application/msedge.exe")]
    return next((c for c in cands if c and Path(c).is_file()), None)


def _flags(profile):
    f = ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
         "--disable-sync", "--disable-background-networking", "--disable-component-update", "--disable-default-apps",
         "--hide-scrollbars", "--mute-audio", f"--user-data-dir={profile}"]
    if hasattr(os, "geteuid") and os.geteuid() == 0:   # 리눅스 컨테이너에서 root로 돌 때
        f.append("--no-sandbox")
    return f


def print_pdf(chrome, html_path, out, timeout=120):
    """Chrome이 PDF를 쓰고도 끝나지 않을 때가 있어, 파일이 다 써지면 직접 끈다."""
    out = Path(out)
    if out.exists():
        out.unlink()
    with tempfile.TemporaryDirectory(prefix="kg-chrome-") as prof:
        cmd = [chrome, *_flags(prof), f"--print-to-pdf={out}", "--no-pdf-header-footer", "--print-to-pdf-no-header",
               "--virtual-time-budget=10000", Path(html_path).resolve().as_uri()]
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t0, last, stable = time.time(), -1, 0
        while time.time() - t0 < timeout:
            if proc.poll() is not None:
                break
            size = out.stat().st_size if out.exists() else 0
            stable = stable + 1 if size and size == last else 0
            last = size
            if stable >= 3 and b"%%EOF" in out.read_bytes()[-2048:]:
                break
            time.sleep(0.5)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError("Chrome이 PDF를 만들지 못했습니다")


def layout_check(chrome, html, tmpdir, timeout=90):
    """점검 스크립트를 넣은 사본을 Chrome에 열고 결과를 받는다. 받지 못하면 None."""
    chk = Path(tmpdir) / "check.html"
    js = CHECK_JS % {"min": MIN_FONT_PX, "scale": MIN_IMG_SCALE}
    chk.write_text(html.replace("</body>", f"<script>{js}</script></body>"), encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="kg-chrome-") as prof:
        cmd = [chrome, *_flags(prof), "--dump-dom", "--virtual-time-budget=10000", f"--window-size={PW},{PH}",
               chk.resolve().as_uri()]
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return None
    m = re.search(r'data-check="([^"]*)"', r.stdout.decode("utf-8", "replace"))
    return json.loads(H.unescape(m.group(1))) if m else None


def layout_issues(report):
    """점검 결과를 「고칠 것」 줄로 바꾼다."""
    issues = []
    for r in report or []:
        n = r["page"]
        if r.get("over"):
            issues.append(f'{n}쪽 넘침: ' + " / ".join(r["over"][:3]))
        for pair in r.get("overlap", [])[:3]:
            a, _, b = pair.partition(" / ")
            issues.append(f'{n}쪽 겹침: 「{a}」 부분과 「{b}」 부분이 겹쳐 그려집니다. 글을 덜어 내세요')
        if r.get("out"):
            issues.append(f'{n}쪽 밖으로 나가 잘린 글: ' + " / ".join(r["out"][:3]))
        if r.get("small"):
            issues.append(f'{n}쪽 {MIN_FONT_PX}px보다 작은 글씨: ' + " / ".join(r["small"][:3]))
        for s in r.get("scale", []):
            issues.append(f'{n}쪽 그림 「{s["name"]}」이 원본의 {s["scale"]:.2f}배로 줄어 캡처 속 글씨가 읽히지 않습니다. '
                          '"wide": true로 넓히거나 crop·zoom으로 좁혀 크게 쓰세요. 사진이면 "photo": true를 붙입니다')
    return issues


def pdf_info(path):
    """(쪽 수, 제목, 만든 사람). pdfinfo가 없으면 쪽 수만 대강 센다."""
    if shutil.which("pdfinfo"):
        r = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True)
        pages = re.search(r"^Pages:\s+(\d+)", r.stdout, re.M)
        title = re.search(r"^Title:\s+(.*)$", r.stdout, re.M)
        author = re.search(r"^Author:\s+(.*)$", r.stdout, re.M)
        return ((int(pages.group(1)) if pages else None), (title.group(1).strip() if title else None),
                (author.group(1).strip() if author else None))
    n = len(re.findall(rb"/Type\s*/Page(?![a-z])", Path(path).read_bytes()))
    return (n or None), None, None


def _pdf_text(s):
    return b"<FEFF" + str(s).encode("utf-16-be").hex().upper().encode() + b">"


def set_pdf_info(path, title, author):
    """PDF 정보 사전에 제목(Title)과 만든 사람(Author)을 적는다. Chrome은 제목만 넣고 만든 사람은 넣지 않는다.
    원본 뒤에 새 정보 사전과 상호 참조표를 덧붙이는 방식(증분 갱신)이라 쪽 내용은 건드리지 않는다.
    상호 참조표가 스트림인 PDF처럼 알아보지 못하는 구조면 손대지 않고 False를 돌려준다."""
    data = Path(path).read_bytes()
    ends = list(re.finditer(rb"startxref\s+(\d+)\s+%%EOF", data))
    if not ends:
        return False
    prev = int(ends[-1].group(1))
    if data[prev:prev + 4] != b"xref":
        return False
    t = data.rfind(b"trailer", prev, ends[-1].start())
    if t < 0:
        return False
    trailer = data[t:ends[-1].start()]
    size, root = re.search(rb"/Size\s+(\d+)", trailer), re.search(rb"/Root\s+(\d+\s+\d+\s+R)", trailer)
    if not size or not root:
        return False
    ids = re.search(rb"/ID\s*(\[[^\]]*\])", trailer)
    keep = b""
    old = re.search(rb"/Info\s+(\d+)\s+(\d+)\s+R", trailer)
    if old:
        body = re.search(rb"(?<![0-9])" + old.group(1) + rb"\s+" + old.group(2) + rb"\s+obj\s*<<(.*?)>>\s*endobj", data, re.S)
        # PDF 문자열에는 \( \) 같은 이스케이프와 한 겹의 짝 맞은 괄호가 들어갈 수 있다(Chrome의 Creator가 그렇다)
        pstr = rb"\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)"
        for key in (b"Creator", b"Producer", b"CreationDate", b"ModDate"):
            m = re.search(rb"/" + key + rb"\s*(" + pstr + rb"|<[0-9A-Fa-f]*>)", body.group(1), re.S) if body else None
            if m:
                keep += b" /" + key + b" " + m.group(1)
    n = int(size.group(1))
    info = b"/Title " + _pdf_text(title) + (b" /Author " + _pdf_text(author) if author else b"") + keep
    if not data.endswith(b"\n"):
        data += b"\n"
    obj = b"%d 0 obj\n<< %s >>\nendobj\n" % (n, info)
    xref_at = len(data) + len(obj)
    tail = (b"xref\n%d 1\n%010d 00000 n \ntrailer\n<< /Size %d /Root %s /Info %d 0 R /Prev %d%s >>\nstartxref\n%d\n%%%%EOF\n"
            % (n, len(data), n + 1, root.group(1), n, prev, (b" /ID " + ids.group(1)) if ids else b"", xref_at))
    Path(path).write_bytes(data + obj + tail)
    return True


def doc_author(doc):
    cover = next((p for p in doc.get("pages", []) if isinstance(p, dict) and p.get("type") == "cover"), {})
    return str(doc.get("meta", {}).get("author") or cover.get("name") or "").strip()


def default_pdf_name(doc):
    """「<만든 사람>_포트폴리오_<회사>.pdf」. 둘 중 하나라도 없으면 None."""
    who, company = doc_author(doc), str(doc.get("meta", {}).get("company") or "").strip()
    if not who or not company:
        return None
    safe = lambda s: re.sub(r'[\\/:*?"<>|\s]+', "", s)
    return f"{safe(who)}_포트폴리오_{safe(company)}.pdf"


def main(argv=None):
    ap = argparse.ArgumentParser(description="portfolio.json으로 16:9 포트폴리오 PDF를 만든다")
    ap.add_argument("json", nargs="?", help="portfolio.json")
    ap.add_argument("-o", "--out", help="만들 PDF 경로나 폴더. 빼거나 폴더를 주면 「<만든 사람>_포트폴리오_<회사>.pdf」")
    ap.add_argument("--html", help="PDF로 바꾸기 전 HTML을 남길 경로")
    ap.add_argument("--text", help="쪽에 보이는 글만 뽑아 남길 경로(문체·숫자·회사 이름 검사용)")
    ap.add_argument("--experiences", help="경험 은행(experiences.json). share 값을 맞춰 본다")
    ap.add_argument("--accent", help="강조색 하나(예: #1F5FBF). portfolio.json의 meta.accent보다 앞선다")
    ap.add_argument("--chrome", help="Chrome 실행 파일 경로")
    ap.add_argument("--no-check", action="store_true", help="넘침·겹침·작은 글씨·작게 줄어든 그림 자동 점검을 건너뛴다")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.json:
        ap.error("portfolio.json이 필요합니다")
    src = Path(a.json)
    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"portfolio.json을 읽지 못했습니다: {e}", file=sys.stderr)
        return 2
    try:
        res = build(doc, src.resolve().parent, a.accent)
        if a.experiences:
            res["warnings"] += check_sources(doc, res["page_texts"], a.experiences, res["title"])
        if not a.out or Path(a.out).is_dir():
            name = default_pdf_name(doc)
            if not name:
                raise InputError("파일 이름을 지으려면 meta.company와 표지 name(또는 meta.author)이 있어야 합니다. 아니면 -o로 경로를 주세요")
            a.out = str(Path(a.out or src.resolve().parent) / name)
    except InputError as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    for extra in (a.text, a.html):
        if extra:
            Path(extra).parent.mkdir(parents=True, exist_ok=True)
    if a.text:
        Path(a.text).write_text(res["text"], encoding="utf-8")
    chrome = find_chrome(a.chrome)
    if not chrome:
        if a.html:
            Path(a.html).write_text(res["html"], encoding="utf-8")
        print("Chrome을 찾지 못했습니다. Google Chrome이나 Chromium을 깔거나 --chrome으로 실행 파일 경로를 주세요.",
              file=sys.stderr)
        return 3
    issues = []
    with tempfile.TemporaryDirectory(prefix="kg-pf-") as tmp:
        html_path = Path(a.html) if a.html else Path(tmp) / "portfolio.html"
        html_path.write_text(res["html"], encoding="utf-8")
        if not a.no_check:
            report = layout_check(chrome, res["html"], tmp)
            if report is None:
                res["warnings"].append("자동 점검 결과를 받지 못했습니다. 썸네일로 넘침을 직접 보세요")
            issues = layout_issues(report)
        out = Path(a.out).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            print_pdf(chrome, html_path, out)
        except RuntimeError as e:
            print(str(e), file=sys.stderr)
            return 3
    if not set_pdf_info(out, res["title"], res["author"]):
        res["warnings"].append("PDF 속성에 만든 사람을 적지 못했습니다(알아보지 못하는 PDF 구조). 제목은 Chrome이 넣은 값입니다")
    pages, title, author = pdf_info(out)
    size = out.stat().st_size
    print(f"PDF: {out} ({pages or '?'}쪽, {size / 1024 / 1024:.2f}MB, {PW}×{PH}px)")
    print(f"PDF 제목 속성: {title if title is not None else res['title']}")
    print(f"PDF 만든 사람 속성: {author if author is not None else res['author']}")
    print("지원 사이트의 파일 크기와 쪽 수 한도는 공고나 접수 화면에서 확인하세요.")
    for w in res["warnings"]:
        print(f"경고: {w}")
    for s in issues:
        print(f"고칠 것: {s}")
    if not a.no_check:
        print("점검: 넘침, 겹침, 작은 글씨, 작게 줄어든 그림 없음" if not issues
              else f"점검: {len(issues)}건. 글씨를 줄이지 말고 내용을 덜어 내거나 그림을 넓히세요")
    return 1 if issues else 0


# ── 자체 시험 ──────────────────────────────────────────────────
def _png(w, h, rgb=(200, 210, 220)):
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return PNG_SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def selftest():
    # 색
    assert round(contrast("#000000", "#FFFFFF")) == 21
    pal = palette("#FFCD00")                       # 밝은 노랑은 글자용으로 어둡게, 위 글자는 검게
    assert contrast(pal["acct"], "#FFFFFF") >= 4.5 and pal["onacc"] == INK
    assert palette("#1F5FBF")["onacc"] == "#FFFFFF"
    try:
        palette("파랑")
        raise AssertionError("잘못된 색을 받아들였다")
    except InputError:
        pass
    # 글
    assert fmt("<a> & **굵게**\n둘째") == "&lt;a&gt; &amp; <b>굵게</b><br>둘째"
    assert plain("**숫자**로\n본다") == "숫자로 본다"
    assert is_sentence("목록에 올렸습니다") and is_sentence("올렸어요.") and not is_sentence("운영 자동화")
    # 그림 크기
    assert raster_size(_png(30, 20)) == (30, 20)
    assert raster_size(b"GIF89a" + struct.pack("<HH", 7, 9) + b"\x00" * 8) == (7, 9)
    jpg = (b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9 +
           b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 40, 64) + b"\x03" + b"\x00" * 9)
    assert raster_size(jpg) == (64, 40)
    assert raster_size(b"nope") is None
    assert svg_size('<svg xmlns="x" viewBox="0 0 1200 760">') == (1200.0, 760.0)
    assert svg_size('<svg width="300" height="200">') == (300.0, 200.0)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "a.png").write_bytes(_png(40, 20))
        (base / "b.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"></svg>')
        warns = []
        uri, size, box, nat = load_image({"src": "a.png"}, base, "시험", warns.append)
        assert uri.startswith("data:image/png;base64,") and tuple(size) == (40, 20) and box == (0, 0, 1, 1) and nat == 40
        uri, size, _, nat = load_image({"src": "b.svg"}, base, "시험", warns.append)
        assert uri.startswith("data:image/svg+xml;base64,") and size == (100.0, 50.0) and nat == 100.0
        for bad in ({"src": "b.svg", "mask": [[0, 0, .5, .5]]}, {"src": "없음.png"},
                    {"src": "https://example.com/a.png"}, {"src": "a.png", "crop": [.5, 0, .2, 1]},
                    {"src": "a.png", "crop": [0, 0, 1, 1], "zoom": {"x": .5, "y": .5, "scale": 2}},
                    {"src": "a.png", "zoom": {"x": .5, "y": .5, "scale": 0.5}}, {"src": "b.svg", "zoom": {"x": .5, "y": .5, "scale": 2}}):
            try:
                load_image(bad, base, "시험", warns.append)
                raise AssertionError(f"막아야 할 그림을 받아들였다: {bad}")
            except InputError:
                pass
        # [고침 1] zoom은 가운데와 배율로 범위를 정한다. 그림 밖으로 나가면 안쪽으로 민다
        assert zoom_box({"x": .5, "y": .5, "scale": 2}, "시험") == [.25, .25, .75, .75]
        assert zoom_box({"x": 0, "y": 1, "scale": 4}, "시험") == [0, .75, .25, 1]
        if _pil():                                   # 잘라 내기와 칠하기는 Pillow가 있을 때만
            uri, size, box, nat = load_image({"src": "a.png", "crop": [0, 0, .5, 1], "mask": [[0, 0, .1, .1]]},
                                             base, "시험", warns.append)
            assert tuple(size) == (20, 20) and box == (0, 0, .5, 1) and nat == 20
            _, size, box, nat = load_image({"src": "a.png", "zoom": {"x": .25, "y": .5, "scale": 2}}, base, "시험", warns.append)
            assert tuple(size) == (20, 10) and box == (0, .25, .5, .75) and nat == 20
        # 쪽 만들기
        doc = {"meta": {"company": "가나게임즈", "role": "사업PM", "accent": "#0E6B5C"}, "pages": [
            {"type": "cover", "headline": "첫 줄\n**강조**", "name": "홍길동", "contents": [{"head": "가", "line": "나"}]},
            {"type": "summary", "title": "요약했습니다", "items": [{"head": "하나", "ref": "e1"}, {"head": "둘"}],
             "numbers": [{"value": "지점 6곳", "label": "모은 지점"}]},
            {"type": "experience", "id": "e1", "from": "exp-a", "title": "목록에 올렸습니다", "problem": "문제",
             "role": "역할", "did": ["한 일"], "result": "결과", "link": "가나게임즈에서 쓸 곳",
             "figure": {"src": "a.png", "caption": "화면", "marks": [{"n": 1, "x": .5, "y": .5}],
                        "boxes": [{"x": .1, "y": .1, "w": .3, "h": .3}]}},
            {"type": "business_flow", "title": "네 단계라고 봅니다", "rows": ["하는 일"],
             "stages": [{"name": "고르기", "cells": ["해 본다"]}, {"name": "알리기", "cells": ["모은다"]}]},
            {"type": "role_fit", "title": "보탤 수 있습니다", "rows": [{"work": "소싱", "add": "표", "ref": "e1"},
                                                                {"work": "분석", "add": "지표"}]},
            {"type": "closing", "title": "고맙습니다", "lines": ["한 줄"], "links": [{"label": "GitHub", "url": "x"}]}]}
        res = build(doc, base)
        h = res["html"]
        assert h.count('<section class="pg') == 6 and "<title>홍길동 포트폴리오 — 가나게임즈 사업PM</title>" in h
        assert "<b>강조</b>" in h and "가나게임즈에서" in h and "제가 보는 가나게임즈 사업의 흐름" in h
        assert "3쪽" in h and "<circle" in h and "data:image/png;base64," in h
        assert "지점 6곳" in res["page_texts"][1] and "3쪽" not in res["text"]   # 쪽 번호는 글 뽑기에서 뺀다
        assert res["text"].startswith("홍길동 포트폴리오 — 가나게임즈 사업PM")
        assert "--acc:#0E6B5C" in h and "<script" not in h
        # 입력 오류
        for bad, word in ((dict(doc, pages=[{"type": "slide"}]), "type"),
                          (dict(doc, pages=[dict(doc["pages"][2], link="")]), "link"),
                          (dict(doc, pages=[dict(doc["pages"][2], did=["a"] * 5)]), "did"),
                          (dict(doc, pages=[dict(doc["pages"][1], items=[{"head": "a", "ref": "없음"}] * 2)]), "ref")):
            try:
                build(bad, base)
                raise AssertionError(f"막아야 할 입력을 받아들였다: {word}")
            except InputError as e:
                assert word in str(e), (word, str(e))
        w = validate(dict(doc, pages=[dict(doc["pages"][2], title="운영 자동화", oops=1)]))
        assert any("결론 문장" in x for x in w) and any("oops" in x for x in w)
        # 경험 은행과 맞추기
        exp = base / "experiences.json"
        exp.write_text(json.dumps({"experiences": [{"id": "exp-a", "where": "다라소프트 영업지원팀 인턴", "share": "private"}]}))
        try:
            check_sources(doc, res["page_texts"], exp)
            raise AssertionError("private 경험을 받아들였다")
        except InputError as e:
            assert "private" in str(e)
        exp.write_text(json.dumps({"experiences": [{"id": "exp-a", "where": "다라소프트 영업지원팀 인턴", "share": "anonymize"}]}))
        leaked = list(res["page_texts"])
        leaked[2] += "\n다라소프트에서"
        try:
            check_sources(doc, leaked, exp)
            raise AssertionError("가려야 할 이름을 놓쳤다")
        except InputError as e:
            assert "다라소프트" in str(e)
        assert any("mask" in x for x in check_sources(doc, res["page_texts"], exp))
        # [고침 3] mask와 public_where. 두 칸이 있으면 share_note 대신 이 칸만 따른다
        assert term_re("GNA").search("GNA는 쓰지") and not term_re("GNA").search("GNAX") and term_re("사내 도구").search("사내도구")
        assert share_rules({"where": "다라소프트 영업지원팀 인턴", "share": "anonymize"}) == ("", [], ["다라소프트"], False)
        assert share_rules({"where": "다라소프트 영업지원팀 인턴", "share": "anonymize", "mask": ["사아은행"]}) == \
            ("다라소프트 영업지원팀 인턴", ["사아은행"], [], True)
        assert share_rules({"where": "다라소프트 영업지원팀 인턴", "share": "anonymize", "public_where": "IT 서비스 회사 인턴"}) == \
            ("IT 서비스 회사 인턴", [], ["다라소프트"], True)
        assert share_rules({"where": "가나대학교 사진 동아리", "share": "ok"}) == ("가나대학교 사진 동아리", [], [], False)
        exp.write_text(json.dumps({"experiences": [{"id": "exp-a", "where": "다라소프트 영업지원팀 인턴", "share": "anonymize",
                                                    "share_note": "회사 이름은 써도 된다", "mask": ["사아은행", "주간보고 봇"],
                                                    "public_where": ""}]}, ensure_ascii=False))
        assert check_sources(doc, leaked, exp) is not None            # 회사 이름은 써도 된다(public_where가 비어 있음)
        for k, add in ((0, "사아은행 담당자와"), (3, "주간보고봇으로")):  # 가릴 말은 다른 쪽(표지, 사업 흐름)에 있어도 잡는다
            bad = list(res["page_texts"])
            bad[k] += "\n" + add
            try:
                check_sources(doc, bad, exp)
                raise AssertionError(f"mask를 놓쳤다: {add}")
            except InputError as e:
                assert f"{k + 1}쪽" in str(e) and "mask" in str(e), str(e)
        try:
            check_sources(doc, res["page_texts"], exp, title="사아은행 포트폴리오")
            raise AssertionError("PDF 제목의 mask를 놓쳤다")
        except InputError as e:
            assert "PDF 제목" in str(e)
        exp.write_text(json.dumps({"experiences": [{"id": "exp-a", "where": "다라소프트 영업지원팀 인턴", "share": "ok",
                                                    "public_where": "IT 서비스 회사 인턴"}]}, ensure_ascii=False))
        try:
            check_sources(doc, leaked, exp)
            raise AssertionError("public_where가 있는데 회사 이름을 놓쳤다")
        except InputError as e:
            assert "IT 서비스 회사 인턴" in str(e)
        # [고침 1] 넓은 그림과 그림 옵션
        (base / "wide.png").write_bytes(_png(2000, 200))
        ex = dict(doc["pages"][2], id=None, title="넓게 놓았습니다", figure={"src": "wide.png", "caption": "넓힌 그림", "wide": True})
        h_wide = build(dict(doc, pages=[ex]), base)["html"]
        assert 'class="pg ex wd"' in h_wide and 'class="four two"' in h_wide and 'class="figs wide"' in h_wide
        assert 'data-nat="2000"' in h_wide and 'preserveAspectRatio="xMinYMin meet"' in h_wide
        assert h_wide.index('class="row"') < h_wide.index('class="figs wide"')        # 기본은 글 아래
        h_top = build(dict(doc, pages=[dict(ex, figure=dict(ex["figure"], place="above"))]), base)["html"]
        assert h_top.index('class="figs wide"') < h_top.index('class="row"')
        two = dict(ex, figure=None, figures=[ex["figure"], {"src": "a.png", "caption": "옆 그림"}])
        h_two = build(dict(doc, pages=[two]), base)["html"]
        assert 'class="four two"' not in h_two and '<div class="row"><div class="four">' in h_two
        prob = {"type": "company_problem", "title": "첫 화면 밖에 있습니다", "note": "직접 봤습니다", "observations": ["하나"],
                "figure": {"src": "wide.png", "wide": True, "photo": True}}
        h_prob = build(dict(doc, pages=[prob]), base)["html"]
        assert 'class="pg pr wd"' in h_prob and 'data-photo="1"' in h_prob
        w = validate(dict(doc, pages=[dict(ex, figure={"src": "wide.png", "zoon": 2, "place": "above"})]))
        assert any("zoon" in x for x in w) and any("wide 그림에만" in x for x in w)
        try:
            build(dict(doc, pages=[dict(ex, figure=dict(ex["figure"], place="left"))]), base)
            raise AssertionError("place 오타를 받아들였다")
        except InputError as e:
            assert "place" in str(e)
        # [고침 5] 파일 이름과 PDF 속성
        assert doc_author(doc) == "홍길동" and default_pdf_name(doc) == "홍길동_포트폴리오_가나게임즈.pdf"
        assert doc_author(dict(doc, meta=dict(doc["meta"], author="Hong Gildong"))) == "Hong Gildong"
        assert default_pdf_name({"meta": {}, "pages": doc["pages"]}) is None
        assert res["author"] == "홍길동" and '<meta name="author" content="홍길동">' in h
        pdf = base / "mini.pdf"
        pdf.write_bytes(_mini_pdf())
        assert set_pdf_info(pdf, "홍길동 포트폴리오 — 가나게임즈", "홍길동")
        data = pdf.read_bytes()
        x = int(re.findall(rb"startxref\s+(\d+)", data)[-1])
        assert data[x:x + 4] == b"xref" and b"/Info 5 0 R" in data[x:] and b"/Prev " in data[x:]
        new = data[data.rfind(b"5 0 obj"):]
        assert _pdf_text("홍길동") in data and b"/Producer (test)" in new and b"/Creator (Moz \\(Mac\\) x)" in new, new
        if shutil.which("pdfinfo"):
            pages, title, author = pdf_info(pdf)
            assert (pages, title, author) == (1, "홍길동 포트폴리오 — 가나게임즈", "홍길동"), (pages, title, author)
            err = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stderr
            assert "Error" not in err, err
        (base / "junk.pdf").write_bytes(b"%PDF-1.7\n")
        assert set_pdf_info(base / "junk.pdf", "가", "나") is False
        # [고침 1, 2] 배치 점검: 겹침, 쪽 밖, 작게 줄어든 그림. Chrome이 있어야 한다
        assert layout_issues([{"page": 4, "over": [], "overlap": ["본문 / 각주"], "out": [], "small": [],
                               "scale": [{"name": "메일", "scale": 0.31}]}]) == [
            "4쪽 겹침: 「본문」 부분과 「각주」 부분이 겹쳐 그려집니다. 글을 덜어 내세요",
            '4쪽 그림 「메일」이 원본의 0.31배로 줄어 캡처 속 글씨가 읽히지 않습니다. "wide": true로 넓히거나 '
            'crop·zoom으로 좁혀 크게 쓰세요. 사진이면 "photo": true를 붙입니다']
        chrome = find_chrome()
        if chrome:
            narrow = dict(ex, figure={"src": "wide.png", "caption": "좁은 칸"})
            photo = dict(ex, figure={"src": "wide.png", "caption": "사진", "photo": True})
            full = build(dict(doc, pages=doc["pages"] + [narrow, ex, photo]), base)["html"]
            lis = "".join(f"<li>{n}째 줄은 칸 높이를 넘겨 아래 각주 위에 그려집니다</li>" for n in "첫둘셋넷다섯")
            overlap = (f'<section class="pg ex"><div class="frame chk"><div class="hd"><span class="tag">시험</span></div>'
                       f'<h2 class="t">겹침을 일부러 만든 쪽입니다</h2><div class="bd" style="flex:none;height:60px">'
                       f'<div class="four"><ul>{lis}</ul></div></div><p class="note">이 각주 위로 본문이 넘칩니다</p></div></section>')
            report = layout_check(chrome, full.replace("</body>", overlap + "</body>"), tmp)
            assert report and len(report) == 10, report
            for r in report[:6] + [report[7], report[8]]:   # 본보기 쪽, 넓힌 그림, 사진은 깨끗하다
                assert not layout_issues([r]), r
            assert [s["name"] for s in report[6]["scale"]] == ["좁은 칸"] and report[6]["scale"][0]["scale"] < 0.5, report[6]
            assert report[9]["overlap"] and not report[9]["over"], report[9]   # 틀 안이라 넘침으로는 못 잡던 겹침
        else:
            print("Chrome이 없어 배치 점검 시험은 건너뜀")
    assert find_chrome("/없는/경로/chrome") is None
    print("selftest ok")
    return 0


def _mini_pdf():
    """쪽 하나짜리 PDF(상호 참조표가 표 형식). PDF 속성 고치기 시험에 쓴다."""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] >>",
            b"<< /Title (old) /Producer (test) /Creator (Moz \\(Mac\\) x) >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, o)
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R /Info 4 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)


if __name__ == "__main__":
    sys.exit(main())
