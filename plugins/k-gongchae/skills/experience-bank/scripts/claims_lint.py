#!/usr/bin/env python3
"""주장 장부 검사기. 자기소개서, 포트폴리오, 면접 답변이 주장 장부(claims.json)와 어긋나는지 본다.

찾는 것
  1. 금지 표현: claims[].avoid와 phrases[].avoid에 적은 말. 오류로 센다.
     장부의 say 문구 안에 들어 있는 경우는 세지 않는다.
  2. 장부에 없는 숫자: 본문의 숫자 가운데 claims[].say와 phrases[].say 어디에도 없는 것. 경고로 센다.
     값과 단위로 비교한다. 「3천 명」과 「3,000명」은 같은 숫자로 보고, 「약」, 「여」는 비교에서 뺀다.
     날짜(2025.03, 2025년, 3월 2일), 시각(14:30), 전화번호, 인터넷 주소, 목록 번호(「1.」),
     순서를 뜻하는 말(1차, 2학년, 3번째), 단위 없는 한 자리 숫자는 보지 않는다.
  3. --check-bank: 경험 은행과 장부의 형식. id 중복, 장부에 없는 claim id 참조,
     share와 basis 값, 경험 결과 문장 속 장부에 없는 숫자.

읽는 파일: .md .txt(그대로), .html .htm(태그를 지우고), .json(문자열 값만).
폴더를 주면 그 안의 위 확장자 파일을 모두 본다.

빼는 줄
  - 목록 기호와 공백을 떼고 「피할 말:」이나 「avoid:」로 시작하는 줄. 면접 답변 카드처럼 금지 표현을 일부러 적어 둔 줄이다.
  - 「claims-lint: skip」 표시가 있는 줄. <!-- claims-lint: skip --> 처럼 주석 안에 둬도 된다.

사용
  python3 -I claims_lint.py <파일 또는 폴더...> --claims 채용/_공통/claims.json [--strict]
  python3 -I claims_lint.py --claims 채용/_공통/claims.json --check-bank 채용/_공통/experiences.json
  python3 -I claims_lint.py --selftest

종료 코드: 0 깨끗함, 1 발견(경고는 --strict일 때만 1), 2 입력 오류.
"""
import argparse
import html
import json
import os
import re
import sys
from decimal import Decimal

SHARE_VALUES = ("ok", "anonymize", "private")
BASIS_VALUES = ("측정", "추정", "못 잼", "공개 자료")
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TEXT_EXT = (".md", ".txt", ".markdown")
HTML_EXT = (".html", ".htm")
JSON_EXT = (".json",)

# ---------------------------------------------------------------- 파일 읽기


def read_text(path):
    with open(path, "rb") as f:
        data = f.read()
    for enc in ("utf-8-sig", "cp949"):
        try:
            return data.decode(enc).replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            continue
    raise ValueError("글자 인코딩을 읽지 못했습니다(UTF-8, CP949 모두 실패)")


def _blank(m):
    """줄 번호가 밀리지 않게, 지운 자리의 줄바꿈은 남기고 나머지는 공백으로 바꾼다."""
    return re.sub(r"[^\n]", " ", m.group(0))


def html_to_text(raw):
    raw = re.sub(r"<!--.*?-->", _blank, raw, flags=re.S)
    raw = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", _blank, raw, flags=re.S | re.I)
    raw = re.sub(r"<[^>]*>", _blank, raw)
    return html.unescape(raw)


def json_segments(raw):
    """JSON의 문자열 값마다 (줄 번호, 값, 경로)를 돌려준다. 키는 건너뛴다."""
    data = json.loads(raw)
    segs, cur = [], [0]

    def locate(s):
        for tok in (json.dumps(s, ensure_ascii=False), json.dumps(s)):
            i = raw.find(tok, cur[0])
            if i >= 0:
                cur[0] = i + len(tok)
                return raw.count("\n", 0, i) + 1
        return 0

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                locate(k)
                walk(v, "%s.%s" % (path, k) if path else k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, "%s[%d]" % (path, i))
        elif isinstance(node, str):
            line = locate(node)
            # 파일 경로나 주소처럼 보이는 값(공백 없이 / 또는 \ 포함)은 문장이 아니다
            if re.search(r"\s", node) or not re.search(r"[/\\]", node):
                segs.append((line, node, path))

    walk(data, "")
    return segs


SKIP_MARK_RE = re.compile(r"claims-lint\s*:\s*skip", re.I)
AVOID_LINE_RE = re.compile(r"^(?:\s*(?:[-*+•>]|\d+[.)]))*\s*(?:피할\s*말|avoid)\s*[:：]", re.I)


def skip_lines(text, marker_text=None):
    """빼야 할 줄 번호(0부터) 집합. 「피할 말:」, 「avoid:」로 시작하는 줄과 claims-lint: skip 표시가 있는 줄.
    marker_text는 표시를 찾을 원문이다(HTML은 주석을 지우기 전의 원문에서 찾는다)."""
    lines = text.split("\n")
    marks = (marker_text if marker_text is not None else text).split("\n")
    out = {i for i, line in enumerate(lines) if AVOID_LINE_RE.match(line)}
    out |= {i for i, line in enumerate(marks) if SKIP_MARK_RE.search(line)}
    return out


def blank_lines(text, idxs):
    return "\n".join(" " * len(l) if i in idxs else l for i, l in enumerate(text.split("\n")))


def load_segments(path):
    """검사할 덩어리 목록 [(시작 줄, 글, JSON 경로 또는 None)]. 빼기로 한 줄은 공백으로 바꿔 둔다."""
    raw = read_text(path)
    low = path.lower()
    if low.endswith(JSON_EXT):
        return [(ln, blank_lines(s, skip_lines(s)), p) for ln, s, p in json_segments(raw)]
    if low.endswith(HTML_EXT):
        text = html_to_text(raw)
        return [(1, blank_lines(text, skip_lines(text, raw)), None)]
    return [(1, blank_lines(raw, skip_lines(raw)), None)]


def expand_paths(paths):
    out = []
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                for name in sorted(files):
                    if name.lower().endswith(TEXT_EXT + HTML_EXT + JSON_EXT) and not name.startswith("."):
                        out.append(os.path.join(root, name))
        else:
            out.append(p)
    return out


# ---------------------------------------------------------------- 숫자 읽기

MAG = {"십": 10, "백": 100, "천": 1000, "만": 10000, "억": 10 ** 8, "조": 10 ** 12}
UNITS_KO = ["퍼센트", "페이지", "개월", "시간", "가지", "단계", "개사", "개국", "학년", "학기", "번째", "교시",
            "회차", "프로", "곳", "개", "명", "건", "분", "초", "일", "주", "달", "년", "회", "번", "배", "원",
            "쪽", "장", "종", "위", "점", "대", "권", "편", "줄", "행", "칸", "등", "통", "팀", "평", "인",
            "월", "시", "차", "기", "호", "층", "세", "살", "째"]
UNITS_ASCII = ["km", "kg", "ms", "KB", "MB", "GB", "TB", "%", "x", "X"]
UNITS = sorted(UNITS_KO + UNITS_ASCII, key=len, reverse=True)
UNIT_ALIAS = {"퍼센트": "%", "프로": "%", "X": "x"}
SKIP_UNITS = {"학년", "학기", "번째", "교시", "회차", "월", "시", "차", "기", "호", "층", "세", "살", "째"}
# 단위 뒤에 바로 붙어도 되는 말(조사, 어림말)의 첫 글자. 「개선」, 「분석」, 「주요」 같은 낱말을 단위로 잘못 읽지 않게 한다.
AFTER_UNIT_OK = set("을를이가은는의에와과도만로으씩까부보쯤정남안내간동당여짜나라란엔뿐밖조마였입인대미넘전후께")
APPROX = ("여", "餘")

DIGIT_RE = re.compile(r"\d")
NUM_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
MORE_RE = re.compile(r"\s?(\d+(?:\.\d+)?)([십백천만억조]+)")
RANGE_RE = re.compile(r"\s?[~∼〜\-–]\s?(?=\d)")
MASKS = [
    re.compile(r"https?://\S+|www\.\S+"),
    re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    re.compile(r"(?<!\d)\d{2,4}-\d{3,4}-\d{4}(?!\d)"),
    re.compile(r"(?<!\d)(?:19|20)\d{2}(?:\s*년(?:\s*\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?)?"
               r"|\s*[.\-/]\s*\d{1,2}(?:\s*[.\-/]\s*\d{1,2})?\.?|\s*[상하]반기)"),
    re.compile(r"(?<!\d)\d{1,2}\s*월\s*\d{1,2}\s*일"),
    re.compile(r"(?<!\d)\d{1,2}:\d{2}(?::\d{2})?(?!\d)"),
    # 글자 수 제한(「700자」, 「1,500바이트」)은 경험의 숫자가 아니다
    re.compile(r"(?<![\d,])\d[\d,]*\s?(?:자|바이트|bytes?)(?![가-힣A-Za-z])"),
]
# 마크다운의 제목 줄(자기소개서에서는 회사가 쓴 문항)과 「>」 메모 줄은 숫자 경고에서 뺀다
MD_SKIP_LINES = re.compile(r"(?m)^[ \t]*(?:#{1,6}\s|>).*$")


def _is_hangul(ch):
    return "가" <= ch <= "힣"


def _mag_value(s):
    v = 1
    for ch in s:
        v *= MAG[ch]
    return v


def mask_text(text):
    for rx in MASKS:
        text = rx.sub(_blank, text)
    return text


def _number_at(text, i):
    """i에서 숫자 하나를 읽는다. 「3천」, 「1만 2천」도 하나로 읽는다. (값, 끝, 큰 단위가 있었는지)."""
    m = NUM_RE.match(text, i)
    val = Decimal(m.group(0).replace(",", ""))
    j = m.end()
    k = j
    while k < len(text) and text[k] in MAG:
        k += 1
    if k == j:
        return val, j, False
    mult = _mag_value(text[j:k])
    total, j = val * mult, k
    while True:
        m2 = MORE_RE.match(text, j)
        if not m2 or _mag_value(m2.group(2)) >= mult:
            break
        mult = _mag_value(m2.group(2))
        total += Decimal(m2.group(1)) * mult
        j = m2.end()
    return total, j, True


def _approx_at(text, j):
    if j < len(text) and text[j] in APPROX:
        return j + 1
    return j


def _unit_at(text, j):
    k = j + 1 if text[j:j + 1] == " " else j
    for u in UNITS:
        if not text.startswith(u, k):
            continue
        end = k + len(u)
        nxt = text[end:end + 1]
        if _is_hangul(u[-1]) and nxt and _is_hangul(nxt) and nxt not in AFTER_UNIT_OK:
            continue
        if u.isascii() and u.isalpha() and nxt.isascii() and nxt.isalpha():
            continue
        return u, end
    return None, j


def _fmt(d):
    return format(d.normalize(), "f")


def parse_numbers(text):
    """본문의 숫자 표현을 찾아 [(시작, 끝, 원문, 키)]로 돌려준다. 키는 ((값, ...), 단위 또는 None)."""
    masked = mask_text(text)
    out = []
    i = 0
    while True:
        m = DIGIT_RE.search(masked, i)
        if not m:
            break
        s = m.start()
        prev = masked[s - 1] if s else ""
        if prev and (prev in "0123456789,._/\\-" or (prev.isascii() and prev.isalpha())):
            i = NUM_RE.match(masked, s).end()
            continue
        val, j, has_mag = _number_at(masked, s)
        j = _approx_at(masked, j)
        unit, j = _unit_at(masked, j)
        vals = [val]
        r = RANGE_RE.match(masked, j)
        if r:
            val2, j2, mag2 = _number_at(masked, r.end())
            j2 = _approx_at(masked, j2)
            unit2, j2 = _unit_at(masked, j2)
            if unit is None or unit2 is None or unit == unit2:
                vals.append(val2)
                unit = unit or unit2
                has_mag = has_mag or mag2
                j = j2
        i = j
        nxt = masked[j:j + 1]
        if unit is None and nxt.isascii() and nxt.isalpha():
            continue  # 3D, 5G 같은 이름
        if unit in SKIP_UNITS:
            continue
        line_start = masked.rfind("\n", 0, s) + 1
        if unit is None and re.fullmatch(r"\s*(?:[-*+]\s+)?", masked[line_start:s]) and \
                re.match(r"[.)]\s", masked[j:j + 2] + " "):
            continue  # 목록 번호
        if unit is None and not has_mag and len(vals) == 1 and val < 10:
            continue
        key = (tuple(_fmt(v) for v in vals), UNIT_ALIAS.get(unit, unit))
        out.append((s, j, text[s:j].strip(), key))
    return out


def number_known(key, ledger):
    vals, unit = key
    for lv, lu in ledger:
        if lv == vals and (unit is None or lu is None or unit == lu):
            return True
    return False


# ---------------------------------------------------------------- 장부 검사


def phrase_re(p):
    parts = [re.escape(x) for x in p.split()]
    body = r"\s*".join(parts)
    pre = r"(?<![\d.,])" if p[:1].isdigit() else ""
    post = r"(?!\d)" if p[-1:].isdigit() else ""
    return re.compile(pre + body + post, re.I)


class Ledger:
    def __init__(self, doc):
        self.rules = []   # (정규식, avoid 원문, say, 설명)
        self.says = []    # say 정규식
        keys = []
        for c in doc.get("claims", []) or []:
            say = str(c.get("say", "") or "")
            note = "%s, %s" % (c.get("id", "?"), c.get("about", "")) if c.get("about") else str(c.get("id", "?"))
            self._add(c.get("avoid"), say, note)
            if say.strip():
                self.says.append(phrase_re(say))
                keys += [k for _, _, _, k in parse_numbers(say)]
        for p in doc.get("phrases", []) or []:
            say = str(p.get("say", "") or "")
            self._add(p.get("avoid"), say, str(p.get("why", "") or "표현 규칙"))
            if say.strip():
                self.says.append(phrase_re(say))
                keys += [k for _, _, _, k in parse_numbers(say)]
        self.keys = keys

    def _add(self, avoid, say, note):
        for a in avoid or []:
            a = str(a).strip()
            if a:
                self.rules.append((phrase_re(a), a, say, note))


def scan_text(text, ledger, markdown=False):
    """한 덩어리 글에서 (시작 위치, 종류, 찾은 말, 장부 say, 설명) 목록을 돌려준다. 종류는 avoid 또는 number.
    markdown이면 제목 줄과 「>」 메모 줄의 숫자는 경고하지 않는다(금지 표현은 찾는다)."""
    say_spans = [m.span() for rx in ledger.says for m in rx.finditer(text)]

    def inside(span, spans):
        return any(a <= span[0] and span[1] <= b for a, b in spans)

    hits = []
    for rx, phrase, say, note in ledger.rules:
        for m in rx.finditer(text):
            if not inside(m.span(), say_spans):
                hits.append((m.start(), m.end(), phrase, say, note))
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    found, taken = [], []
    for s, e, phrase, say, note in hits:
        if any(not (e <= a or s >= b) for a, b in taken):
            continue
        taken.append((s, e))
        found.append((s, "avoid", text[s:e], say, note))
    number_text = MD_SKIP_LINES.sub(_blank, text) if markdown else text
    for s, e, raw, key in parse_numbers(number_text):
        if inside((s, e), say_spans) or any(not (e <= a or s >= b) for a, b in taken):
            continue
        if not number_known(key, ledger.keys):
            found.append((s, "number", raw, "", ""))
    found.sort(key=lambda f: f[0])
    return found


def lint_file(path, ledger):
    """[(줄, 종류, 찾은 말, say, 설명, JSON 경로)]"""
    out = []
    markdown = path.lower().endswith((".md", ".markdown"))
    for line0, text, jpath in load_segments(path):
        for pos, kind, raw, say, note in scan_text(text, ledger, markdown):
            line = line0 + text.count("\n", 0, pos) if line0 else 0
            out.append((line, kind, raw, say, note, jpath))
    return out


def check_bank(exp_doc, claims_doc):
    """(오류 목록, 경고 목록)"""
    errs, warns = [], []
    claims = claims_doc.get("claims", [])
    if not isinstance(claims, list):
        return ["claims.json: claims가 목록이 아닙니다"], []
    cids = set()
    says = []
    for i, c in enumerate(claims):
        where = "claims[%d]" % i
        cid = c.get("id", "")
        if not isinstance(cid, str) or not ID_RE.match(cid):
            errs.append("%s: id 「%s」는 영문 소문자, 숫자, 하이픈만 씁니다" % (where, cid))
        elif cid in cids:
            errs.append("%s: id 「%s」가 두 번 나옵니다" % (where, cid))
        cids.add(cid)
        where = "claims[%d] %s" % (i, cid)
        basis = c.get("basis")
        if basis not in BASIS_VALUES:
            errs.append("%s: basis 「%s」는 %s 가운데 하나여야 합니다" % (where, basis, ", ".join(BASIS_VALUES)))
        say = str(c.get("say", "") or "")
        if not say.strip():
            errs.append("%s: say가 비었습니다. 못 잰 숫자라면 「따로 재지는 못했습니다」처럼 실제로 쓸 말을 적습니다" % where)
        if not isinstance(c.get("avoid", []), list):
            errs.append("%s: avoid는 목록이어야 합니다" % where)
        if basis in ("측정", "공개 자료") and not str(c.get("source", "") or "").strip():
            warns.append("%s: source가 비었습니다. 어디서 확인한 값인지 적어 두면 면접에서 답하기 쉽습니다" % where)
        says.append((cid, say))
    phrases = claims_doc.get("phrases", [])
    if not isinstance(phrases, list):
        errs.append("claims.json: phrases가 목록이 아닙니다")
        phrases = []
    for i, p in enumerate(phrases):
        if not isinstance(p.get("avoid"), list) or not p.get("avoid"):
            errs.append("phrases[%d]: avoid 목록이 비었습니다" % i)
        if not str(p.get("say", "") or "").strip():
            errs.append("phrases[%d]: say가 비었습니다" % i)
        says.append(("phrases[%d]" % i, str(p.get("say", "") or "")))
    for c in claims:
        for a in c.get("avoid", []) if isinstance(c.get("avoid", []), list) else []:
            for owner, say in says:
                if a and say and phrase_re(str(a)).search(say):
                    warns.append("%s: avoid 「%s」가 %s의 say 「%s」 안에 들어 있어 그 문구 안에서는 잡지 않습니다"
                                 % (c.get("id"), a, owner, say))

    exps = exp_doc.get("experiences")
    if not isinstance(exps, list):
        errs.append("experiences.json: experiences가 목록이 아닙니다")
        return errs, warns
    ledger = Ledger(claims_doc)
    eids = set()
    for i, e in enumerate(exps):
        eid = e.get("id", "")
        where = "experiences[%d]" % i
        if not isinstance(eid, str) or not ID_RE.match(eid):
            errs.append("%s: id 「%s」는 영문 소문자, 숫자, 하이픈만 씁니다" % (where, eid))
        elif eid in eids:
            errs.append("%s: id 「%s」가 두 번 나옵니다" % (where, eid))
        eids.add(eid)
        where = "experiences[%d] %s" % (i, eid)
        if not str(e.get("title", "") or "").strip():
            errs.append("%s: title이 비었습니다" % where)
        if e.get("share") not in SHARE_VALUES:
            errs.append("%s: share 「%s」는 %s 가운데 하나여야 합니다" % (where, e.get("share"), ", ".join(SHARE_VALUES)))
        refs = e.get("claims", [])
        if not isinstance(refs, list):
            errs.append("%s: claims는 목록이어야 합니다" % where)
            refs = []
        for r in refs:
            if r not in cids:
                errs.append("%s: claims의 「%s」가 claims.json에 없습니다" % (where, r))
        for field in ("results", "actions"):
            for j, sentence in enumerate(e.get(field, []) or []):
                for _, _, raw, key in parse_numbers(str(sentence)):
                    if not number_known(key, ledger.keys):
                        warns.append("%s: %s[%d]의 「%s」가 장부 say에 없습니다" % (where, field, j, raw))
    return errs, warns


# ---------------------------------------------------------------- 실행


def load_json(path, what):
    try:
        return json.loads(read_text(path))
    except FileNotFoundError:
        raise SystemExit("%s 파일이 없습니다: %s" % (what, path))
    except (ValueError, json.JSONDecodeError) as e:
        raise SystemExit("%s 파일을 읽지 못했습니다: %s (%s)" % (what, path, e))


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="주장 장부(claims.json)와 어긋나는 표현과 숫자를 찾는다.")
    ap.add_argument("files", nargs="*", help="검사할 파일이나 폴더(.md .txt .html .json)")
    ap.add_argument("--claims", help="주장 장부 경로(예: 채용/_공통/claims.json)")
    ap.add_argument("--strict", action="store_true", help="장부에 없는 숫자(경고)도 실패로 센다")
    ap.add_argument("--check-bank", metavar="EXPERIENCES", help="경험 은행(예: 채용/_공통/experiences.json) 형식도 검사한다")
    ap.add_argument("--selftest", action="store_true", help="내장 시험을 돌린다")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest 통과")
        return 0
    if not a.claims:
        ap.error("--claims 채용/_공통/claims.json 이 필요합니다")
    if not a.files and not a.check_bank:
        ap.error("검사할 파일이나 --check-bank 를 주세요")
    try:
        claims_doc = load_json(a.claims, "주장 장부")
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2
    ledger = Ledger(claims_doc)
    n_err = n_warn = 0

    if a.check_bank:
        try:
            exp_doc = load_json(a.check_bank, "경험 은행")
        except SystemExit as e:
            print(e, file=sys.stderr)
            return 2
        errs, warns = check_bank(exp_doc, claims_doc)
        for msg in errs:
            print("%s: [형식] %s" % (a.check_bank, msg))
        for msg in warns:
            print("%s: [확인] %s (경고)" % (a.check_bank, msg))
        n_err += len(errs)
        n_warn += len(warns)

    for path in expand_paths(a.files):
        try:
            found = lint_file(path, ledger)
        except (OSError, ValueError) as e:
            print("%s: 읽지 못했습니다 (%s)" % (path, e), file=sys.stderr)
            return 2
        for line, kind, raw, say, note, jpath in found:
            loc = "%s:%d" % (path, line)
            tail = " (%s)" % jpath if jpath else ""
            if kind == "avoid":
                n_err += 1
                print("%s: [금지 표현] 「%s」 대신 「%s」 (%s)%s" % (loc, raw, say, note, tail))
            else:
                n_warn += 1
                print("%s: [장부에 없는 숫자] 「%s」 (경고)%s" % (loc, raw, tail))

    if n_err or n_warn:
        print("오류 %d건, 경고 %d건%s" % (n_err, n_warn, "" if a.strict else ". 경고만 있으면 통과로 봅니다(--strict로 바꿀 수 있음)"))
    else:
        print("깨끗합니다")
    if n_err or (a.strict and n_warn):
        return 1
    return 0


# ---------------------------------------------------------------- 시험


def selftest():
    claims = {
        "claims": [
            {"id": "c-goods", "about": "확인하는 상품 수", "say": "420여 개", "basis": "측정",
             "source": "운영 화면", "avoid": ["438개", "500개"]},
            {"id": "c-review", "about": "검토 시간", "say": "따로 재지는 못했습니다", "basis": "못 잼",
             "source": "", "avoid": ["25분에서 0분", "시간을 없앴"]},
            {"id": "c-speed", "about": "처리 속도", "say": "3배 빨라졌습니다", "basis": "측정", "source": "로그", "avoid": []},
            {"id": "c-rate", "about": "오류율", "say": "12.4%", "basis": "측정", "source": "로그", "avoid": []},
            {"id": "c-wait", "about": "대기", "say": "약 2분", "basis": "추정", "source": "", "avoid": []},
            {"id": "c-range", "about": "응답", "say": "5~8분", "basis": "측정", "source": "기록", "avoid": []},
            {"id": "c-users", "about": "사용자", "say": "4천 명", "basis": "측정", "source": "관리 화면", "avoid": []},
            {"id": "c-rows", "about": "행", "say": "2,300건", "basis": "측정", "source": "시트", "avoid": []},
            {"id": "c-hours", "about": "준비", "say": "9시간 안팎", "basis": "추정", "source": "", "avoid": ["9시간"]},
            {"id": "c-money", "about": "비용", "say": "3만 원", "basis": "공개 자료", "source": "가격표", "avoid": []},
        ],
        "phrases": [{"avoid": ["혼자 구현", "단독 구현"], "say": "팀에서 맡은 부분을 구현", "why": "팀 작업이었다"}],
    }
    led = Ledger(claims)

    def keys(t):
        return [k for _, _, _, k in parse_numbers(t)]

    # 숫자 모양 읽기
    assert keys("420개") == [(("420",), "개")]
    assert keys("420여 개") == [(("420",), "개")]
    assert keys("25분") == [(("25",), "분")]
    assert keys("9시간") == [(("9",), "시간")]
    assert keys("3배") == [(("3",), "배")]
    assert keys("12.4%") == [(("12.4",), "%")]
    assert keys("약 2분") == [(("2",), "분")]
    assert keys("5~8분") == [(("5", "8"), "분")]
    assert keys("5분~8분") == [(("5", "8"), "분")]
    assert keys("4천") == [(("4000",), None)]
    assert keys("3만") == [(("30000",), None)]
    assert keys("1만 2천 명") == [(("12000",), "명")]
    assert keys("2,300건") == [(("2300",), "건")]
    assert keys("12.4 퍼센트") == [(("12.4",), "%")]
    assert keys("4,000명") == [(("4000",), "명")]
    # 빼는 것: 날짜, 시각, 전화, 주소, 순서, 이름, 목록 번호, 한 자리 맨숫자
    assert keys("2025.03–2025.08 인턴") == []
    assert keys("2025년 3월 2일에 시작") == []
    assert keys("12월 5일 마감, 14:30 면접") == []
    assert keys("연락처 010-0000-0000") == []
    assert keys("https://example.com/a/123") == []
    assert keys("1차 면접과 2학년 수업, 3번째 시도") == []
    assert keys("3D 모델과 5G, Python3, H2") == []
    assert keys("1. 첫째\n2) 둘째") == []
    assert keys("3 가지") == [(("3",), "가지")]
    assert keys("방법은 2 가지") == [(("2",), "가지")]
    assert keys("그중 7을 골랐다") == []
    assert keys("3 개선안") == []          # 「개선」을 단위로 읽지 않는다
    assert keys("45분석") == [(("45",), None)]
    assert keys("3개월") == [(("3",), "개월")]
    assert keys("2025 하반기") == []
    assert keys("2025 프로젝트") == [(("2025",), None)]

    # 장부 비교: 같은 값 다른 표기는 같은 숫자
    assert number_known((("4000",), "명"), led.keys)
    assert number_known((("420",), "개"), led.keys)
    assert not number_known((("420",), "명"), led.keys)
    assert not number_known((("8",), "분"), led.keys)     # 범위 한쪽만 쓰면 다른 숫자

    text = ("팀에서 혼자 구현했고\n상품 438개를 봤으며\n"
            "검토가 25분에서 0분이 되었다.\n오류는 12.4%였고 4,000명이 썼다.\n"
            "준비에 9시간 안팎이 걸렸고 비용은 7만 원이었다.\n")
    found = scan_text(text, led)
    kinds = [(k, raw) for _, k, raw, _, _ in found]
    assert ("avoid", "혼자 구현") in kinds, kinds
    assert ("avoid", "438개") in kinds, kinds
    assert ("avoid", "25분에서 0분") in kinds, kinds
    assert ("number", "7만 원") in kinds, kinds
    assert not any(raw.startswith("12.4") or raw.startswith("4,000") for _, raw in kinds), kinds
    assert not any(raw.startswith("9시간") for _, raw in kinds), kinds   # say 「9시간 안팎」 안에 있으니 금지 표현 아님
    assert not any(k == "number" and raw in ("438개", "25분", "0분") for k, raw in kinds), kinds
    assert ("avoid", "9시간") in [(k, raw) for _, k, raw, _, _ in scan_text("9시간 걸렸다", led)]
    # 띄어쓰기가 달라도 금지 표현으로 잡는다
    assert scan_text("혼자구현", led)[0][1] == "avoid"
    # 숫자 경계: 1,438개 안의 438개는 금지 표현이 아니다
    assert not any(k == "avoid" for _, k, _, _, _ in scan_text("1,438개", led))

    # 파일 형식과 줄 번호
    import tempfile
    d = tempfile.mkdtemp(prefix="claims_lint_")
    p_md = os.path.join(d, "a.md")
    with open(p_md, "w", encoding="utf-8") as f:
        f.write("첫 줄\n\n셋째 줄에 438개\n## 2. 5년 뒤 모습을 500자로 적어 주십시오 (438개)\n> 제한 1,500바이트, 83명 메모\n")
    # 제목 줄과 메모 줄의 숫자는 경고하지 않고, 금지 표현은 제목에서도 찾는다
    assert [(ln, k) for ln, k, *_ in lint_file(p_md, led)] == [(3, "avoid"), (4, "avoid")]
    assert keys("700자 이내, 1,500바이트, 300 bytes") == []
    assert keys("12자리 숫자") == [(("12",), None)]     # 「자리」는 글자 수 제한이 아니다
    p_html = os.path.join(d, "b.html")
    with open(p_html, "w", encoding="utf-8") as f:
        f.write("<html><head><title>t</title>\n<style>.a{width:500px}</style></head>\n"
                "<body><p data-n=\"999\">혼자 &nbsp;구현</p>\n<p>83명</p></body></html>\n")
    got = [(ln, k, raw) for ln, k, raw, *_ in lint_file(p_html, led)]
    assert (3, "avoid", "혼자 \xa0구현") in got or any(ln == 3 and k == "avoid" for ln, k, _ in got), got
    assert (4, "number", "83명") in got, got
    assert not any(raw.startswith("500") or raw.startswith("999") for _, _, raw in got), got
    p_json = os.path.join(d, "c.json")
    with open(p_json, "w", encoding="utf-8") as f:
        json.dump({"experiences": [{"id": "exp-a", "results": ["상품 500개를 확인", "4천 명이 사용"],
                                    "evidence": ["shots/2024/img_33.png"]}]}, f, ensure_ascii=False, indent=1)
    got = lint_file(p_json, led)
    assert len(got) == 1 and got[0][1] == "avoid" and got[0][5] == "experiences[0].results[0]", got
    assert got[0][0] == 6, got   # {, "experiences", {, "id", "results", 그다음 줄

    # 빼는 줄: 「피할 말:」, 「avoid:」로 시작하는 줄과 claims-lint: skip 표시가 있는 줄
    p_skip = os.path.join(d, "skip.md")
    with open(p_skip, "w", encoding="utf-8") as f:
        f.write("- 피할 말: 438개, 혼자 구현, 91명\n"
                "**피할 말:** 500개\n"
                "  1. Avoid: 438개\n"
                "> - 피할말 : 500개\n"
                "438개 <!-- claims-lint: skip -->\n"
                "# claims-lint: skip 혼자 구현\n"
                "438개를 매일 봅니다\n"
                "피할 말이 많았던 91명\n")
    got = [(ln, k, raw) for ln, k, raw, *_ in lint_file(p_skip, led)]
    assert got == [(7, "avoid", "438개"), (8, "number", "91명")], got
    p_skip_html = os.path.join(d, "skip.html")
    with open(p_skip_html, "w", encoding="utf-8") as f:
        f.write("<p>438개</p><!-- claims-lint: skip -->\n<li>피할 말: 438개</li>\n<p>438개</p>\n")
    got = [(ln, k) for ln, k, *_ in lint_file(p_skip_html, led)]
    assert got == [(3, "avoid")], got
    p_skip_json = os.path.join(d, "skip.json")
    with open(p_skip_json, "w", encoding="utf-8") as f:
        json.dump({"cards": [{"say": "420여 개", "avoid_line": "피할 말: 438개"}, {"note": "438개 # claims-lint: skip"},
                             {"say": "438개"}]}, f, ensure_ascii=False, indent=1)
    got = lint_file(p_skip_json, led)
    assert [(g[1], g[5]) for g in got] == [("avoid", "cards[2].say")], got

    # 경험 은행 검사
    exp = {"experiences": [
        {"id": "exp-a", "title": "가", "share": "ok", "claims": ["c-goods"], "results": ["420여 개 확인"]},
        {"id": "exp-a", "title": "나", "share": "public", "claims": ["c-none"], "results": ["15곳에 배포"]},
        {"id": "Exp_B", "title": "", "share": "private", "claims": []},
    ]}
    errs, warns = check_bank(exp, claims)
    joined = "\n".join(errs)
    assert "두 번" in joined and "public" in joined and "c-none" in joined and "Exp_B" in joined and "title" in joined, errs
    assert any("15곳" in w for w in warns), warns
    bad_claims = {"claims": [{"id": "c-x", "say": "", "basis": "느낌", "avoid": "x"}, {"id": "c-x", "say": "1", "basis": "측정"}],
                  "phrases": [{"avoid": [], "say": ""}]}
    errs, warns = check_bank({"experiences": []}, bad_claims)
    joined = "\n".join(errs)
    assert "basis" in joined and "say가 비었" in joined and "avoid는 목록" in joined and "두 번" in joined, errs
    assert any("source" in w for w in warns), warns
    errs, warns = check_bank({"experiences": [exp["experiences"][0]]}, claims)
    assert errs == [], errs

    # 명령줄: 종료 코드
    p_claims = os.path.join(d, "claims.json")
    with open(p_claims, "w", encoding="utf-8") as f:
        json.dump(claims, f, ensure_ascii=False)
    p_clean = os.path.join(d, "clean.txt")
    with open(p_clean, "w", encoding="utf-8") as f:
        f.write("상품 420여 개를 매일 봅니다. 시간은 따로 재지는 못했습니다.\n")
    p_warn = os.path.join(d, "warn.txt")
    with open(p_warn, "w", encoding="utf-8") as f:
        f.write("고객 83명을 만났습니다.\n")
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        assert main([p_clean, "--claims", p_claims]) == 0
        assert main([p_warn, "--claims", p_claims]) == 0
        assert main([p_warn, "--claims", p_claims, "--strict"]) == 1
        assert main([p_md, "--claims", p_claims]) == 1
        assert main([d, "--claims", p_claims]) == 1          # 폴더
    with contextlib.redirect_stderr(io.StringIO()):
        assert main([p_clean, "--claims", os.path.join(d, "none.json")]) == 2


if __name__ == "__main__":
    sys.exit(main())
