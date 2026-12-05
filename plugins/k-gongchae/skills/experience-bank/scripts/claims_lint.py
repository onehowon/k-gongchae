#!/usr/bin/env python3
"""주장 장부 검사기. 자기소개서, 포트폴리오, 면접 답변이 주장 장부(claims.json)와 어긋나는지 본다.

찾는 것
  1. 금지 표현: claims[].avoid와 phrases[].avoid에 적은 말. 오류로 센다.
     띄어쓰기는 어느 쪽으로 달라도 같은 말로 본다. 「혼자구현」은 「혼자 구현」을, 「혼자 구현」은 「혼자구현」을 잡는다.
     say 문구도 같은 방식으로 찾는다. say 문구가 그 자리를 덮고 있으면 세지 않는다
     (say 「9시간 안팎」 속의 avoid 「9시간」).
  2. 범위: scope(경험 id 목록)가 있는 규칙은 그 경험을 쓴 글에만 적용한다. 어느 경험을 쓴 글인지는
     --exp로 알려 준다. --exp가 없으면 범위가 있는 규칙은 경고로 센다.
  3. 함께 쓸 말: claims[].with의 낱말은 그 항목의 숫자와 같은 문장에 있어야 한다. 없으면 오류.
  4. 숫자: 본문 숫자마다 값과 단위가 같은 장부 항목을 찾고, 숫자가 든 문장과 앞뒤 문장에
     그 항목의 say나 about 낱말이 있는지 본다. scope가 --exp와 겹치면 맥락이 맞는 것으로 본다.
       장부에 없는 숫자(경고)  값과 단위가 같은 항목이 없다
       맥락 다름(경고)        값과 단위는 같은 항목이 있지만, 문장에 그 항목의 낱말이 없다
       순위(참고)            장부에 없는 순위(1위, 2등). 회사 소개에 흔해서 실패로 세지 않는다
       확인 필요(경고)        status가 「확인 필요」인 항목을 썼다
     「3천 명」과 「3,000명」은 같은 숫자로 보고, 「약」, 「여」는 비교에서 뺀다.
     화폐 단위는 원, 만 원, 억 원, 달러($), 불, 엔, 유로를 읽는다.
     보지 않는 숫자: 날짜(2025.03, 03.14, 6/15, 3월 2일), 연도(2026, 「XYZ 2026」), 시각(14:30),
     전화번호, 인터넷 주소, 글자 수(700자, 300~500자), 목록과 문항 번호(「1.」, 「3번 문항」),
     쪽 번호(p. 12, (12쪽), 쪽 번호만 있는 줄), 순서를 뜻하는 말(1차, 2학년, 3번째),
     영문 이름 뒤 숫자(Python 3, iPhone 15), 03처럼 0으로 시작하는 번호, 단위 없는 한 자리 숫자.
  5. --check-bank: 경험 은행과 장부의 형식(id, share, basis, status, with, scope, share_note, mask, public_where)과
     경험 문장(title, problem, role, team, actions, results)의 금지 표현, 함께 쓸 말, 숫자.
     evidence, id, share_note, mask는 문장으로 보지 않는다.
  6. 가릴 말: --bank로 경험 은행을 주면 경험의 mask에 적은 말(고객 이름, 사내 시스템 이름)을 찾는다. 오류로 센다.
     --exp를 주면 그 경험의 mask만, 없으면 모든 경험의 mask를 찾는다. 띄어쓰기와 영문 대소문자는 무시하고,
     영문·숫자로 끝나는 말은 낱말 경계를 본다(「GNA」는 「GNA는」을 잡고 「GNAX」는 잡지 않는다).

읽는 파일: .md .txt(그대로), .html .htm(태그를 지우고), .json(문자열 값만).
폴더를 주면 그 안의 위 확장자 파일을 모두 본다. JSON에서는 id, evidence, scope, share, share_note, mask 값과
파일 경로처럼 보이는 값을 건너뛴다.

빼는 줄
  - 목록 기호와 공백을 떼고 「피할 말:」이나 「avoid:」로 시작하는 줄. 면접 답변 카드처럼 금지 표현을 일부러 적어 둔 줄이다.
  - 「claims-lint: skip」 표시가 있는 줄. <!-- claims-lint: skip --> 처럼 주석 안에 둬도 된다.

사용
  python3 -I claims_lint.py <파일 또는 폴더...> --claims 채용/_공통/claims.json [--claims <회사 폴더>/claims.json]
                             [--exp exp-a,exp-b] [--bank 채용/_공통/experiences.json] [--strict]
  python3 -I claims_lint.py --claims 채용/_공통/claims.json --check-bank 채용/_공통/experiences.json
  python3 -I claims_lint.py --selftest

종료 코드: 0 깨끗함, 1 발견(경고는 --strict일 때만 1, 참고는 세지 않음), 2 입력 오류.
"""
import argparse
import bisect
import html
import json
import os
import re
import sys
from decimal import Decimal

SHARE_VALUES = ("ok", "anonymize", "private")
BASIS_VALUES = ("측정", "추정", "못 잼", "공개 자료")
UNCONFIRMED = "확인 필요"
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TEXT_EXT = (".md", ".txt", ".markdown")
HTML_EXT = (".html", ".htm")
JSON_EXT = (".json",)
# --check-bank가 문장으로 검사하는 경험 필드
BANK_FIELDS = ("title", "problem", "role", "team", "actions", "results")
# JSON을 문서로 읽을 때 문장이 아니라서 건너뛰는 값
JSON_SKIP_KEYS = {"id", "evidence", "scope", "share", "share_note", "mask"}
JSON_ID_LIST_KEYS = {"claims"}   # 문자열 목록일 때만(경험의 장부 id 목록)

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


def looks_like_path(s):
    """파일 경로나 주소처럼 보이는 값인지. 경로에는 공백이 들어 있을 수 있다."""
    t = s.strip()
    if not t or "\n" in t or not re.search(r"[/\\]", t):
        return False
    if not re.search(r"\s", t):
        return True
    if re.match(r"(?:~|\.{1,2})?[/\\]|[A-Za-z]:[\\/]", t):
        return True
    return bool(re.search(r"\.[A-Za-z0-9]{1,8}$", t)) and not re.search(r"[.!?。]\s", t)


def json_segments(raw):
    """JSON의 문자열 값마다 (줄 번호, 값, 경로)를 돌려준다. 키, 경로처럼 보이는 값, JSON_SKIP_KEYS 아래 값은 건너뛴다."""
    data = json.loads(raw)
    segs, cur = [], [0]

    def locate(s):
        for tok in (json.dumps(s, ensure_ascii=False), json.dumps(s)):
            i = raw.find(tok, cur[0])
            if i >= 0:
                cur[0] = i + len(tok)
                return raw.count("\n", 0, i) + 1
        return 0

    def walk(node, path, emit):
        if isinstance(node, dict):
            for k, v in node.items():
                locate(k)
                skip = k in JSON_SKIP_KEYS or (
                    k in JSON_ID_LIST_KEYS and isinstance(v, list) and all(isinstance(x, str) for x in v))
                walk(v, "%s.%s" % (path, k) if path else k, emit and not skip)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, "%s[%d]" % (path, i), emit)
        elif isinstance(node, str):
            line = locate(node)   # 건너뛰는 값도 찾아 둬야 다음 값의 줄 번호가 맞는다
            if emit and not looks_like_path(node):
                segs.append((line, node, path))

    walk(data, "", True)
    return segs


def json_parent(path):
    """맥락을 함께 볼 묶음. experiences[0].results[1]은 experiences[0], stats[0].value는 stats[0]."""
    p = re.sub(r"(?:\[\d+\])+$", "", path or "")
    return re.sub(r"\.?[^.\[\]]+$", "", p)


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
            "회차", "달러", "유로", "프로", "곳", "개", "명", "건", "분", "초", "일", "주", "달", "년", "회", "번",
            "배", "원", "불", "엔", "쪽", "장", "종", "위", "점", "대", "권", "편", "줄", "행", "칸", "등", "통", "팀",
            "평", "인", "월", "시", "차", "기", "호", "층", "세", "살", "째"]
UNITS_ASCII = ["km", "kg", "ms", "KB", "MB", "GB", "TB", "USD", "KRW", "EUR", "JPY", "%", "x", "X"]
UNITS = sorted(UNITS_KO + UNITS_ASCII, key=len, reverse=True)
UNIT_ALIAS = {"퍼센트": "%", "프로": "%", "X": "x", "불": "달러", "USD": "달러", "KRW": "원", "EUR": "유로", "JPY": "엔"}
SKIP_UNITS = {"학년", "학기", "번째", "교시", "회차", "월", "시", "차", "기", "호", "층", "세", "살", "째"}
RANK_UNITS = {"위", "등"}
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
    # 글자 수 제한(「700자」, 「300~500자」, 「512자 (518)」, 「1,500바이트」)은 경험의 숫자가 아니다
    re.compile(r"(?<![\d,])\d[\d,]*(?:\s?[~∼〜\-–]\s?\d[\d,]*)?\s?(?:자|바이트|bytes?)(?:\s?\(\d[\d,]*\))?"
               r"(?:(?![가-힣A-Za-z])|(?=[이가을를은는로와과의에도만내라입였씩까]))"),
    # 쪽 번호: p. 12, pp. 3-5, (12쪽), 12쪽 참고, 쪽 번호만 있는 줄(「- 3 -」, 「3 / 12」)
    re.compile(r"(?<![A-Za-z])[pP]{1,2}\.\s?\d+(?:\s?[~\-–]\s?\d+)?"),
    re.compile(r"[(（]\s?\d+\s?(?:쪽|페이지|p)\s?[)）]"),
    re.compile(r"\d+\s?(?:쪽|페이지)\s?(?:참고|참조)"),
    re.compile(r"(?m)^[ \t]*[-–—(]?[ \t]*\d{1,3}(?:[ \t]*/[ \t]*\d{1,3})?[ \t]*[-–—)]?[ \t]*$"),
]
# 마크다운의 제목 줄(자기소개서에서는 회사가 쓴 문항)과 「>」 메모 줄은 숫자 경고에서 뺀다
MD_SKIP_LINES = re.compile(r"(?m)^[ \t]*(?:#{1,6}\s|>).*$")
DATE_MD_RE = re.compile(r"(?:0?[1-9]|1[0-2])\.(?:0[1-9]|[12]\d|3[01])")          # 03.14
DATE_SLASH_RE = re.compile(r"(?:0?[1-9]|1[0-2])/(?:0?[1-9]|[12]\d|3[01])(?![\d/])")  # 6/15
YEAR_RE = re.compile(r"(?:19|20)\d{2}")
# 「N번」 뒤에 이 말이 오면 횟수다(「3번 만에」). 아니면 문항 번호로 본다(「1번 문항」, 「2번 첫 문단」)
COUNT_AFTER_RE = re.compile(r"\s?(?:씩|이나|만에|넘게|이상|이하|정도|가량|쯤|밖에|뿐|의\s|에\s?걸쳐)")
LIST_PREFIX_RE = re.compile(r"[ \t]*(?:(?:[-*+>#]+|\*\*|__)[ \t]*)*(?:문항[ \t]*)?")
LIST_AFTER_RE = re.compile(r"[.)](?=\s|$|\*|_|[가-힣A-Za-z「\"'])")
NAME_BEFORE_RE = re.compile(r"[A-Za-z][A-Za-z0-9+#.\-]*[ \t]$")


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
        raws = [NUM_RE.match(masked, s).group(0)]
        val, j, has_mag = _number_at(masked, s)
        j = _approx_at(masked, j)
        unit_spaced = masked[j:j + 1] == " "
        unit, j = _unit_at(masked, j)
        unit_spaced = unit is not None and unit_spaced
        vals = [val]
        r = RANGE_RE.match(masked, j)
        if r:
            raw2 = NUM_RE.match(masked, r.end()).group(0)
            val2, j2, mag2 = _number_at(masked, r.end())
            j2 = _approx_at(masked, j2)
            unit2, j2 = _unit_at(masked, j2)
            if unit is None or unit2 is None or unit == unit2:
                vals.append(val2)
                raws.append(raw2)
                unit = unit or unit2
                has_mag = has_mag or mag2
                j = j2
        i = j
        nxt = masked[j:j + 1]
        if unit is None and nxt.isascii() and nxt.isalpha():
            continue  # 3D, 5G 같은 이름
        if unit is None and prev and prev in "$＄":
            unit = "달러"
        elif unit is None and prev and prev in "₩￦":
            unit = "원"
        if unit in SKIP_UNITS:
            continue
        bare = unit is None and not has_mag
        line_start = masked.rfind("\n", 0, s) + 1
        if bare and LIST_PREFIX_RE.fullmatch(masked, line_start, s) and LIST_AFTER_RE.match(masked, j):
            continue  # 목록 번호, 문항 번호(「2.」)
        if not has_mag and (unit is None or unit_spaced) and all(DATE_MD_RE.fullmatch(x) for x in raws):
            continue  # 연도 없는 날짜 03.14(「03.14 회의」의 「회」는 단위가 아니다)
        if bare and DATE_SLASH_RE.match(masked, s):
            continue  # 6/15
        if bare and all(YEAR_RE.fullmatch(x) for x in raws):
            continue  # 연도(이름 속 「2026」 포함)
        if bare and len(raws[0]) > 1 and raws[0][0] == "0" and "." not in raws[0]:
            continue  # 03 같은 쪽, 순번 표시
        if bare and NAME_BEFORE_RE.search(masked[max(0, s - 40):s]):
            continue  # Python 3, iPhone 15 같은 이름
        if bare and re.search(r"/\s?$", masked[max(0, s - 2):s]):
            continue  # 「3 / 12」의 뒷수
        if unit == "번" and len(vals) == 1 and val < 10 and not COUNT_AFTER_RE.match(masked, j):
            continue  # 문항 번호(「1번」, 「3·4번」)
        if bare and len(vals) == 1 and val < 10:
            continue
        key = (tuple(_fmt(v) for v in vals), UNIT_ALIAS.get(unit, unit))
        out.append((s, j, text[s:j].strip(), key))
    return out


def _compatible(key, other):
    """값이 같고, 단위가 같거나 한쪽에 단위가 없다."""
    return key[0] == other[0] and (key[1] is None or other[1] is None or key[1] == other[1])


def number_known(key, ledger_keys):
    return any(_compatible(key, k) for k in ledger_keys)


# ---------------------------------------------------------------- 맥락 낱말

NUM_UNIT_RE = re.compile(r"[$₩＄￦]?\d[\d,.]*(?:\s?[십백천만억조]+)?(?:\s?[여餘])?(?:\s?(?:%s))?"
                         % "|".join(re.escape(u) for u in UNITS))
CTX_STOP = {"기준", "정도", "이상", "이하", "가량", "안팎", "가운데", "그중", "모두", "함께", "직접", "따로", "통해",
            "위해", "대한", "관한", "같은", "있다", "있습니다", "없다", "없습니다", "했다", "했습니다", "됐다", "됐습니다",
            "되었다", "되었습니다", "줄었다", "줄었습니다", "늘었다", "늘었습니다", "만에", "동안", "에서", "으로", "까지",
            "부터", "재지는", "못했습니다", "못했다"}
STOP1 = set("약여중및등수것때한두세네각총전후위쯤간뒤앞안밖곳개명건분초일주달년회번배원쪽장종점대권편줄행칸통평인"
            "월시차기호층살째씩만의을를이가은는에와과도로")
JOSA_TAIL = sorted(["에서는", "으로는", "에서", "으로", "에게", "부터", "까지", "하는", "하고", "했던", "한다", "이다",
                    "보다", "처럼", "마다", "은", "는", "이", "가", "을", "를", "의", "에", "와", "과", "도", "로", "만",
                    "한", "된", "할", "던"], key=len, reverse=True)


def _strip_tail(tok):
    if len(tok) >= 3:
        for t in JOSA_TAIL:
            if tok.endswith(t) and len(tok) - len(t) >= 2:
                return tok[:-len(t)]
    return tok


def ctx_words(say, about):
    """맥락 낱말. say에서는 숫자 옆 낱말을 한 글자짜리까지, about에서는 두 글자 이상만 모은다."""
    out = set()
    for src, min_len in ((say, 1), (about, 2)):
        for tok in re.findall(r"[가-힣]+|[A-Za-z][A-Za-z0-9+#]*", NUM_UNIT_RE.sub(" ", src or "")):
            if tok.isascii():
                if len(tok) >= 2:
                    out.add(tok.lower())
                continue
            tok = _strip_tail(tok)
            if len(tok) < min_len or tok in CTX_STOP or (len(tok) == 1 and tok in STOP1):
                continue
            out.add(tok)
    return out


def _nospace(s):
    return re.sub(r"\s+", "", s).lower()


def _ctx_fits(words, ns):
    for w in words:
        if w in ns or (len(w) >= 3 and _is_hangul(w[0]) and w[:2] in ns):
            return True
    return False


# ---------------------------------------------------------------- 장부


def phrase_re(p):
    """띄어쓰기를 어느 쪽으로 달리 써도 찾는 정규식. 숫자 안(「1,438」)에는 공백을 끼우지 않는다."""
    chars = [ch for ch in str(p) if not ch.isspace()]
    if not chars:
        return re.compile(r"(?!x)x")
    body = re.escape(chars[0])
    for a, b in zip(chars, chars[1:]):
        if not (a in "0123456789.," and b in "0123456789.,"):
            body += r"\s*"
        body += re.escape(b)
    pre = r"(?<![\d.,])" if chars[0].isdigit() else ""
    post = r"(?!\d)" if chars[-1].isdigit() else ""
    return re.compile(pre + body + post, re.I)


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        return list(v)
    return [v]


def is_unconfirmed(status):
    return re.sub(r"\s+", "", str(status or "")) == re.sub(r"\s+", "", UNCONFIRMED)


def _scope_state(scope, exp):
    """True 적용, False 적용 안 함, None 모름(--exp 없음)."""
    if not scope:
        return True
    if exp is None:
        return None
    return bool(scope & exp)


class Ledger:
    def __init__(self, doc):
        self.rules = []     # (정규식, avoid 원문, say, 설명, scope)
        self.entries = []   # claims와 phrases 항목마다 say, 숫자 키, 맥락 낱말
        doc = doc if isinstance(doc, dict) else {}
        claims = doc.get("claims", [])
        phrases = doc.get("phrases", [])
        for c in claims if isinstance(claims, list) else []:
            if isinstance(c, dict):
                cid = str(c.get("id", "?") or "?")
                about = str(c.get("about", "") or "")
                self._entry("claim", cid, c, "%s, %s" % (cid, about) if about else cid, about)
        for i, p in enumerate(phrases if isinstance(phrases, list) else []):
            if isinstance(p, dict):
                self._entry("phrase", "phrases[%d]" % i, p, str(p.get("why", "") or "표현 규칙"), "")
        self.keys = [k for e in self.entries for k in e["keys"]]

    def _entry(self, kind, eid, d, note, about):
        say = str(d.get("say", "") or "")
        scope = {str(x).strip() for x in _as_list(d.get("scope")) if str(x).strip()}
        for a in _as_list(d.get("avoid")):
            a = str(a).strip()
            if a:
                self.rules.append((phrase_re(a), a, say, note, scope))
        withs = [str(w).strip() for w in _as_list(d.get("with")) if str(w).strip()] if kind == "claim" else []
        self.entries.append({
            "kind": kind, "id": eid, "say": say, "note": note, "scope": scope,
            "say_re": phrase_re(say) if say.strip() else None,
            "keys": [k for _, _, _, k in parse_numbers(say)] if say.strip() else [],
            "ctx": ctx_words(say, about),
            "say_ctx": bool(ctx_words(say, "")),   # say에 숫자 말고 낱말이 있는지
            "with": [(w, phrase_re(w)) for w in withs],
            "unconfirmed": kind == "claim" and is_unconfirmed(d.get("status")),
        })

    def candidates(self, key):
        return [e for e in self.entries if e["kind"] == "claim" and number_known(key, e["keys"])]

    def phrase_known(self, key):
        return any(e["kind"] == "phrase" and number_known(key, e["keys"]) for e in self.entries)


def merge_claims(named_docs):
    """장부 여러 개를 하나로 합친다. [(경로, 내용)]을 받아 (합친 장부, 형식 오류)를 돌려준다.
    뒤 파일의 claims 항목이 같은 id의 앞 항목을 바꾸고, phrases는 모두 더한다. 한 파일 안의 중복 id는 남겨 검사가 잡게 한다."""
    if len(named_docs) == 1:
        return named_docs[0][1], []
    errs, claims, phrases = [], [], []
    for path, d in named_docs:
        cs = d.get("claims", []) if isinstance(d, dict) else None
        ps = d.get("phrases", []) if isinstance(d, dict) else None
        if not isinstance(cs, list):
            errs.append("%s: claims가 목록이 아닙니다" % path)
            cs = []
        if not isinstance(ps, list):
            errs.append("%s: phrases가 목록이 아닙니다" % path)
            ps = []
        ids = {c.get("id") for c in cs if isinstance(c, dict) and c.get("id")}
        claims = [c for c in claims if not (isinstance(c, dict) and c.get("id") in ids)] + cs
        phrases += ps
    return {"claims": claims, "phrases": phrases}, errs


# ---------------------------------------------------------------- 글 검사

SENT_END_RE = re.compile(r"[.!?。！？](?=[\s\"'」』)\]]|$)|\n")


def scan_text(text, ledger, markdown=False, exp=None, linked=(), extra="", report_status=True):
    """한 덩어리 글에서 (시작 위치, 종류, 찾은 말, say, 설명) 목록을 돌려준다.
    종류: avoid(오류), with(오류), avoid_scope, with_scope, context, number, status(경고), rank(참고).
    avoid와 avoid_scope의 say 칸은 대신 쓸 말, with의 say 칸은 빠진 낱말이다.
    exp는 이 글에 쓴 경험 id 집합(없으면 None), linked는 맥락이 맞는 것으로 볼 장부 id, extra는 맥락으로 함께 볼 글.
    markdown이면 제목 줄과 「>」 메모 줄의 숫자는 보지 않는다(금지 표현은 찾는다)."""
    exp = {str(x) for x in exp} if exp is not None else None
    linked = set(linked or ())
    starts, ends, a = [], [], 0
    for m in SENT_END_RE.finditer(text):
        starts.append(a)
        ends.append(m.end())
        a = m.end()
    starts.append(a)
    ends.append(len(text))

    def sent_index(pos):
        return bisect.bisect_right(starts, pos) - 1

    def sentence(k):
        return text[starts[k]:ends[k]]

    windows = {}

    def window(k):
        """숫자가 든 문장과 앞뒤 문장, 그리고 extra를 공백 없이 소문자로."""
        if k in windows:
            return windows[k]
        parts = [sentence(k)]
        for step in (-1, 1):
            n = k + step
            while 0 <= n < len(starts) and not sentence(n).strip():
                n += step
            if 0 <= n < len(starts):
                parts.append(sentence(n))
        windows[k] = _nospace(" ".join(parts) + " " + extra)
        return windows[k]

    def inside(span, spans):
        return any(x <= span[0] and span[1] <= y for x, y in spans)

    say_hits = []
    for ent in ledger.entries:
        if ent["say_re"] is not None:
            say_hits += [(m.start(), m.end(), ent) for m in ent["say_re"].finditer(text) if m.end() > m.start()]
    say_spans = [(x, y) for x, y, _ in say_hits]

    hits = []
    for rx, phrase, say, note, scope in ledger.rules:
        state = _scope_state(scope, exp)
        if state is False:
            continue
        kind = "avoid" if state else "avoid_scope"
        if kind == "avoid_scope":
            note = "%s · 범위 %s" % (note, ", ".join(sorted(scope)))
        for m in rx.finditer(text):
            if m.end() > m.start() and not inside(m.span(), say_spans):
                hits.append((m.start(), m.end(), phrase, say, note, kind))
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0]), h[5] != "avoid"))
    found, taken = [], []
    for s, e, phrase, say, note, kind in hits:
        if any(not (e <= x or s >= y) for x, y in taken):
            continue
        taken.append((s, e))
        found.append((s, kind, text[s:e], say, note))

    reported = set()   # (문장, 장부 id, 종류): 한 문장에 같은 알림을 두 번 내지 않는다

    def report(k, kind, pos, raw, say, note, ent_id):
        if (k, ent_id, kind) not in reported:
            reported.add((k, ent_id, kind))
            found.append((pos, kind, raw, say, note))

    if report_status:
        for x, y, ent in say_hits:
            if ent["unconfirmed"] and _scope_state(ent["scope"], exp) is not False:
                report(sent_index(x), "status", x, text[x:y], ent["say"], ent["note"], ent["id"])

    def fits(ent, k):
        if ent["id"] in linked:
            return True
        state = _scope_state(ent["scope"], exp)
        if state is False:
            return False
        if state is True and ent["scope"]:
            return True
        ns = window(k)
        # 면접 카드처럼 숫자 옆에 장부 id(「[c-signups]」)를 적어 두었으면 맥락이 맞는 것으로 본다
        return not ent["ctx"] or ent["id"].lower() in ns or _ctx_fits(ent["ctx"], ns)

    number_text = MD_SKIP_LINES.sub(_blank, text) if markdown else text
    for s, e, raw, key in parse_numbers(number_text):
        if any(not (e <= x or s >= y) for x, y in taken):
            continue
        k = sent_index(s)
        rank = key[1] in RANK_UNITS
        cover = [ent for x, y, ent in say_hits if x <= s and e <= y]
        if any(ent["kind"] == "phrase" for ent in cover):
            continue
        # say 문구를 그대로 쓴 숫자는 그 항목의 것이다. 다만 say가 숫자뿐이면(「3만 원」) about 낱말로 맥락을 본다
        owner = next((ent for ent in cover if number_known(key, ent["keys"])
                      and _scope_state(ent["scope"], exp) is not False
                      and (ent["say_ctx"] or fits(ent, k))), None)
        if owner is None and cover and not any(number_known(key, ent["keys"]) for ent in cover):
            continue  # say 문구 안에 있지만 그 say의 숫자로 읽히지 않는 경우
        if owner is None:
            cands = ledger.candidates(key)
            fitting = [ent for ent in cands if fits(ent, k)]
            if fitting:
                ok = [ent for ent in fitting if all(rx.search(sentence(k)) for _, rx in ent["with"])]
                owner = (ok or fitting)[0]
            else:
                withs = [ent for ent in cands if ent["with"] and _scope_state(ent["scope"], exp) is not False]
                if withs:
                    owner = withs[0]
                elif ledger.phrase_known(key):
                    continue
                elif cands:
                    if rank:
                        found.append((s, "rank", raw, "", ""))
                    else:
                        ids = ", ".join(ent["id"] for ent in cands[:3])
                        found.append((s, "context", raw, cands[0]["say"], ids + (
                            " · " + cands[0]["note"].split(", ", 1)[1] if ", " in cands[0]["note"] else "")))
                    continue
                else:
                    found.append((s, "rank" if rank else "number", raw, "", ""))
                    continue
        missing = [w for w, rx in owner["with"] if not rx.search(sentence(k))]
        if missing:
            kind = "with_scope" if _scope_state(owner["scope"], exp) is None else "with"
            report(k, kind, s, raw, "、".join("「%s」" % w for w in missing), owner["note"], owner["id"])
        if report_status and owner["unconfirmed"]:
            report(k, "status", s, raw, owner["say"], owner["note"], owner["id"])
    found.sort(key=lambda f: f[0])
    return found


def mask_re(term):
    """가릴 말을 찾는 정규식. portfolio, resume 생성기와 같은 규칙이다: 띄어쓰기와 영문 대소문자는 무시하고,
    영문·숫자로 끝나는 말은 낱말 경계를 본다."""
    chars = [c for c in str(term) if not c.isspace()]
    if not chars:
        return None
    word = lambda c: c.isascii() and c.isalnum()
    return re.compile(("(?<![A-Za-z0-9])" if word(chars[0]) else "") + r"\s*".join(re.escape(c) for c in chars) +
                      ("(?![A-Za-z0-9])" if word(chars[-1]) else ""), re.I)


def bank_masks(exp_doc, exp=None):
    """경험 은행의 가릴 말 [(정규식, 가릴 말, 경험 id)]. exp가 있으면 그 경험의 mask만, 없으면 모든 경험의 mask."""
    out = []
    exps = exp_doc.get("experiences") if isinstance(exp_doc, dict) else None
    for e in exps if isinstance(exps, list) else []:
        if not isinstance(e, dict) or (exp is not None and str(e.get("id")) not in exp):
            continue
        m = e.get("mask") or []
        for term in (m if isinstance(m, list) else [m]):
            term = str(term).strip()
            if term:
                out.append((mask_re(term), term, str(e.get("id"))))
    return out


def lint_file(path, ledger, exp=None, masks=()):
    """[(줄, 종류, 찾은 말, say, 설명, JSON 경로)]. 종류 mask의 say 칸은 가릴 말, 설명 칸은 경험 id다."""
    out = []
    markdown = path.lower().endswith((".md", ".markdown"))
    segs = load_segments(path)
    groups = {}
    if path.lower().endswith(JSON_EXT):
        for _, text, jpath in segs:
            groups.setdefault(json_parent(jpath), []).append(text)
    for line0, text, jpath in segs:
        extra = " ".join(groups.get(json_parent(jpath), [])) if jpath is not None else ""
        found = scan_text(text, ledger, markdown, exp=exp, extra=extra)
        found += [(m.start(), "mask", m.group(0), term, eid) for rx, term, eid in masks for m in rx.finditer(text)]
        found.sort(key=lambda f: f[0])
        for pos, kind, raw, say, note in found:
            line = line0 + text.count("\n", 0, pos) if line0 else 0
            out.append((line, kind, raw, say, note, jpath))
    return out


# ---------------------------------------------------------------- 경험 은행 검사


def _str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)


def check_bank(exp_doc, claims_doc):
    """(오류 목록, 경고 목록, 참고 목록)"""
    errs, warns, notes = [], [], []
    claims = claims_doc.get("claims", [])
    if not isinstance(claims, list):
        return ["claims.json: claims가 목록이 아닙니다"], [], []
    exps = exp_doc.get("experiences") if isinstance(exp_doc, dict) else None
    eids_all = {e.get("id") for e in exps if isinstance(e, dict)} if isinstance(exps, list) else None

    def check_scope(v, where):
        if v is None:
            return
        if not _str_list(v):
            errs.append("%s: scope는 경험 id 목록이어야 합니다(예: [\"exp-a\"])" % where)
            return
        for x in v:
            if eids_all is not None and x not in eids_all:
                errs.append("%s: scope의 「%s」가 experiences.json에 없습니다" % (where, x))

    cids = set()
    says = []
    for i, c in enumerate(claims):
        where = "claims[%d]" % i
        if not isinstance(c, dict):
            errs.append("%s: 항목이 객체가 아닙니다" % where)
            continue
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
        if c.get("with") is not None and not _str_list(c.get("with")):
            errs.append("%s: with는 낱말 목록이어야 합니다(예: [\"새 책값\"])" % where)
        check_scope(c.get("scope"), where)
        status = c.get("status")
        if status not in (None, "") and not is_unconfirmed(status):
            errs.append("%s: status 「%s」는 「%s」만 씁니다. 확인이 끝났으면 status를 지웁니다" % (where, status, UNCONFIRMED))
        elif is_unconfirmed(status):
            notes.append("%s: 아직 사용자 확인 전입니다(status 「%s」). 확인받으면 status를 지웁니다" % (where, UNCONFIRMED))
        if basis in ("측정", "공개 자료") and not str(c.get("source", "") or "").strip():
            warns.append("%s: source가 비었습니다. 어디서 확인한 값인지 적어 두면 면접에서 답하기 쉽습니다" % where)
        says.append((cid, ("c", i), say))
    phrases = claims_doc.get("phrases", [])
    if not isinstance(phrases, list):
        errs.append("claims.json: phrases가 목록이 아닙니다")
        phrases = []
    for i, p in enumerate(phrases):
        if not isinstance(p, dict):
            errs.append("phrases[%d]: 항목이 객체가 아닙니다" % i)
            continue
        if not isinstance(p.get("avoid"), list) or not p.get("avoid"):
            errs.append("phrases[%d]: avoid 목록이 비었습니다" % i)
        if not str(p.get("say", "") or "").strip():
            errs.append("phrases[%d]: say가 비었습니다" % i)
        check_scope(p.get("scope"), "phrases[%d]" % i)
        says.append(("phrases[%d]" % i, ("p", i), str(p.get("say", "") or "")))
    for i, c in enumerate(claims):
        if not isinstance(c, dict) or not isinstance(c.get("avoid", []), list):
            continue
        for a in c.get("avoid", []):
            a = str(a)
            for owner, mark, say in says:
                if not a.strip() or not say.strip() or not phrase_re(a).search(say):
                    continue
                if mark != ("c", i):
                    warns.append("%s: avoid 「%s」가 %s의 say 「%s」 안에 들어 있어 그 문구 안에서는 잡지 않습니다"
                                 % (c.get("id"), a, owner, say))
                elif _nospace(a) == _nospace(say):
                    warns.append("%s: avoid 「%s」가 say와 같아 잡을 수 없습니다" % (c.get("id"), a))
                # 자기 say 안의 짧은 avoid(say 「9시간 안팎」, avoid 「9시간」)는 권하는 쓰임이라 알리지 않는다

    if not isinstance(exps, list):
        errs.append("experiences.json: experiences가 목록이 아닙니다")
        return errs, warns, notes
    ledger = Ledger(claims_doc)
    eids = set()
    for i, e in enumerate(exps):
        where = "experiences[%d]" % i
        if not isinstance(e, dict):
            errs.append("%s: 항목이 객체가 아닙니다" % where)
            continue
        eid = e.get("id", "")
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
        if e.get("share_note") is not None and not isinstance(e.get("share_note"), str):
            errs.append("%s: share_note는 문자열이어야 합니다" % where)
        if e.get("mask") is not None and not _str_list(e.get("mask")):
            errs.append("%s: mask는 가릴 말 목록이어야 합니다(예: [\"사아은행\", \"주간보고 봇\"])" % where)
        pw = e.get("public_where")
        if pw is not None and not isinstance(pw, str):
            errs.append("%s: public_where는 문자열이어야 합니다. where를 그대로 보여 줘도 되면 빈 문자열로 둡니다" % where)
        elif pw and _str_list(e.get("mask")):
            leak = [t for t in e["mask"] if mask_re(t) and mask_re(t).search(pw)]
            if leak:
                errs.append("%s: public_where 「%s」에 mask의 「%s」가 들어 있습니다" % (where, pw, leak[0]))
        refs = e.get("claims", [])
        if not isinstance(refs, list):
            errs.append("%s: claims는 목록이어야 합니다" % where)
            refs = []
        for r in refs:
            if r not in cids:
                errs.append("%s: claims의 「%s」가 claims.json에 없습니다" % (where, r))
        for field in BANK_FIELDS:
            val = e.get(field)
            if isinstance(val, str):
                items = [(field, val)]
            elif isinstance(val, list):
                items = [("%s[%d]" % (field, j), v) for j, v in enumerate(val) if isinstance(v, str)]
            else:
                items = []
            for label, sentence in items:
                for _, kind, raw, say, note in scan_text(sentence, ledger, exp={str(eid)}, linked=refs,
                                                         report_status=False):
                    if kind in ("avoid", "avoid_scope"):
                        errs.append("%s: %s에 금지 표현 「%s」. 대신 「%s」 (%s)" % (where, label, raw, say, note))
                    elif kind in ("with", "with_scope"):
                        errs.append("%s: %s의 「%s」: 같은 문장에 %s 낱말을 넣습니다 (%s)" % (where, label, raw, say, note))
                    elif kind == "context":
                        warns.append("%s: %s의 「%s」: 값과 단위는 장부 %s에 있지만 문장에 그 항목의 낱말이 없습니다"
                                     % (where, label, raw, note))
                    elif kind == "rank":
                        notes.append("%s: %s의 순위 「%s」: 장부에 없습니다" % (where, label, raw))
                    elif kind == "number":
                        warns.append("%s: %s의 「%s」가 장부 say에 없습니다" % (where, label, raw))
    return errs, warns, notes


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
    ap.add_argument("--claims", action="append", metavar="CLAIMS",
                    help="주장 장부 경로(예: 채용/_공통/claims.json). 여러 번 줄 수 있고, 뒤 파일의 항목이 같은 id의 앞 항목을 바꾼다")
    ap.add_argument("--exp", metavar="ID,ID", help="이 글에 쓴 경험 id(쉼표로 구분). scope가 있는 규칙을 이 경험에만 적용한다")
    ap.add_argument("--strict", action="store_true", help="경고도 실패로 센다(참고는 세지 않는다)")
    ap.add_argument("--check-bank", metavar="EXPERIENCES", help="경험 은행(예: 채용/_공통/experiences.json) 형식과 문장도 검사한다")
    ap.add_argument("--bank", metavar="EXPERIENCES",
                    help="경험 은행. 경험의 mask에 적은 가릴 말이 글에 있으면 오류로 센다(--exp가 있으면 그 경험의 mask만)")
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
    exp = None if a.exp is None else {x.strip() for x in a.exp.split(",") if x.strip()}
    named = []
    for p in a.claims:
        try:
            doc = load_json(p, "주장 장부")
        except SystemExit as e:
            print(e, file=sys.stderr)
            return 2
        if not isinstance(doc, dict):
            print("주장 장부 파일의 맨 바깥이 객체가 아닙니다: %s" % p, file=sys.stderr)
            return 2
        named.append((p, doc))
    claims_doc, merge_errs = merge_claims(named)
    ledger = Ledger(claims_doc)
    n_err, n_warn, n_info = len(merge_errs), 0, 0
    for msg in merge_errs:
        print("[형식] %s" % msg)

    if a.check_bank:
        try:
            exp_doc = load_json(a.check_bank, "경험 은행")
        except SystemExit as e:
            print(e, file=sys.stderr)
            return 2
        errs, warns, notes = check_bank(exp_doc, claims_doc)
        for msg in errs:
            print("%s: [형식] %s" % (a.check_bank, msg))
        for msg in warns:
            print("%s: [확인] %s (경고)" % (a.check_bank, msg))
        for msg in notes:
            print("%s: [참고] %s" % (a.check_bank, msg))
        n_err += len(errs)
        n_warn += len(warns)
        n_info += len(notes)

    masks = []
    if a.bank:
        try:
            bank_doc = load_json(a.bank, "경험 은행")
        except SystemExit as e:
            print(e, file=sys.stderr)
            return 2
        masks = bank_masks(bank_doc, exp)
        if exp is not None:
            exps = bank_doc.get("experiences") if isinstance(bank_doc, dict) else None
            known = {str(e.get("id")) for e in (exps if isinstance(exps, list) else []) if isinstance(e, dict)}
            for x in sorted(exp - known):
                print("[확인] --exp의 「%s」가 경험 은행에 없어 그 경험의 가릴 말은 보지 못했습니다 (경고)" % x)
                n_warn += 1

    for path in expand_paths(a.files):
        try:
            found = lint_file(path, ledger, exp, masks)
        except (OSError, ValueError) as e:
            print("%s: 읽지 못했습니다 (%s)" % (path, e), file=sys.stderr)
            return 2
        for line, kind, raw, say, note, jpath in found:
            loc = "%s:%d" % (path, line)
            tail = " (%s)" % jpath if jpath else ""
            if kind == "avoid":
                n_err += 1
                print("%s: [금지 표현] 「%s」 대신 「%s」 (%s)%s" % (loc, raw, say, note, tail))
            elif kind == "avoid_scope":
                n_warn += 1
                print("%s: [금지 표현·범위] 「%s」 대신 「%s」 (%s) (경고: 정해진 경험에만 쓰는 규칙입니다. "
                      "--exp로 이 글의 경험을 알려 주면 오류인지 가립니다)%s" % (loc, raw, say, note, tail))
            elif kind == "with":
                n_err += 1
                print("%s: [함께 쓸 말 빠짐] 「%s」: 같은 문장에 %s 낱말을 넣습니다 (%s)%s" % (loc, raw, say, note, tail))
            elif kind == "with_scope":
                n_warn += 1
                print("%s: [함께 쓸 말 빠짐] 「%s」: 같은 문장에 %s 낱말을 넣습니다 (%s) (경고: 범위가 정해진 항목이라 "
                      "--exp가 없으면 경고로 셉니다)%s" % (loc, raw, say, note, tail))
            elif kind == "context":
                n_warn += 1
                print("%s: [맥락 다름] 「%s」: 값과 단위는 장부 「%s」에 있지만 문장에 그 항목의 낱말이 없습니다 (%s) (경고)%s"
                      % (loc, raw, say, note, tail))
            elif kind == "status":
                n_warn += 1
                print("%s: [확인 필요] 「%s」: 장부 항목이 아직 사용자 확인 전입니다 (%s) (경고)%s" % (loc, raw, note, tail))
            elif kind == "mask":
                n_err += 1
                print("%s: [가릴 말] 「%s」: 경험 %s의 mask에 적은 말입니다. 지우거나 바꿔 씁니다%s" % (loc, raw, note, tail))
            elif kind == "rank":
                n_info += 1
                print("%s: [순위] 「%s」: 장부에 없는 순위입니다. 회사 소개라면 그대로 둡니다 (참고)%s" % (loc, raw, tail))
            else:
                n_warn += 1
                print("%s: [장부에 없는 숫자] 「%s」 (경고)%s" % (loc, raw, tail))

    info = ", 참고 %d건" % n_info if n_info else ""
    if n_err or n_warn:
        print("오류 %d건, 경고 %d건%s%s" % (n_err, n_warn, info,
                                         "" if a.strict else ". 경고만 있으면 통과로 봅니다(--strict로 바꿀 수 있음)"))
    else:
        print("깨끗합니다" + (" (참고 %d건)" % n_info if n_info else ""))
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
            {"id": "c-money", "about": "교재 구입 비용", "say": "3만 원", "basis": "공개 자료", "source": "가격표", "avoid": []},
        ],
        "phrases": [{"avoid": ["혼자 구현", "단독 구현"], "say": "팀에서 맡은 부분을 구현", "why": "팀 작업이었다"}],
    }
    led = Ledger(claims)

    def keys(t):
        return [k for _, _, _, k in parse_numbers(t)]

    def kinds(t, ledger=led, **kw):
        return [(k, raw) for _, k, raw, _, _ in scan_text(t, ledger, **kw)]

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

    # [고침 5] 숫자 읽기의 헛경고 줄이기
    assert keys("문항당 300~500자. 512자 (518), 1,000자를 넘지 않게") == []        # 글자 수 범위
    assert keys("정확히 600자라 여유가 없고 Q3은 596자입니다") == []
    assert keys("2번 문항과 1번 첫 문단, 1·2번은 짧게") == []                 # 문항 번호
    assert keys("3번 만에 붙었다") == [(("3",), "번")]                             # 횟수는 읽는다
    assert keys("10번 넘게 고쳤다") == [(("10",), "번")]
    assert keys("12. 문항\n**13.** 문항\n문항 14. 답") == []                       # 줄 첫머리의 문항 번호
    assert keys("2025 프로젝트, 가나 해커톤 2026, XYZ 2026, Expo 2026, iPhone 15") == []    # 연도와 이름 속 숫자
    assert keys("03.14 회의, 04.02·05.20 확인, 6/15 제출") == []                 # 연도 없는 날짜
    assert keys("비율 12.45") == [(("12.45",), None)]                            # 날짜가 될 수 없는 소수는 읽는다
    assert keys("p. 12 참고, pp. 3-5, (12쪽), 12쪽 참고\n- 14 -\n3 / 12\n03") == []   # 쪽 번호
    assert keys("보고서 20쪽을 썼다") == [(("20",), "쪽")]                          # 분량은 읽는다
    assert keys("12,345달러") == [(("12345",), "달러")]                           # 화폐
    assert keys("300만 달러, $1,200, 100불") == [(("3000000",), "달러"), (("1200",), "달러"), (("100",), "달러")]
    assert keys("3만 원과 1억 5천만 원, 2억원") == [(("30000",), "원"), (("150000000",), "원"), (("200000000",), "원")]
    assert keys("업계 1위, 2등") == [(("1",), "위"), (("2",), "등")]

    # 장부 비교: 같은 값 다른 표기는 같은 숫자
    assert number_known((("4000",), "명"), led.keys)
    assert number_known((("420",), "개"), led.keys)
    assert not number_known((("420",), "명"), led.keys)
    assert not number_known((("8",), "분"), led.keys)     # 범위 한쪽만 쓰면 다른 숫자

    text = ("팀에서 혼자 구현했고\n상품 438개를 봤으며\n"
            "검토가 25분에서 0분이 되었다.\n오류는 12.4%였고 사용자 4,000명이 썼다.\n"
            "준비에 9시간 안팎이 걸렸고 비용은 7만 원이었다.\n")
    got = kinds(text)
    assert ("avoid", "혼자 구현") in got, got
    assert ("avoid", "438개") in got, got
    assert ("avoid", "25분에서 0분") in got, got
    assert ("number", "7만 원") in got, got
    assert not any(raw.startswith("12.4") or raw.startswith("4,000") for _, raw in got), got
    assert not any(raw.startswith("9시간") for _, raw in got), got   # say 「9시간 안팎」 안에 있으니 금지 표현 아님
    assert not any(k == "number" and raw in ("438개", "25분", "0분") for k, raw in got), got
    assert ("avoid", "9시간") in kinds("9시간 걸렸다")
    # 숫자 경계: 1,438개 안의 438개는 금지 표현이 아니다
    assert not any(k == "avoid" for k, _ in kinds("1,438개"))

    # [고침 6] 띄어쓰기는 어느 쪽으로 달라도 같은 말
    assert kinds("혼자구현") == [("avoid", "혼자구현")]
    led6 = Ledger({"claims": [{"id": "c-nap", "about": "휴식", "say": "3시간안팎", "basis": "추정", "avoid": ["3시간"]}],
                   "phrases": [{"avoid": ["단독개발"], "say": "맡은 부분을 개발", "why": "팀 작업"}]})
    assert kinds("단독 개발했다", led6) == [("avoid", "단독 개발")]
    assert kinds("휴식은 3시간 안팎이었다", led6) == []                 # say도 띄어쓰기와 상관없이 덮는다
    assert kinds("휴식은 3시간이었다", led6) == [("avoid", "3시간")]

    # [고침 5] 값과 단위가 같아도 맥락이 다르면 경고, 단위가 다르면 장부에 없는 숫자
    assert kinds("교재 비용은 3만 원이었다.") == []
    assert kinds("택시비로 3만 원을 냈다.") == [("context", "3만 원")]
    assert kinds("숫자: 3만 원 [c-money]") == []                      # 장부 id를 옆에 적으면 맥락이 맞다
    assert kinds("행사에 3만 명이 왔다.") == [("number", "3만 명")]

    # [고침 1, 3, 7] with, scope, status, 순위
    claims2 = {
        "claims": claims["claims"] + [
            {"id": "c-fix-time", "about": "한 사람이 보고서 한 장을 만드는 시간", "say": "20분에서 약 5분",
             "basis": "추정", "source": "", "avoid": [], "with": ["한 사람 기준"]},
            {"id": "c-plan", "about": "기획 회의 시간", "say": "회의 9시간", "basis": "측정", "source": "회의록", "avoid": []},
            {"id": "c-shops", "about": "실적을 모은 지점 수", "say": "지점 6곳", "basis": "측정", "source": "양식",
             "avoid": ["10곳 이상"], "scope": ["exp-a"]},
            {"id": "c-guests", "about": "행사 참석자 수", "say": "참석자 약 50명", "basis": "추정", "source": "",
             "avoid": [], "status": "확인 필요"},
            {"id": "c-prize", "about": "교내 대회 순위", "say": "교내 경진대회 2위", "basis": "측정", "source": "상장",
             "avoid": []},
        ],
        "phrases": claims["phrases"] + [
            {"avoid": ["전시를 기획"], "say": "전시 홍보를 맡았다", "why": "기획은 회장단이 했다", "scope": ["exp-b"]}],
    }
    led2 = Ledger(claims2)
    # 1. with: 숫자와 같은 문장에 그 낱말이 없으면 오류(한 문장에 한 번만)
    assert kinds("보고서 한 장을 만드는 시간이 20분에서 약 5분으로 줄었다.", led2) == [("with", "20분")]
    assert kinds("한 사람 기준으로 보고서 한 장을 만드는 시간이 20분에서 약 5분으로 줄었다.", led2) == []
    assert kinds("한사람기준 20분에서 약 5분.", led2) == []
    assert kinds("한 사람 기준으로 쟀다. 보고서는 20분 걸렸다.", led2) == [("with", "20분")]
    # 1. say 「9시간 안팎」과 avoid 「9시간」은 권하는 쓰임이고, 다른 항목의 say 「회의 9시간」은 그 자리를 덮는다
    assert kinds("회의 9시간을 썼다. 준비는 9시간 안팎. 9시간 걸렸다.", led2) == [("avoid", "9시간")]
    # 3. scope: --exp가 없으면 경고, 범위 안이면 오류, 범위 밖이면 보지 않는다
    assert kinds("전시를 기획했다", led2) == [("avoid_scope", "전시를 기획")]
    assert kinds("전시를 기획했다", led2, exp={"exp-b"}) == [("avoid", "전시를 기획")]
    assert kinds("전시를 기획했다", led2, exp={"exp-a"}) == []
    assert kinds("지점 10곳 이상을 맡았다", led2) == [("avoid_scope", "10곳 이상")]
    assert kinds("지점 10곳 이상을 맡았다", led2, exp={"exp-a"}) == [("avoid", "10곳 이상")]
    assert kinds("지점 10곳 이상을 맡았다", led2, exp={"exp-c"}) == [("number", "10곳")]
    assert kinds("지점 6곳의 실적을 모았다", led2) == []
    assert kinds("지점 6곳의 실적을 모았다", led2, exp={"exp-a"}) == []
    assert kinds("지점 6곳의 실적을 모았다", led2, exp={"exp-c"}) == [("context", "6곳")]
    # 7. 확인 필요 항목을 쓰면 경고
    assert kinds("행사 참석자 약 50명이 왔다.", led2) == [("status", "참석자 약 50명")]
    assert kinds("행사에 온 참석자는 약 50명이었다.", led2) == [("status", "50명")]
    assert kinds("행사 참석자 약 50명이 왔다.", led2, report_status=False) == []
    # 5. 순위는 낮은 단계(참고)로 따로 센다. 장부에 맞는 순위는 조용히 넘긴다
    assert kinds("업계 1위 기업입니다.", led2) == [("rank", "1위")]
    assert kinds("업계 2위 기업입니다.", led2) == [("rank", "2위")]
    assert kinds("교내 대회에서 2위를 했다.", led2) == []
    assert kinds("교내 경진대회 2위를 했다.", led2) == []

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
    assert any(ln == 3 and k == "avoid" for ln, k, _ in got), got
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
        json.dump({"cards": [{"say": "상품 420여 개", "avoid_line": "피할 말: 438개"}, {"note": "438개 # claims-lint: skip"},
                             {"say": "438개"}]}, f, ensure_ascii=False, indent=1)
    got = lint_file(p_skip_json, led)
    assert [(g[1], g[5]) for g in got] == [("avoid", "cards[2].say")], got

    # [고침 2] 경로처럼 보이는 값은 공백이 있어도 문장이 아니다
    assert looks_like_path("채용/_공통/증거/혼자 구현 화면.png")
    assert looks_like_path("~/Desktop/새 폴더/a b")
    assert looks_like_path("shots/2024/img_33.png")
    assert not looks_like_path("A/B 테스트를 혼자 구현했다.")
    assert not looks_like_path("혼자 구현했다")

    # 경험 은행 검사
    exp = {"experiences": [
        {"id": "exp-a", "title": "가", "share": "ok", "claims": ["c-goods"], "results": ["420여 개 확인"]},
        {"id": "exp-a", "title": "나", "share": "public", "claims": ["c-none"], "results": ["15곳에 배포"]},
        {"id": "Exp_B", "title": "", "share": "private", "claims": []},
    ]}
    errs, warns, notes = check_bank(exp, claims)
    joined = "\n".join(errs)
    assert "두 번" in joined and "public" in joined and "c-none" in joined and "Exp_B" in joined and "title" in joined, errs
    assert any("15곳" in w for w in warns), warns
    bad_claims = {"claims": [{"id": "c-x", "say": "", "basis": "느낌", "avoid": "x"}, {"id": "c-x", "say": "1", "basis": "측정"}],
                  "phrases": [{"avoid": [], "say": ""}]}
    errs, warns, notes = check_bank({"experiences": []}, bad_claims)
    joined = "\n".join(errs)
    assert "basis" in joined and "say가 비었" in joined and "avoid는 목록" in joined and "두 번" in joined, errs
    assert any("source" in w for w in warns), warns
    errs, warns, notes = check_bank({"experiences": [exp["experiences"][0]]}, claims)
    assert errs == [], errs
    # [고침 1] 자기 say 안의 짧은 avoid는 알리지 않고, 다른 항목의 say 안에 든 avoid만 알린다
    assert not any(w.startswith("c-hours: avoid 「9시간」가 c-hours") for w in warns), warns
    errs, warns, notes = check_bank({"experiences": []}, claims2)
    assert any("c-plan의 say" in w for w in warns) and not any("c-hours의 say" in w for w in warns), warns
    # [고침 7] 확인 필요 항목은 참고로 모아 보여 주고, 다른 값은 오류
    assert any("c-guests" in n and UNCONFIRMED in n for n in notes), notes
    bad_status = {"claims": [dict(claims2["claims"][-2], status="검토 중")], "phrases": []}
    assert any("status" in x for x in check_bank({"experiences": []}, bad_status)[0])
    # [고침 2, 3, 4] 경험 문장도 검사한다. evidence, share_note는 문장이 아니다. scope의 경험 id도 확인한다
    exp_t = {"experiences": [
        {"id": "exp-a", "title": "학과 서비스 혼자 구현", "share": "ok", "claims": ["c-fix-time"],
         "actions": ["전시를 기획했다"], "results": ["보고서 한 장을 만드는 시간이 20분에서 약 5분으로 줄었다"],
         "evidence": ["증거/혼자 구현 화면.png"], "share_note": "회사 이름은 써도 되고 고객사 이름만 가린다. 혼자 구현이라고 쓰지 않는다"},
        {"id": "exp-b", "title": "사진전 홍보", "share": "anonymize", "claims": [], "actions": ["전시를 기획했다"],
         "share_note": 3},
    ]}
    errs, warns, notes = check_bank(exp_t, claims2)
    joined = "\n".join(errs)
    assert "exp-a: title에 금지 표현 「혼자 구현」" in joined, errs
    assert "exp-a: results[0]의 「20분」: 같은 문장에 「한 사람 기준」" in joined, errs
    assert "exp-b: actions[0]에 금지 표현 「전시를 기획」" in joined, errs
    assert "exp-a: actions[0]" not in joined, errs          # exp-b에만 쓰는 규칙
    assert "share_note는 문자열" in joined, errs
    assert "evidence" not in joined and "가린다" not in joined, errs
    errs, _, _ = check_bank({"experiences": [{"id": "exp-a", "title": "가", "share": "ok", "claims": []}]},
                            {"claims": [], "phrases": [{"avoid": ["가"], "say": "나", "scope": ["exp-zz"]}]})
    assert any("exp-zz" in x for x in errs), errs
    p_exp = os.path.join(d, "experiences.json")
    with open(p_exp, "w", encoding="utf-8") as f:
        json.dump(exp_t, f, ensure_ascii=False, indent=1)
    got = lint_file(p_exp, led2)
    assert not any("evidence" in (g[5] or "") or "share_note" in (g[5] or "") for g in got), got
    assert ("avoid", "experiences[0].title") in [(g[1], g[5]) for g in got], got

    # 명령줄: 종료 코드
    p_claims = os.path.join(d, "claims.json")
    with open(p_claims, "w", encoding="utf-8") as f:
        json.dump(claims, f, ensure_ascii=False)
    p_claims2 = os.path.join(d, "claims2.json")
    with open(p_claims2, "w", encoding="utf-8") as f:
        json.dump(claims2, f, ensure_ascii=False)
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

    # [고침 3] --claims 여러 개: 뒤 파일이 같은 id를 바꾼다. --exp로 범위 규칙을 가린다
    p_co = os.path.join(d, "claims_co.json")
    with open(p_co, "w", encoding="utf-8") as f:
        json.dump({"claims": [{"id": "c-goods", "about": "확인하는 상품 수", "say": "430여 개", "basis": "측정",
                               "source": "운영 화면", "avoid": ["420여 개"]}]}, f, ensure_ascii=False)
    merged, merr = merge_claims([(p_claims, claims), (p_co, json.load(open(p_co, encoding="utf-8")))])
    assert merr == [] and [c["say"] for c in merged["claims"] if c["id"] == "c-goods"] == ["430여 개"], merged
    p_430 = os.path.join(d, "goods430.txt")
    with open(p_430, "w", encoding="utf-8") as f:
        f.write("상품 430여 개를 매일 확인합니다.\n")
    p_exhibit = os.path.join(d, "exhibit.txt")
    with open(p_exhibit, "w", encoding="utf-8") as f:
        f.write("동아리 전시를 기획했습니다.\n")
    p_rank = os.path.join(d, "rank.txt")
    with open(p_rank, "w", encoding="utf-8") as f:
        f.write("업계 1위 기업에서 일하고 싶습니다.\n")
    with contextlib.redirect_stdout(io.StringIO()):
        assert main([p_430, "--claims", p_claims, "--claims", p_co, "--strict"]) == 0
        assert main([p_clean, "--claims", p_claims, "--claims", p_co]) == 1      # 420여 개가 이제 금지 표현
        assert main([p_430, "--claims", p_claims, "--strict"]) == 1               # 앞 장부만으로는 장부에 없는 숫자
        assert main([p_exhibit, "--claims", p_claims2]) == 0                      # 범위 규칙은 경고
        assert main([p_exhibit, "--claims", p_claims2, "--strict"]) == 1
        assert main([p_exhibit, "--claims", p_claims2, "--exp", "exp-b"]) == 1
        assert main([p_exhibit, "--claims", p_claims2, "--exp", "exp-a,exp-c", "--strict"]) == 0
        assert main([p_rank, "--claims", p_claims2, "--strict"]) == 0             # 순위는 참고라 실패로 세지 않는다

    # [가릴 말] mask: --bank의 경험이 적은 가릴 말을 찾는다. --exp가 있으면 그 경험의 것만, 없으면 모두
    assert mask_re("GNA").search("GNA는") and not mask_re("GNA").search("GNAX") and mask_re("주간보고 봇").search("주간보고봇")
    assert mask_re("   ") is None
    bank = {"experiences": [
        {"id": "exp-a", "title": "가", "share": "anonymize", "where": "다라소프트 영업지원팀 인턴",
         "share_note": "회사 이름은 써도 된다", "mask": ["사아은행", "GNA"], "public_where": ""},
        {"id": "exp-b", "title": "나", "share": "ok", "mask": ["카타물산"]},
        {"id": "exp-c", "title": "다", "share": "anonymize"}]}
    assert [t for _, t, _ in bank_masks(bank)] == ["사아은행", "GNA", "카타물산"]
    assert [t for _, t, _ in bank_masks(bank, {"exp-b"})] == ["카타물산"] and bank_masks(bank, {"exp-c"}) == []
    p_bank = os.path.join(d, "bank.json")
    with open(p_bank, "w", encoding="utf-8") as f:
        json.dump(bank, f, ensure_ascii=False)
    p_masked = os.path.join(d, "masked.md")
    with open(p_masked, "w", encoding="utf-8") as f:
        f.write("# 1번 문항\n\n다라소프트에서 사아 은행 보고서를 맡았습니다.\n카타물산 견적도 봤습니다. GNAX는 상관없습니다.\n")
    got = lint_file(p_masked, Ledger(claims), None, bank_masks(bank))
    assert [(g[0], g[1], g[2], g[3], g[4]) for g in got if g[1] == "mask"] == [
        (3, "mask", "사아 은행", "사아은행", "exp-a"), (4, "mask", "카타물산", "카타물산", "exp-b")], got
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert main([p_masked, "--claims", p_claims2]) == 0                            # --bank가 없으면 예전과 같다
        assert main([p_masked, "--claims", p_claims2, "--bank", p_bank]) == 1          # --exp 없음: 모든 경험의 mask
        assert main([p_masked, "--claims", p_claims2, "--bank", p_bank, "--exp", "exp-c"]) == 0
        assert main([p_masked, "--claims", p_claims2, "--bank", p_bank, "--exp", "exp-a"]) == 1
        assert main([p_masked, "--claims", p_claims2, "--bank", p_bank, "--exp", "exp-z", "--strict"]) == 1   # 없는 id는 경고
    assert "[가릴 말] 「사아 은행」: 경험 exp-a의 mask" in out.getvalue() and "exp-z" in out.getvalue()
    # JSON 문서의 mask 값(경험 사본 속 목록)은 문장으로 보지 않는다
    p_copy = os.path.join(d, "resume_copy.json")
    with open(p_copy, "w", encoding="utf-8") as f:
        json.dump({"experiences": [{"id": "exp-a", "title": "집계 시트", "mask": ["사아은행"]}]}, f, ensure_ascii=False)
    assert not [g for g in lint_file(p_copy, Ledger(claims), None, bank_masks(bank)) if g[1] == "mask"]
    # --check-bank는 mask와 public_where 형식을 본다
    bad_bank = {"experiences": [
        {"id": "exp-a", "title": "가", "share": "ok", "claims": [], "mask": "사아은행"},
        {"id": "exp-b", "title": "나", "share": "ok", "claims": [], "public_where": 3},
        {"id": "exp-c", "title": "다", "share": "ok", "claims": [], "mask": ["사아은행"], "public_where": "사아은행 협력사 인턴"},
        {"id": "exp-d", "title": "라", "share": "anonymize", "claims": [], "mask": ["카타물산"], "public_where": ""}]}
    errs, _, _ = check_bank(bad_bank, {"claims": [], "phrases": []})
    joined = "\n".join(errs)
    assert "exp-a: mask는 가릴 말 목록" in joined and "exp-b: public_where는 문자열" in joined, errs
    assert "public_where 「사아은행 협력사 인턴」에 mask의 「사아은행」" in joined and "exp-d" not in joined, errs


if __name__ == "__main__":
    sys.exit(main())
