#!/usr/bin/env python3
"""자유 양식 이력서 PDF 생성기. profile.json(과 경험 은행)으로 A4 1~2쪽 이력서를 만든다.

사용:
  python3 -I build_resume.py profile.json -o out.pdf [--experiences experiences.json] [--pick id1,id2]
         [--max-activities N] [--lang ko|en] [--personal] [--html out.html] [--text out.txt]
         [--accent "#1F5FBF"] [--chrome PATH]
  python3 -I build_resume.py --selftest

- 경험은 --pick에 적은 순서대로 넣는다. 없으면 share가 private이 아닌 경험을 앞에서부터 4개 넣는다.
- share가 private인 경험은 넣지 않는다. 경험에 mask나 public_where가 있으면 그 두 칸을 따른다:
  소속은 public_where(비어 있으면 where)를 보여 주고, mask에 적은 말이 이력서 어디에든 있으면 멈춘다.
  두 칸이 없고 share가 anonymize면 예전처럼 where(회사 이름)를 빼고 넣는다.
- profile의 복수전공·부전공(education[].double_major, minor), 교육 이수(training), 컴퓨터 활용(skills),
  어학 등급(languages[].level), 병역 계급(military.rank)도 있으면 넣는다.
- 학교 이름에 이미 든 「고등학교」, 역할에 이미 든 「인턴」처럼 앞 글과 겹치는 값은 다시 붙이지 않는다.
- --max-activities: 활동이 많아 쪽이 넘칠 때 앞에서부터 N건만 넣는다.
- 생년월일과 주소는 --personal을 줄 때만 넣는다(블라인드 채용 대비).
- --lang en은 머리글과 이름만 영문으로 바꾼다. 내용은 영문으로 옮긴 profile과 경험 파일을 따로 만들어 넣는다.
- --text: 이력서에 보이는 글만 뽑아 쓴다. 문체·숫자·회사 이름 검사는 이 파일로 한다.

종료 코드: 0 깨끗함, 1 2쪽을 넘음이나 영문판에 한글이 남음(PDF는 만든다), 2 입력 오류, 3 Chrome 문제.
"""
import argparse
import html as H
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_ACCENT = "#1F5FBF"
MAX_PICK = 4
FONT_STACK = ('"Pretendard Variable", Pretendard, "Apple SD Gothic Neo", "Noto Sans KR", '
              '"Noto Sans CJK KR", "Malgun Gothic", "Helvetica Neue", Arial, sans-serif')
HEAD = {
    "ko": {"education": "학력", "career": "경력", "projects": "주요 경험", "certs": "자격증·어학", "awards": "수상",
           "activities": "활동", "military": "병역", "gpa": "학점", "birth": "생년월일", "skills": "쓴 도구·역량",
           "training": "교육 이수", "tools": "컴퓨터 활용", "double_major": "복수전공", "minor": "부전공",
           "hours": "{}시간"},
    "en": {"education": "Education", "career": "Experience", "projects": "Projects", "certs": "Certifications & Languages",
           "awards": "Awards", "activities": "Activities", "military": "Military Service", "gpa": "GPA",
           "birth": "Date of birth", "skills": "Skills", "training": "Training", "tools": "Computer Skills",
           "double_major": "Double major", "minor": "Minor", "hours": "{} hours"},
}
PAIR_KEEP = 6      # 나란히 둔 두 칸이 이 줄 수 안쪽이면 한 덩어리로 쪽을 넘기고, 넘으면 위아래로 풀어 쪽을 채운다
KEEP_SMALL = 3     # 항목이 이 수 안쪽인 칸은 제목과 함께 한 쪽에 둔다


class InputError(Exception):
    pass


# ── 색 (portfolio 스킬과 같은 계산. 스킬끼리 import하지 않으려고 따로 둔다) ──
def _rgb(h):
    s = str(h).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", s):
        raise InputError(f"색 값을 읽지 못했습니다: {h!r} (예: #1F5FBF)")
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def _lum(rgb):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def text_color(accent):
    """흰 바탕에서 읽히도록(대비 4.5 이상) 강조색을 필요한 만큼 어둡게 한다."""
    rgb = _rgb(accent)
    for i in range(21):
        c = tuple(v * (1 - i * 0.05) for v in rgb)
        if 1.05 / (_lum(c) + 0.05) >= 4.5:
            break
    return "#%02X%02X%02X" % tuple(round(v) for v in c), "#%02X%02X%02X" % rgb


# ── 내용 ───────────────────────────────────────────────────────
def _span(a, b):
    a, b = (a or "").strip(), (b or "").strip()
    return f"{a}–{b}" if a and b else (f"{a}–" if a else b)


def _join(parts, sep=" "):
    """값을 이어 붙이되, 앞에 이미 들어 있는 값은 다시 붙이지 않는다(「가나고등학교 고등학교」, 「운영 인턴 · 인턴」)."""
    out = []
    for p in parts:
        p = str(p or "").strip()
        if p and not any(p.replace(" ", "") in q.replace(" ", "") for q in out):
            out.append(p)
    return sep.join(out)


def _items(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [s.strip() for s in str(v).split(",") if s.strip()] if "," in str(v) else ([str(v).strip()] if str(v).strip() else [])


def skill_groups(v):
    """컴퓨터 활용 칸을 [(묶음 이름, [항목])]로 바꾼다. 받는 모양:
    ["Excel", "Python"] · [{"name": "Excel", "category": "OA", "level": "고급"}] ·
    {"OA": ["Excel"], "언어": "Python"} · [{"group": "OA", "items": ["Excel"]}]"""
    groups = {}
    if isinstance(v, dict):
        for k, x in v.items():
            if _items(x):
                groups.setdefault(str(k).strip(), []).extend(_items(x))
    elif isinstance(v, list):
        for x in v:
            if isinstance(x, dict) and "items" in x:
                if _items(x["items"]):
                    groups.setdefault(str(x.get("group") or x.get("category") or "").strip(), []).extend(_items(x["items"]))
            elif isinstance(x, dict) and str(x.get("name", "")).strip():
                name = str(x["name"]).strip()
                lv = str(x.get("level") or "").strip()
                groups.setdefault(str(x.get("category") or x.get("group") or "").strip(), []).append(f"{name}({lv})" if lv else name)
            elif isinstance(x, str) and x.strip():
                groups.setdefault("", []).append(x.strip())
    elif isinstance(v, str) and v.strip():
        groups[""] = _items(v)
    return list(groups.items())


def term_re(term):
    """가릴 말을 찾는 정규식. portfolio, claims_lint와 같은 규칙이다: 띄어쓰기와 영문 대소문자는 무시하고,
    영문·숫자로 끝나는 말은 낱말 경계를 본다."""
    chars = [c for c in str(term) if not c.isspace()]
    if not chars:
        return None
    word = lambda c: c.isascii() and c.isalnum()
    return re.compile(("(?<![A-Za-z0-9])" if word(chars[0]) else "") + r"\s*".join(re.escape(c) for c in chars) +
                      ("(?![A-Za-z0-9])" if word(chars[-1]) else ""), re.I)


def share_rules(e):
    """경험 하나의 공개 규칙: (보여 줄 소속, 가릴 말 목록, 이 경험의 글에서 가릴 소속 낱말, 새 칸을 썼는지).
    portfolio 생성기와 같은 규칙이다."""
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


def pick_experiences(exps, pick, warn):
    by = {e.get("id"): e for e in exps if isinstance(e, dict)}
    if pick:
        out = []
        for i in pick:
            e = by.get(i)
            if e is None:
                raise InputError(f"경험 은행에 {i}가 없습니다")
            if e.get("share") == "private":
                raise InputError(f"{i}는 share가 private입니다. 외부에 내는 문서에 쓰지 않습니다")
            out.append(e)
        return out
    usable = [e for e in by.values() if e.get("share") != "private"]
    skipped = len(by) - len(usable)
    if skipped:
        warn(f"share가 private인 경험 {skipped}개는 넣지 않았습니다")
    if len(usable) > MAX_PICK:
        warn(f"경험이 {len(usable)}개라 앞의 {MAX_PICK}개만 넣었습니다. 공고에 맞는 것을 --pick으로 고르세요")
    return usable[:MAX_PICK]


class Doc:
    def __init__(self):
        self.lines, self.warnings = [], []

    def t(self, s):
        s = "" if s is None else str(s).strip()
        if s:
            self.lines.append(s)
        return H.escape(s, quote=False)


def entry(d, title, inline="", date="", sub="", bullets=(), results=(), tags="", plain=False):
    h = f'<div class="h{" p" if plain else ""}">{d.t(title)}' + (f"<span>{d.t(inline)}</span>" if inline else "") + "</div>"
    out = h + f'<div class="d">{d.t(date)}</div>'
    if sub:
        out += f'<div class="s">{d.t(sub)}</div>'
    lis = "".join(f"<li>{d.t(b)}</li>" for b in bullets if str(b).strip())
    lis += "".join(f'<li class="r">{d.t(r)}</li>' for r in results if str(r).strip())
    if lis:
        out += f"<ul>{lis}</ul>"
    if tags:
        out += f'<div class="k">{d.t(tags)}</div>'
    return f'<div class="e">{out}</div>'


def section(d, key, lang, entries):
    """(HTML, 항목 수). 항목이 적은 칸은 제목과 함께 한 쪽에 두고(keep), 긴 칸은 항목 사이에서 쪽을 넘긴다."""
    entries = [e for e in entries if e]
    if not entries:
        return "", 0
    cls = [] if key in ("career", "projects", "education", "training") else ["short"]
    if len(entries) <= KEEP_SMALL:
        cls.append("keep")
    c = f' class="{" ".join(cls)}"' if cls else ""
    return f'<section{c}><h2>{d.t(HEAD[lang][key])}</h2>{"".join(entries)}</section>', len(entries)


def pair(*secs):
    """짧은 칸 두 개는 나란히 둬서 자투리를 줄인다. 둘 다 PAIR_KEEP 줄 안쪽일 때만 한 덩어리로 묶고,
    하나라도 길면 위아래로 풀어 쪽 끝에서 나뉠 수 있게 한다. 묶음이 통째로 다음 쪽으로 밀려 앞 쪽이 비는 일을 막는다."""
    secs = [s for s in secs if s[0]]
    if len(secs) == 2 and all(n <= PAIR_KEEP for _, n in secs):
        return f'<div class="pair">{secs[0][0]}{secs[1][0]}</div>'
    return "".join(h for h, _ in secs)


def _filled(items, *keys):
    return [x for x in items or [] if isinstance(x, dict) and any(str(x.get(k, "")).strip() for k in keys)]


def _hours(h, L):
    h = str(h or "").strip()
    return L["hours"].format(h) if re.fullmatch(r"[\d,.]+", h) else h


def build(profile, experiences=None, pick=None, lang="ko", personal=False, accent=None, max_activities=None):
    if lang not in HEAD:
        raise InputError("--lang은 ko나 en입니다")
    if not isinstance(profile, dict) or not profile.get("name"):
        raise InputError("profile.json에 name이 없습니다")
    d = Doc()
    L = HEAD[lang]
    name = profile["name"] if isinstance(profile["name"], dict) else {"ko": profile["name"]}
    main_name = name.get(lang) or name.get("ko") or name.get("en") or ""
    other = name.get("en") if lang == "ko" else ""
    contact = [profile.get("phone"), profile.get("email")]
    if personal:
        contact += [f'{L["birth"]} {profile["birth"]}' if profile.get("birth") else "", profile.get("address")]
    links = profile.get("links") or {}
    contact += [v for v in (links.get("github"), links.get("portfolio")) if v]
    ct = "".join(f"<span>{d.t(c)}</span>" for c in contact if c and str(c).strip())
    head = (f'<header><h1>{d.t(main_name)}' + (f"<small>{d.t(other)}</small>" if other else "") +
            f'</h1><div class="ct">{ct}</div></header>')

    edu = []
    for e in _filled(profile.get("education"), "school"):
        major = str(e.get("major") or "")
        extra = []
        for key in ("double_major", "minor"):
            v = ", ".join(_items(e.get(key)))
            if v and v.replace(" ", "") not in major.replace(" ", ""):   # 전공 칸에 이미 합쳐 적었으면 다시 쓰지 않는다
                extra.append(f"{L[key]} {v}")
        if e.get("gpa") and e.get("gpa_max"):
            extra.append(f'{L["gpa"]} {e["gpa"]}/{e["gpa_max"]}')
        edu.append(entry(d, _join([e.get("school"), major, e.get("degree")]),
                         date=_join([_span(e.get("from"), e.get("to")), e.get("status")]), sub=" · ".join(extra)))
    car = [entry(d, e.get("org", ""), inline=_join([e.get("role"), e.get("type")], " · "),
                 date=_span(e.get("from"), e.get("to")))
           for e in _filled(profile.get("career"), "org")]

    projects, masks = [], []
    if experiences is not None:
        for e in pick_experiences(experiences, pick, d.warnings.append):
            shown, mask, hide, structured = share_rules(e)
            masks += [(m, e.get("id")) for m in mask]
            actions = list(e.get("actions", []))
            seen = [e.get("title", ""), e.get("role", "")] + actions[:3] + list(e.get("results", [])) + list(e.get("skills", []))
            body = " ".join(str(x) for x in ([e.get("title", "")] + actions + list(e.get("results", [])) if not structured else seen))
            for w in hide:
                if term_re(w).search(body):
                    msg = f"{e.get('id')}: 소속을 가려야 하는 경험인데 문장에 「{w}」가 있습니다"
                    if structured:
                        raise InputError(msg + f". 「{shown}」처럼 public_where대로 바꿔 쓰세요")
                    d.warnings.append(msg)
            projects.append(entry(d, e.get("title", ""), inline=_join([shown, e.get("role")], " · "),
                                  date=e.get("when", ""), bullets=actions[:3], results=e.get("results", []),
                                  tags=f'{L["skills"]}: ' + ", ".join(e["skills"]) if e.get("skills") else ""))

    certs = [entry(d, c.get("name", ""), inline=c.get("issuer", ""), date=c.get("date", ""))
             for c in _filled(profile.get("certificates"), "name")]
    for g in _filled(profile.get("languages"), "test"):
        title = _join([g.get("test"), g.get("score")])
        lv = str(g.get("level") or "").strip()
        if lv and lv.replace(" ", "") not in title.replace(" ", ""):
            title = f"{title} ({lv})" if str(g.get("score") or "").strip() else _join([title, lv])
        certs.append(entry(d, title, date=g.get("date", "")))
    awards = [entry(d, a.get("name", ""), inline=a.get("org", ""), date=a.get("date", ""))
              for a in _filled(profile.get("awards"), "name")]
    training = [entry(d, t.get("name", ""), inline=_join([t.get("org"), _hours(t.get("hours"), L)], " · "),
                      date=_span(t.get("from"), t.get("to")))
                for t in _filled(profile.get("training") or profile.get("trainings"), "name")]
    tools = [entry(d, g, inline=", ".join(xs)) if g else entry(d, ", ".join(xs), plain=True)
             for g, xs in skill_groups(profile.get("skills") if profile.get("skills") is not None
                                       else profile.get("computer_skills"))]
    acts_all = _filled(profile.get("activities"), "name")
    if max_activities is not None and len(acts_all) > max_activities:
        d.warnings.append(f"활동 {len(acts_all)}건 가운데 앞의 {max_activities}건만 넣었습니다. 공고와 먼 활동이 앞에 있으면 profile 사본에서 순서를 바꾸세요")
        acts_all = acts_all[:max_activities]
    acts = [entry(d, a.get("name", ""), inline=_join([a.get("org"), a.get("desc")], " · "),
                  date=_span(a.get("from"), a.get("to"))) for a in acts_all]
    mil = profile.get("military") or {}
    mils = [entry(d, _join([mil.get("status"), mil.get("branch"), mil.get("rank")], " · "),
                  date=_span(mil.get("from"), mil.get("to")))] if mil.get("status") else []

    body = (head + section(d, "education", lang, edu)[0] + section(d, "career", lang, car)[0] +
            section(d, "projects", lang, projects)[0] +
            pair(section(d, "certs", lang, certs), section(d, "awards", lang, awards)) +
            pair(section(d, "training", lang, training), section(d, "tools", lang, tools)) +
            section(d, "activities", lang, acts)[0] + section(d, "military", lang, mils)[0])
    full = "\n".join(d.lines)
    for m, eid in masks:
        if term_re(m).search(full):
            raise InputError(f"「{m}」는 {eid}의 mask에 적은 가릴 말인데 이력서에 있습니다. 경험 사본이나 profile 사본에서 지우거나 바꿔 쓰세요")
    acct, acc = text_color(accent or DEFAULT_ACCENT)
    title = f"{main_name} {'Resume' if lang == 'en' else '이력서'}"
    html = (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{H.escape(title)}</title>'
            f'<style>{CSS % dict(acc=acc, acct=acct, FONT=FONT_STACK)}</style></head><body>{body}</body></html>')
    if lang == "en":
        hangul = [ln for ln in d.lines if re.search(r"[가-힣]", ln)]
        if hangul:
            d.warnings.append(f"영문 이력서에 한글이 {len(hangul)}줄 남았습니다. 예: {hangul[0][:30]}")
    return {"html": html, "title": title, "text": title + "\n\n" + full + "\n",
            "warnings": d.warnings, "hangul_left": lang == "en" and any(re.search(r"[가-힣]", x) for x in d.lines)}


CSS = """
@page{size:A4;margin:14mm 16mm 14mm}
:root{--ink:#16191D;--ink2:#454E59;--ink3:#6E7782;--rule:#D3D9DF;--acc:%(acc)s;--acct:%(acct)s}
*{box-sizing:border-box;margin:0;padding:0}
html,body{background:#fff}
body{font-family:%(FONT)s;font-size:10pt;line-height:1.5;color:var(--ink);word-break:keep-all;overflow-wrap:break-word;
-webkit-print-color-adjust:exact;print-color-adjust:exact;font-variant-numeric:tabular-nums}
header{padding-bottom:3.4mm;border-bottom:1.6pt solid var(--acc)}
h1{font-size:22pt;font-weight:800;letter-spacing:-.02em;line-height:1.2}
h1 small{margin-left:3mm;font-size:11pt;font-weight:600;color:var(--ink3);letter-spacing:0}
.ct{margin-top:2mm;font-size:9.5pt;color:var(--ink2)}
.ct span+span::before{content:" · ";color:var(--ink3)}
section{margin-top:4.6mm}
section.keep{break-inside:avoid;page-break-inside:avoid}
h2{font-size:11.5pt;font-weight:700;color:var(--acct);padding-bottom:1.2mm;margin-bottom:2.6mm;
border-bottom:.6pt solid var(--rule);break-after:avoid;page-break-after:avoid}
.e{display:grid;grid-template-columns:1fr auto;column-gap:6mm;break-inside:avoid;page-break-inside:avoid}
.e+.e{margin-top:2.6mm}
.short .e+.e{margin-top:1mm}
.e .h{font-size:10.5pt;font-weight:700;line-height:1.45}
.e .h.p{font-weight:500}
.e .h span{margin-left:2.2mm;font-size:9.5pt;font-weight:500;color:var(--ink2)}
.e .d{font-size:9.5pt;color:var(--ink3);white-space:nowrap;text-align:right;line-height:1.55}
.e .s{grid-column:1/-1;font-size:9.5pt;color:var(--ink2)}
.e ul{grid-column:1/-1;list-style:none;margin-top:.8mm}
.e li{position:relative;padding-left:4mm;color:var(--ink2)}
.e li::before{content:"";position:absolute;left:.9mm;top:.62em;width:1.3mm;height:1.3mm;border-radius:50%%;background:var(--ink3)}
.e li.r{color:var(--ink);font-weight:600}
.e li.r::before{background:var(--acc)}
.e .k{grid-column:1/-1;margin-top:.6mm;font-size:9pt;color:var(--ink3)}
.pair{display:grid;grid-template-columns:1fr 1fr;column-gap:9mm;break-inside:avoid;page-break-inside:avoid}
.pair>section:only-child{grid-column:1/-1}
"""


# ── Chrome (portfolio 스킬의 것과 같은 방식) ──────────────────────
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


def print_pdf(chrome, html_path, out, timeout=120):
    """Chrome이 PDF를 쓰고도 끝나지 않을 때가 있어, 파일이 다 써지면 직접 끈다."""
    out = Path(out)
    if out.exists():
        out.unlink()
    with tempfile.TemporaryDirectory(prefix="kg-chrome-") as prof:
        cmd = [chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--disable-sync", "--disable-background-networking", "--disable-component-update",
               "--disable-default-apps", f"--user-data-dir={prof}", f"--print-to-pdf={out}", "--no-pdf-header-footer",
               "--print-to-pdf-no-header", "--virtual-time-budget=10000", Path(html_path).resolve().as_uri()]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            cmd.insert(1, "--no-sandbox")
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


def page_count(path):
    if shutil.which("pdfinfo"):
        m = re.search(r"^Pages:\s+(\d+)", subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True).stdout, re.M)
        if m:
            return int(m.group(1))
    return len(re.findall(rb"/Type\s*/Page(?![a-z])", Path(path).read_bytes())) or None


def main(argv=None):
    ap = argparse.ArgumentParser(description="profile.json으로 자유 양식 이력서 PDF를 만든다")
    ap.add_argument("profile", nargs="?")
    ap.add_argument("-o", "--out")
    ap.add_argument("--experiences", help="경험 은행(experiences.json)")
    ap.add_argument("--pick", help="넣을 경험 id를 쉼표로(순서대로)")
    ap.add_argument("--max-activities", type=int, metavar="N", help="활동을 앞에서부터 N건만 넣는다(쪽이 넘칠 때)")
    ap.add_argument("--lang", default="ko", choices=["ko", "en"])
    ap.add_argument("--personal", action="store_true", help="생년월일과 주소도 넣는다")
    ap.add_argument("--html")
    ap.add_argument("--text")
    ap.add_argument("--accent")
    ap.add_argument("--chrome")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.profile or not a.out:
        ap.error("profile.json과 -o out.pdf가 필요합니다")
    try:
        profile = json.loads(Path(a.profile).read_text(encoding="utf-8"))
        exps = None
        if a.experiences:
            exps = json.loads(Path(a.experiences).read_text(encoding="utf-8")).get("experiences", [])
    except (OSError, json.JSONDecodeError) as e:
        print(f"파일을 읽지 못했습니다: {e}", file=sys.stderr)
        return 2
    try:
        pick = [x.strip() for x in a.pick.split(",") if x.strip()] if a.pick else None
        if pick and exps is None:
            raise InputError("--pick은 --experiences와 같이 씁니다")
        if a.max_activities is not None and a.max_activities < 0:
            raise InputError("--max-activities는 0 이상입니다")
        res = build(profile, exps, pick, a.lang, a.personal, a.accent, a.max_activities)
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
    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kg-cv-") as tmp:
        html_path = Path(a.html) if a.html else Path(tmp) / "resume.html"
        html_path.write_text(res["html"], encoding="utf-8")
        try:
            print_pdf(chrome, html_path, out)
        except RuntimeError as e:
            print(str(e), file=sys.stderr)
            return 3
    pages = page_count(out)
    print(f"PDF: {out} ({pages or '?'}쪽, {out.stat().st_size / 1024:.0f}KB, A4)")
    print(f"PDF 제목 속성: {res['title']}")
    for w in res["warnings"]:
        print(f"경고: {w}")
    bad = False
    if pages and pages > 2:
        print(f"고칠 것: {pages}쪽입니다. 경험 수를 줄이거나(--pick), 활동 수를 줄이거나(--max-activities), "
              "문장을 덜어 2쪽 안에 맞추세요")
        bad = True
    return 1 if bad or res["hangul_left"] else 0


def selftest():
    acct, acc = text_color("#FFCD00")
    assert acc == "#FFCD00" and acct != acc and 1.05 / (_lum(_rgb(acct)) + 0.05) >= 4.5
    assert _span("2019.03", "2025.02") == "2019.03–2025.02" and _span("2024.03", "") == "2024.03–"
    prof = {"name": {"ko": "홍길동", "en": "Hong Gildong"}, "birth": "2000-01-01", "phone": "010-0000-0000",
            "email": "gildong@example.com", "address": "가나시",
            "education": [{"school": "가나대학교", "major": "경영학", "degree": "학사", "from": "2019.03", "to": "2025.02",
                           "status": "졸업", "gpa": "3.7", "gpa_max": "4.5"}],
            "career": [{"org": "다라소프트", "role": "영업지원 인턴", "type": "인턴", "from": "2025.01", "to": "2025.06"}],
            "certificates": [{"name": "정보처리기사", "issuer": "한국산업인력공단", "date": "2024.06"}],
            "languages": [{"test": "TOEIC", "score": "850", "date": "2024.10"}],
            "military": {"status": "군필", "branch": "육군", "from": "2020.05", "to": "2021.11"},
            "awards": [{"name": "", "org": "", "date": ""}], "activities": [],
            "links": {"github": "https://github.com/example", "portfolio": ""}}
    exps = [{"id": "a", "title": "주간 <실적> 집계 시트", "where": "다라소프트 영업지원팀 인턴", "role": "시트 제작", "when": "2025",
             "actions": ["맞췄다", "모았다", "알려 주었다", "남겼다"], "results": ["지점 6곳의 실적이 한 시트에 모인다"], "skills": ["스프레드시트"],
             "share": "anonymize"},
            {"id": "b", "title": "비밀", "share": "private"},
            {"id": "c", "title": "동아리", "where": "가나대학교 동아리", "share": "ok"}]
    r = build(prof, exps)
    h = r["html"]
    assert "주간 &lt;실적&gt; 집계 시트" in h and "비밀" not in h and "동아리" in h
    assert "다라소프트 영업지원팀" not in h and "다라소프트" in h            # 가린 경험은 where를 빼지만 경력 칸은 남는다
    assert "남겼다" not in h and h.count("<li") == 4                       # 한 일은 3개까지, 결과는 모두
    assert "2000-01-01" not in h and "가나시" not in h and "수상" not in h  # 생년월일·주소는 --personal일 때만, 빈 칸은 안 그림
    assert "학점 3.7/4.5" in h and "<title>홍길동 이력서</title>" in h and "Hong Gildong" in h
    assert any("private" in w for w in r["warnings"])
    assert "지점 6곳의 실적이 한 시트에 모인다" in r["text"] and "<" not in r["text"].replace("<실적>", "")
    assert "2000-01-01" in build(prof, exps, personal=True)["html"]
    r2 = build(prof, exps, pick=["c", "a"])
    assert r2["html"].index("동아리") < r2["html"].index("주간 &lt;실적")
    for bad in (["b"], ["없음"]):
        try:
            build(prof, exps, pick=bad)
            raise AssertionError(f"막아야 할 선택을 받아들였다: {bad}")
        except InputError:
            pass
    exps[0]["actions"] = ["다라소프트 양식을 고쳤다"]
    assert any("가려야" in w for w in build(prof, exps)["warnings"])
    en = build(prof, exps, lang="en")
    assert "<h2>Education</h2>" in en["html"] and "<title>Hong Gildong Resume</title>" in en["html"]
    assert en["hangul_left"] and any("한글" in w for w in en["warnings"])
    try:
        build({"phone": "1"})
        raise AssertionError("이름 없는 profile을 받아들였다")
    except InputError:
        pass
    # [고침 4] 겹치는 말 빼기
    assert _join(["가나외국어고등학교", "", "고등학교"]) == "가나외국어고등학교"
    assert _join(["운영 인턴", "인턴"], " · ") == "운영 인턴" and _join(["가나대학교", "경영학", "학사"]) == "가나대학교 경영학 학사"
    p2 = dict(prof, education=prof["education"] + [{"school": "가나외국어고등학교", "degree": "고등학교", "status": "졸업"}])
    h2 = build(p2)["html"]
    assert "고등학교 고등학교" not in h2 and "가나외국어고등학교" in h2 and "영업지원 인턴 · 인턴" not in h2
    assert "<span>영업지원 인턴</span>" in h2
    # [고침 4] 복수전공·부전공, 교육 이수, 컴퓨터 활용, 어학 등급, 병역 계급
    p3 = dict(prof, education=[dict(prof["education"][0], double_major="컴퓨터공학", minor=["통계학"])],
              training=[{"name": "데이터 분석 과정", "org": "가나교육원", "from": "2024.07", "to": "2024.08", "hours": "120"}],
              skills={"OA": ["Excel", "PowerPoint"], "언어": "Python, SQL"},
              languages=[{"test": "OPIc", "score": "", "level": "IM2", "date": "2024.11"},
                         {"test": "TOEIC Speaking", "score": "130(IM3)", "level": "IM3", "date": "2024.12"}],
              military=dict(prof["military"], rank="병장"))
    h3 = build(p3)["html"]
    assert "복수전공 컴퓨터공학 · 부전공 통계학 · 학점 3.7/4.5" in h3
    assert "<h2>교육 이수</h2>" in h3 and "가나교육원 · 120시간" in h3 and "2024.07–2024.08" in h3
    assert "<h2>컴퓨터 활용</h2>" in h3 and "OA<span>Excel, PowerPoint</span>" in h3 and "언어<span>Python, SQL</span>" in h3
    assert "OPIc IM2" in h3 and "TOEIC Speaking 130(IM3)<" in h3 and "군필 · 육군 · 병장" in h3
    merged = dict(prof, education=[dict(prof["education"][0], major="경영학, 복수전공 컴퓨터공학", double_major="컴퓨터공학")])
    assert "복수전공 컴퓨터공학 ·" not in build(merged)["html"]          # 전공 칸에 이미 합쳐 적은 복수전공은 다시 쓰지 않는다
    assert skill_groups([{"name": "Excel", "category": "OA", "level": "고급"}, {"name": "Python", "category": "언어"}, "Figma"]) == \
        [("OA", ["Excel(고급)"]), ("언어", ["Python"]), ("", ["Figma"])]
    assert skill_groups([{"group": "OA", "items": ["Excel"]}]) == [("OA", ["Excel"])] and skill_groups(None) == []
    p4 = dict(prof, trainings=p3["training"], computer_skills=["Excel"])       # 다른 스킬이 쓴 이름(trainings, computer_skills)도 읽는다
    h4 = build(p4)["html"]
    assert "데이터 분석 과정" in h4 and '<div class="h p">Excel' in h4
    assert "<h2>Training</h2>" in build(p3, lang="en")["html"]
    # [고침 4] 쪽 채우기: 긴 칸은 묶지 않아 쪽 끝에서 나뉘고, 짧은 칸만 한 덩어리로 넘긴다. 활동 수를 줄일 수 있다
    acts = [{"name": f"활동 {i}", "org": "가나대학교", "from": "2023.03", "to": "2023.06", "desc": "홍보 담당"} for i in range(1, 13)]
    p5 = dict(p3, activities=acts, awards=[{"name": "우수상", "org": "가나대학교", "date": "2023.11"}])
    h5 = build(p5)["html"]
    assert h5.count('class="pair"') == 2 and "<h2>활동</h2>" in h5
    assert '<section class="short"><h2>활동</h2>' in h5 and "가나대학교 · 홍보 담당" in h5     # 활동은 한 줄 너비, 묶지 않는다
    assert '<section class="short keep"><h2>병역</h2>' in h5
    many = dict(p5, certificates=[{"name": f"자격 {i}", "issuer": "가나협회", "date": "2024.01"} for i in range(8)])
    assert build(many)["html"].count('class="pair"') == 1                     # 자격이 길면 수상과 묶지 않는다
    r6 = build(p5, max_activities=6)
    assert "활동 6" in r6["html"] and "활동 7" not in r6["html"] and any("12건 가운데 앞의 6건" in w for w in r6["warnings"])
    # [고침 3] mask와 public_where. portfolio와 같은 규칙이다
    exm = [{"id": "m", "title": "주간 집계 시트", "where": "다라소프트 영업지원팀 인턴", "role": "시트 제작", "share": "anonymize",
            "share_note": "회사 이름은 써도 된다", "mask": ["사아은행"], "public_where": "", "actions": ["양식을 맞췄다"], "results": []}]
    assert "다라소프트 영업지원팀 인턴 · 시트 제작" in build(prof, exm)["html"]   # public_where가 비면 where를 그대로 보여 준다
    exm[0]["public_where"] = "IT 서비스 회사 인턴"
    assert "IT 서비스 회사 인턴 · 시트 제작" in build(prof, exm)["html"]
    for field, val in (("actions", ["다라소프트 양식을 맞췄다"]), ("results", ["사아은행 보고서에 쓰였다"])):
        try:
            build(prof, [dict(exm[0], **{field: val})])
            raise AssertionError(f"가릴 말을 놓쳤다: {val}")
        except InputError as e:
            assert "다라소프트" in str(e) or "mask" in str(e), str(e)
    try:
        build(dict(prof, activities=[{"name": "사아 은행 견학", "org": "가나대학교"}]), exm)   # 경험 밖(profile)에 있어도 잡는다
        raise AssertionError("profile 속 mask 말을 놓쳤다")
    except InputError as e:
        assert "사아은행" in str(e)
    assert find_chrome("/없는/경로/chrome") is None
    print("selftest ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
