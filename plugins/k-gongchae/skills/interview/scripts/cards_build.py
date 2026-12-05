#!/usr/bin/env python3
"""면접 답변 카드(cards.md)를 인쇄용 한 장짜리 HTML로 만든다.

사용
  python3 cards_build.py <cards.md> -o <cards.html> [--claims 채용/_공통/claims.json] [--pdf <cards.pdf>] [--chrome <경로>]
  python3 cards_build.py --selftest

cards.md 형식
  # 마바테크 IT 기획 · 1차 면접           맨 위 제목 한 줄
  11.27 14:00 · 실무 면접                 제목과 첫 카드 사이의 줄은 부제로 한 줄에 모은다(선택)

  ## 왜 우리 회사에 지원했나요?            「## 」로 카드 하나가 시작한다
  답: 결론부터 말하는 30초 답. 다음 줄로 이어 써도 된다.
  경험: exp-textbook-market (선배 교재를 물려받는 서비스)      괄호 안 이름이 화면에 보인다
  숫자: 첫 달 가입자 180명 [c-signups] · 따로 재지는 못했습니다 [c-report-time]
  꼬리:
  - 꼬리 질문 하나
  - 꼬리 질문 둘
  피할 말: 혼자 개발, 약 200명

  ## 물으면: 해외 법인 철수 검토 보도       먼저 꺼내지 않을 주제. 「답:」 하나만 쓴다
  답: 기사로만 접해 사실 여부는 알지 못합니다.

- 숫자는 「장부의 say [장부 id]」로 적는다. 영어 카드는 id 뒤에 영어 표현을 붙인다: 첫 달 가입자 180명 [c-signups] 180 sign-ups
- 칸 이름은 답, 경험, 숫자, 꼬리, 피할 말 다섯 가지다. 칸 이름 없는 줄은 바로 위 칸에 이어 붙는다.

검사
- 늘 하는 것: 답이 비었는지, 그 카드의 피할 말이 답이나 꼬리 질문에 들어갔는지.
- --claims를 주면: 숫자가 장부 say와 글자까지 같은지, 장부의 avoid와 phrases의 피할 말이 들어갔는지,
  답에 장부 표현 밖의 숫자가 있는지(이것은 알림만).
- 고칠 것이 있으면 HTML을 만들지 않고 종료 코드 1로 끝난다.
- --pdf를 주면 헤드리스 Chrome으로 PDF를 만들고 쪽수를 센다. 한 장을 넘으면 종료 코드 1.
"""
import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KEYS = {"답": "a", "경험": "exp", "숫자": "nums", "꼬리": "follow", "피할 말": "avoid"}
KEY_RE = re.compile(r"^(답|경험|숫자|꼬리|피할 말)\s*:\s*(.*)$")
ASK = "물으면:"
NUM_RE = re.compile(r"^(.*?)\s*\[([a-z0-9-]+)\]\s*(.*)$")
DIGITS = re.compile(r"\d+(?:[.,]\d+)*")
LONG_ANSWER = 200   # 말로 30초는 대략 150자 안팎이다(판단). 200자를 넘으면 알린다
PAGE_BUDGET = 2050  # 한 장에 들어가는 글자 수 어림(예시로 재 보니 6장 1932는 한 장, 7장 2241은 두 장). 정확한 확인은 --pdf
CHROME = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
          "/Applications/Chromium.app/Contents/MacOS/Chromium",
          "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome",
          r"C:\Program Files\Google\Chrome\Application\chrome.exe",
          r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
          os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")]
e = html.escape


# ---------- 읽기 ----------

def new_card(q, kind):
    return {"kind": kind, "q": q, "a": "", "exp": "", "nums": [], "follow": [], "avoid": []}


def add(c, field, v):
    bullet = v[:2] in ("- ", "* ")
    if bullet:
        v = v[2:].strip()
    if field == "a":
        c["a"] = f'{c["a"]} {v}'.strip()
    elif field == "exp":
        c["exp"] = f'{c["exp"]}, {v}' if c["exp"] else v
    elif field == "follow":
        c["follow"].append(v)
    elif field == "nums":
        for item in ([v] if bullet else re.split(r"\s+·\s+", v)):
            m = NUM_RE.match(item.strip())
            c["nums"].append((m.group(1), m.group(2), m.group(3)) if m else (item.strip(), "", ""))
    elif field == "avoid":
        c["avoid"] += [x.strip() for x in re.split(r"\s*·\s*|,\s+", v) if x.strip()]


def parse(text):
    """(제목, 부제 줄 목록, 카드 목록)을 돌려준다. 어느 칸인지 모르는 줄이 있으면 ValueError."""
    title, sub, cards, cur, field = "", [], [], None, None
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("## "):
            head, kind = line[3:].strip(), "q"
            if head.startswith(ASK):
                head, kind = head[len(ASK):].strip(), "ask"
            cur, field = new_card(head, kind), None
            cards.append(cur)
        elif cur is None:
            if line.startswith("# ") and not title:
                title = line[2:].strip()
            else:
                sub.append(line.lstrip(">").strip())
        else:
            m = KEY_RE.match(line)
            if m:
                field, line = KEYS[m.group(1)], m.group(2).strip()
                if not line:
                    continue
            elif field is None:
                raise ValueError(f"{n}번째 줄은 어느 칸인지 알 수 없습니다. "
                                 f"「답:」, 「경험:」, 「숫자:」, 「꼬리:」, 「피할 말:」로 시작해 주세요: {line}")
            add(cur, field, line)
    return title or "면접 카드", sub, cards


# ---------- 검사 ----------

def covered(text, m, s):
    i = text.find(s)
    while i != -1:
        if i <= m.start() and m.end() <= i + len(s):
            return True
        i = text.find(s, i + 1)
    return False


def check(cards, claims=None):
    """(고칠 것, 확인할 것)을 돌려준다."""
    errs, warns = [], []
    if not cards:
        errs.append("카드가 없습니다. 「## 질문」 줄로 카드를 시작합니다")
    tags = [f"카드 {i} 「{c['q'][:24]}」" for i, c in enumerate(cards, 1)]
    for tag, c in zip(tags, cards):
        if not c["a"]:
            errs.append(f"{tag}: 「답:」이 비었습니다")
        body = " ".join([c["a"]] + c["follow"])
        for a in c["avoid"]:
            if a in body:
                errs.append(f"{tag}: 피할 말로 적은 「{a}」가 답이나 꼬리 질문에 들어 있습니다")
        if c["kind"] == "q":
            if len(c["a"]) > LONG_ANSWER:
                warns.append(f"{tag}: 답이 {len(c['a'])}자라 30초를 넘기 쉽습니다")
            if not 2 <= len(c["follow"]) <= 3:
                warns.append(f"{tag}: 꼬리 질문이 {len(c['follow'])}개입니다. 2~3개를 권합니다")
    if claims is None:
        return errs, warns

    book = {x["id"]: x for x in claims.get("claims", [])}
    bad = [(a, f"장부 {x['id']}의 avoid", x.get("say", "")) for x in claims.get("claims", []) for a in x.get("avoid", [])]
    bad += [(a, "장부 phrases", p.get("say", "")) for p in claims.get("phrases", []) for a in p.get("avoid", [])]
    says = [x["say"] for x in claims.get("claims", []) if x.get("say")]
    for tag, c in zip(tags, cards):
        for say, cid, _ in c["nums"]:
            if not cid:
                errs.append(f"{tag}: 숫자 「{say}」에 장부 id가 없습니다. 「{say} [c-...]」처럼 적습니다")
            elif cid not in book:
                errs.append(f"{tag}: 장부에 없는 id입니다: {cid}")
            elif say != book[cid].get("say"):
                errs.append(f"{tag}: 숫자 「{say}」가 장부 {cid}의 「{book[cid].get('say')}」와 다릅니다")
        body = " ".join([c["q"], c["a"]] + c["follow"])
        for a, src, alt in bad:
            if a and a in body:
                errs.append(f"{tag}: 「{a}」는 {src}에 든 표현입니다" + (f". 대신 「{alt}」" if alt else ""))
        cover = says + [x for _, _, x in c["nums"] if x]
        for m in DIGITS.finditer(c["a"]):
            if not any(covered(c["a"], m, s) for s in cover):
                warns.append(f"{tag}: 답의 「{m.group()}」가 장부 표현 안에 있지 않습니다. 장부에 있는 숫자인지 확인하세요")
    return errs, warns


def weight(cards):
    """한 장에 들어갈지 어림하는 글자 수. 줄 머리와 칸 이름 몫을 더한다."""
    n = 0
    for c in cards:
        n += len(c["q"]) + len(c["a"]) + 30
        n += sum(len(f) + 12 for f in c["follow"])
        n += sum(len(s) + len(x) + 4 for s, _, x in c["nums"]) + (12 if c["nums"] else 0)
        n += sum(len(a) + 2 for a in c["avoid"]) + (12 if c["avoid"] else 0)
        n += 24 if c["exp"] else 0
    return n


# ---------- 그리기 ----------

def first_sentence(a):
    m = re.match(r"(.+?[.!?])(\s+|$)", a)
    return (m.group(1), a[m.end():]) if m else (a, "")


def exp_name(exp):
    m = re.fullmatch(r"\s*[a-z0-9-]+\s*\((.+)\)\s*", exp)
    return m.group(1) if m else exp


def row(k, v):
    return f'<div class="m"><span class="k">{k}</span><span class="v">{v}</span></div>'


def card_html(i, c):
    head, rest = first_sentence(c["a"])
    out = [f'<article class="card"><h2><span class="no">{i}</span>{e(c["q"])}</h2>',
           f'<p class="a"><b>{e(head)}</b>{" " + e(rest) if rest else ""}</p>']
    if c["nums"]:
        out.append(row("숫자", " · ".join(f"<b>{e(s)}</b>" + (f" {e(x)}" if x else "") for s, _, x in c["nums"])))
    if c["follow"]:
        out.append(row("꼬리", "".join(f"<span class=\"f\">{e(f)}</span>" for f in c["follow"])))
    if c["avoid"]:
        out.append(row("피할 말", '<span class="x">' + " · ".join(e(a) for a in c["avoid"]) + "</span>"))
    if c["exp"]:
        out.append(row("경험", e(exp_name(c["exp"]))))
    return "".join(out) + "</article>"


CSS = """
:root{--ink:#141414;--ink2:#4a4a4a;--line:#cfcfcf;--acc:#0a4f99;--no:#b3261e;--bg:#e9e9e6;--paper:#fff}
*{box-sizing:border-box;margin:0;padding:0}
html{background:var(--bg)}
body{font-family:"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR","Noto Sans CJK KR",sans-serif;
 color:var(--ink);line-height:1.45;word-break:keep-all;overflow-wrap:anywhere;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.sheet{width:210mm;min-height:297mm;margin:24px auto;padding:10mm 11mm;background:var(--paper);box-shadow:0 1px 6px rgba(0,0,0,.15)}
header{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 14px;border-bottom:2.5px solid var(--ink);padding-bottom:5px;margin-bottom:4px}
h1{font-size:23px;line-height:1.25}
.sub{font-size:15px;color:var(--ink2)}
.grid{columns:2;column-gap:9mm}
.card{break-inside:avoid;padding:9px 0 10px;border-bottom:1px solid var(--line)}
h2{font-size:18px;line-height:1.3;margin-bottom:4px;display:flex;gap:8px}
h2 .no{flex:none;align-self:flex-start;margin-top:3px;min-width:19px;padding:2px 4px;border-radius:3px;background:var(--acc);
 color:#fff;font-size:12px;line-height:1.2;text-align:center;font-variant-numeric:tabular-nums}
.a{font-size:16px;margin-bottom:5px}
.a b{font-weight:800}
.m{display:grid;grid-template-columns:3.7em 1fr;gap:6px;font-size:13.5px;color:var(--ink2);margin-top:2px}
.k{font-weight:700;color:var(--ink)}
.m b{color:var(--acc);font-weight:800}
.f{display:block}
.x{color:var(--no);font-weight:600}
.asks{break-inside:avoid;margin-top:9px;border:1.5px dashed var(--ink2);border-radius:4px;padding:7px 11px}
.asks h3{font-size:14px;color:var(--ink2);margin-bottom:3px}
.ask{font-size:15px;margin-top:3px}
.ask b{margin-right:6px}
@media screen and (max-width:840px){.sheet{width:auto;min-height:0;margin:0;padding:16px;box-shadow:none}.grid{columns:1}}
@page{size:A4;margin:0}
@media print{html{background:none}.sheet{margin:0;box-shadow:none;width:210mm;min-height:0}}
"""


def render(title, sub, cards):
    qs = [c for c in cards if c["kind"] == "q"]
    asks = [c for c in cards if c["kind"] == "ask"]
    sub_html = f'<span class="sub">{e(" · ".join(sub))}</span>' if sub else ""
    ask_html = ""
    if asks:
        ask_html = ('<section class="asks"><h3>먼저 꺼내지 않을 주제</h3>'
                    + "".join(f'<p class="ask"><b>{e(c["q"])}</b>{e(c["a"])}</p>' for c in asks) + "</section>")
    return (f'<!doctype html>\n<html lang="ko">\n<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{e(title)}</title>\n<style>{CSS}</style>\n"
            f'<main class="sheet">\n<header><h1>{e(title)}</h1>{sub_html}</header>\n'
            f'<section class="grid">{"".join(card_html(i, c) for i, c in enumerate(qs, 1))}</section>\n'
            f"{ask_html}\n</main>\n")


# ---------- PDF ----------

def find_chrome(given=None):
    for c in ([given] if given else CHROME):
        p = c if os.path.isfile(c) else shutil.which(c)
        if p:
            return p
    return None


def to_pdf(chrome, html_path, pdf_path):
    """PDF를 만들고 쪽수를 돌려준다. 만들지 못하면 0."""
    pdf = Path(pdf_path).resolve()
    if pdf.exists():
        pdf.unlink()
    with tempfile.TemporaryDirectory() as prof:
        subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                        f"--user-data-dir={prof}", "--no-pdf-header-footer", "--print-to-pdf-no-header",
                        f"--print-to-pdf={pdf}", Path(html_path).resolve().as_uri()],
                       capture_output=True, timeout=120, check=False)
    data = pdf.read_bytes() if pdf.exists() else b""
    return len(re.findall(rb"/Type\s*/Page(?![a-z])", data))


# ---------- 시험 ----------

SAMPLE = """# 가나전자 상품기획 · 1차 면접
> 11.27 14:00 · 실무 면접

## 1분 자기소개
답: 불편을 설문으로 확인하고 서비스로 만드는 기획을 해 왔습니다. 졸업 프로젝트에서 첫 달 가입자 180명을
모았습니다.
경험: exp-textbook-market (선배 교재를 물려받는 서비스)
숫자: 첫 달 가입자 180명 [c-signups]
꼬리:
- 팀에서 맡은 부분은요?
- 왜 그 방식을 골랐나요?
피할 말: 혼자 개발, 약 200명 · 1,200명

## Tell me about <your> project.
답: I planned a textbook market. We got 180 sign-ups in the first month.
숫자: 첫 달 가입자 180명 [c-signups] 180 sign-ups
꼬리:
- Why that way?
- What would you change?

## 물으면: 철수 검토 보도
답: 기사로만 접해 사실 여부는 알지 못합니다.
"""
CLAIMS = {"claims": [{"id": "c-signups", "say": "첫 달 가입자 180명", "avoid": ["200명 가까이", "약 200명"]},
                     {"id": "c-report-time", "say": "따로 재지는 못했습니다", "avoid": ["3시간에서 20분으로"]}],
          "phrases": [{"avoid": ["혼자 만들", "혼자 개발"], "say": "팀에서 맡은 부분을 만들었다"}]}


def selftest():
    title, sub, cards = parse(SAMPLE)
    assert title == "가나전자 상품기획 · 1차 면접" and sub == ["11.27 14:00 · 실무 면접"]
    assert [c["kind"] for c in cards] == ["q", "q", "ask"]
    c = cards[0]
    assert c["a"] == "불편을 설문으로 확인하고 서비스로 만드는 기획을 해 왔습니다. 졸업 프로젝트에서 첫 달 가입자 180명을 모았습니다."
    assert c["nums"] == [("첫 달 가입자 180명", "c-signups", "")]
    assert c["follow"] == ["팀에서 맡은 부분은요?", "왜 그 방식을 골랐나요?"]
    assert c["avoid"] == ["혼자 개발", "약 200명", "1,200명"]       # 숫자 안 쉼표는 나누지 않는다
    assert exp_name(c["exp"]) == "선배 교재를 물려받는 서비스" and exp_name("exp-a") == "exp-a"
    assert cards[1]["nums"] == [("첫 달 가입자 180명", "c-signups", "180 sign-ups")]
    assert cards[2]["q"] == "철수 검토 보도" and cards[2]["a"].startswith("기사로만")
    assert first_sentence("매출이 1.5배 늘었습니다. 다음은") == ("매출이 1.5배 늘었습니다.", "다음은")
    assert first_sentence("마침표 없는 답") == ("마침표 없는 답", "")

    # 깨끗한 카드
    errs, warns = check(cards, CLAIMS)
    assert errs == [] and warns == [], (errs, warns)
    assert check(cards)[0] == []

    # 장부와 다른 숫자, id 없음, 모르는 id, 피할 말, 장부 밖 숫자
    bad_md = (SAMPLE.replace("숫자: 첫 달 가입자 180명 [c-signups]\n", "숫자: 가입자 180명 [c-signups] · 3배 [c-none] · 20%\n")
              .replace("모았습니다.", "모았고, 혼자 개발해서 약 200명이 썼습니다."))
    errs, warns = check(parse(bad_md)[2], CLAIMS)
    joined = "\n".join(errs)
    for needle in ("「가입자 180명」가 장부 c-signups의 「첫 달 가입자 180명」와 다릅니다", "장부에 없는 id입니다: c-none",
                   "「20%」에 장부 id가 없습니다", "「혼자 개발」는 장부 phrases", "대신 「팀에서 맡은 부분을 만들었다」",
                   "「약 200명」는 장부 c-signups의 avoid", "피할 말로 적은 「혼자 개발」"):
        assert needle in joined, (needle, errs)
    assert any("「200」" in w for w in warns), warns
    # 장부 없이도 카드 자체의 피할 말은 잡는다
    assert any("「혼자 개발」" in x for x in check(parse(bad_md)[2])[0])

    # 꼬리 질문 수와 긴 답 알림
    lone = parse("# t\n## Q\n답: " + "가" * 210 + "\n꼬리: 하나\n")[2]
    w = check(lone)[1]
    assert any("210자" in x for x in w) and any("꼬리 질문이 1개" in x for x in w)

    # 칸 이름을 틀리면 줄 번호와 함께 멈춘다
    try:
        parse("# t\n## Q\n답변: x\n")
        raise AssertionError("ValueError가 나야 합니다")
    except ValueError as err:
        assert "3번째 줄" in str(err)
    assert check([])[0]

    # HTML
    page = render(title, sub, cards)
    assert "<title>가나전자 상품기획 · 1차 면접</title>" in page
    assert "Tell me about &lt;your&gt; project." in page and "<your>" not in page
    assert "<b>불편을 설문으로 확인하고 서비스로 만드는 기획을 해 왔습니다.</b> 졸업 프로젝트에서" in page
    assert '<span class="x">혼자 개발 · 약 200명 · 1,200명</span>' in page
    assert "<b>첫 달 가입자 180명</b> 180 sign-ups" in page
    assert "먼저 꺼내지 않을 주제" in page and "exp-textbook-market" not in page
    assert page.count('<article class="card">') == 2
    assert weight(cards) < PAGE_BUDGET and weight(cards * 12) > PAGE_BUDGET
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser(description="답변 카드를 인쇄용 한 장 HTML로 만든다")
    ap.add_argument("cards", nargs="?", help="cards.md")
    ap.add_argument("-o", "--out", help="출력 HTML")
    ap.add_argument("--claims", help="주장 장부 claims.json")
    ap.add_argument("--pdf", help="이 경로에 PDF도 만들고 쪽수를 센다")
    ap.add_argument("--chrome", help="Chrome 실행 파일 경로")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    if not a.cards or not a.out:
        ap.error("cards.md와 -o 출력 HTML이 필요합니다")
    try:
        title, sub, cards = parse(Path(a.cards).read_text(encoding="utf-8"))
        claims = json.loads(Path(a.claims).read_text(encoding="utf-8")) if a.claims else None
    except (OSError, ValueError) as err:
        print("고칠 것:", err)
        return 1
    errs, warns = check(cards, claims)
    if claims is None:
        warns.insert(0, "--claims 없이 만들어 숫자를 장부와 대조하지 않았습니다")
    for w in warns:
        print("확인:", w)
    for x in errs:
        print("고칠 것:", x)
    if errs:
        return 1
    if weight(cards) > PAGE_BUDGET:
        print("확인: 한 장을 넘을 수 있습니다. 글씨를 줄이지 말고 카드나 문장을 덜어 내세요")
    Path(a.out).write_text(render(title, sub, cards), encoding="utf-8")
    nq = sum(c["kind"] == "q" for c in cards)
    print(f"ok {a.out} 카드 {nq}장 · 먼저 꺼내지 않을 주제 {len(cards) - nq}개")
    if a.pdf:
        chrome = find_chrome(a.chrome)
        if not chrome:
            print("Chrome을 찾지 못했습니다. --chrome으로 실행 파일 경로를 알려 주세요")
            return 1
        pages = to_pdf(chrome, a.out, a.pdf)
        if not pages:
            print("PDF를 만들지 못했습니다")
            return 1
        print(f"pdf {a.pdf} {pages}쪽")
        if pages > 1:
            print("고칠 것: 한 장을 넘습니다. 글씨를 줄이지 말고 카드나 문장을 덜어 내세요")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
