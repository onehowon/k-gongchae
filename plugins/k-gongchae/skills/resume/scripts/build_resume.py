#!/usr/bin/env python3
"""자유 양식 이력서 PDF 생성기. profile.json(과 경험 은행)으로 A4 1~2쪽 이력서를 만든다.

사용:
  python3 -I build_resume.py profile.json -o out.pdf [--experiences experiences.json] [--pick id1,id2]
         [--lang ko|en] [--personal] [--html out.html] [--text out.txt] [--accent "#1F5FBF"] [--chrome PATH]
  python3 -I build_resume.py --selftest

- 경험은 --pick에 적은 순서대로 넣는다. 없으면 share가 private이 아닌 경험을 앞에서부터 4개 넣는다.
- share가 private인 경험은 넣지 않는다. anonymize인 경험은 where(회사 이름)를 빼고 넣는다.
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
           "activities": "활동", "military": "병역", "gpa": "학점", "birth": "생년월일", "skills": "쓴 도구·역량"},
    "en": {"education": "Education", "career": "Experience", "projects": "Projects", "certs": "Certifications & Languages",
           "awards": "Awards", "activities": "Activities", "military": "Military Service", "gpa": "GPA",
           "birth": "Date of birth", "skills": "Skills"},
}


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


def entry(d, title, inline="", date="", sub="", bullets=(), results=(), tags=""):
    h = f'<div class="h">{d.t(title)}' + (f"<span>{d.t(inline)}</span>" if inline else "") + "</div>"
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
    entries = [e for e in entries if e]
    if not entries:
        return ""
    cls = "" if key in ("career", "projects", "activities", "education") else ' class="short"'
    return f'<section{cls}><h2>{d.t(HEAD[lang][key])}</h2>{"".join(entries)}</section>'


def _filled(items, *keys):
    return [x for x in items or [] if isinstance(x, dict) and any(str(x.get(k, "")).strip() for k in keys)]


def build(profile, experiences=None, pick=None, lang="ko", personal=False, accent=None):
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

    edu = [entry(d, " ".join(x for x in (e.get("school"), e.get("major"), e.get("degree")) if x),
                 date=" ".join(x for x in (_span(e.get("from"), e.get("to")), e.get("status")) if x),
                 sub=f'{L["gpa"]} {e["gpa"]}/{e["gpa_max"]}' if e.get("gpa") and e.get("gpa_max") else "")
           for e in _filled(profile.get("education"), "school")]
    car = [entry(d, e.get("org", ""), inline=" · ".join(x for x in (e.get("role"), e.get("type")) if x),
                 date=_span(e.get("from"), e.get("to")))
           for e in _filled(profile.get("career"), "org")]

    projects = []
    if experiences is not None:
        for e in pick_experiences(experiences, pick, d.warnings.append):
            where = e.get("where", "")
            if e.get("share") == "anonymize":
                org = where.split()[0] if where.split() else ""
                body = " ".join(str(x) for x in [e.get("title", "")] + list(e.get("actions", [])) + list(e.get("results", [])))
                if len(org) >= 2 and org in body:
                    d.warnings.append(f"{e.get('id')}: 이름을 가려야 하는 경험인데 문장에 「{org}」가 있습니다")
                where = ""
            projects.append(entry(d, e.get("title", ""), inline=" · ".join(x for x in (where, e.get("role")) if x),
                                  date=e.get("when", ""), bullets=list(e.get("actions", []))[:3],
                                  results=e.get("results", []),
                                  tags=f'{L["skills"]}: ' + ", ".join(e["skills"]) if e.get("skills") else ""))

    certs = [entry(d, c.get("name", ""), inline=c.get("issuer", ""), date=c.get("date", ""))
             for c in _filled(profile.get("certificates"), "name")]
    certs += [entry(d, " ".join(x for x in (g.get("test"), g.get("score")) if x), date=g.get("date", ""))
              for g in _filled(profile.get("languages"), "test")]
    awards = [entry(d, a.get("name", ""), inline=a.get("org", ""), date=a.get("date", ""))
              for a in _filled(profile.get("awards"), "name")]
    acts = [entry(d, a.get("name", ""), inline=a.get("org", ""), date=_span(a.get("from"), a.get("to")),
                  sub=a.get("desc", "")) for a in _filled(profile.get("activities"), "name")]
    mil = profile.get("military") or {}
    mils = [entry(d, " · ".join(x for x in (mil.get("status"), mil.get("branch")) if x),
                  date=_span(mil.get("from"), mil.get("to")))] if mil.get("status") else []

    def pair(*secs):   # 짧은 칸 두 개는 나란히 둬서 2쪽으로 넘어가는 자투리를 줄인다
        secs = [x for x in secs if x]
        return f'<div class="pair">{"".join(secs)}</div>' if secs else ""
    body = (head + section(d, "education", lang, edu) + section(d, "career", lang, car) +
            section(d, "projects", lang, projects) +
            pair(section(d, "certs", lang, certs), section(d, "awards", lang, awards)) +
            pair(section(d, "activities", lang, acts), section(d, "military", lang, mils)))
    acct, acc = text_color(accent or DEFAULT_ACCENT)
    title = f"{main_name} {'Resume' if lang == 'en' else '이력서'}"
    html = (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{H.escape(title)}</title>'
            f'<style>{CSS % dict(acc=acc, acct=acct, FONT=FONT_STACK)}</style></head><body>{body}</body></html>')
    if lang == "en":
        hangul = [ln for ln in d.lines if re.search(r"[가-힣]", ln)]
        if hangul:
            d.warnings.append(f"영문 이력서에 한글이 {len(hangul)}줄 남았습니다. 예: {hangul[0][:30]}")
    return {"html": html, "title": title, "text": title + "\n\n" + "\n".join(d.lines) + "\n",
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
h2{font-size:11.5pt;font-weight:700;color:var(--acct);padding-bottom:1.2mm;margin-bottom:2.6mm;
border-bottom:.6pt solid var(--rule);break-after:avoid;page-break-after:avoid}
.e{display:grid;grid-template-columns:1fr auto;column-gap:6mm;break-inside:avoid;page-break-inside:avoid}
.e+.e{margin-top:2.6mm}
.short .e+.e{margin-top:1mm}
.e .h{font-size:10.5pt;font-weight:700;line-height:1.45}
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
        res = build(profile, exps, pick, a.lang, a.personal, a.accent)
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
        print(f"고칠 것: {pages}쪽입니다. 경험 수를 줄이거나(--pick) 문장을 덜어 2쪽 안에 맞추세요")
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
    assert find_chrome("/없는/경로/chrome") is None
    print("selftest ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
