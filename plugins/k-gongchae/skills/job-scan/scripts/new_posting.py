#!/usr/bin/env python3
"""「보드에 넣어 줘」에 쓴다. 공고 폴더 하나를 만들고 00_공고원문.md에 메타와 원문을 쓴다.

만드는 곳: <작업 폴더>/<회사>/<순번>_<직무>_<MMDD>/00_공고원문.md
- 회사: 「(주)」, 「㈜」, 「주식회사」를 뺀 이름. 파일 이름에 못 쓰는 글자는 지우고, _나 .으로 시작하지 않게 한다.
- 순번: 회사 폴더에서 「숫자_」로 시작하는 폴더 번호 가운데 가장 큰 수에 1을 더한다. 처음이면 1이다.
- 직무: --role로 준다. 주지 않으면 공고 이름에서 괄호 속 글, 연도, 「신입사원」, 「채용」 같은 말을 빼서 만든다.
  공백, 괄호, / \\ : * ? " < > |를 지우고, 마침표로 시작하지 않게 하고, 20자를 넘기지 않는다.
- MMDD: 마감 월일. 상시 공고는 오늘 월일.
- 메타: 회사, 공고, 링크, 마감, 트랙, 고용형태, 상태 「준비」, 준비 「시작 전」. job-board의 board_sync.py가
  읽는 꼴 그대로 쓴다. 값 속의 줄바꿈은 공백으로 바꾸고, 주석으로 읽힐 「 #」는 「 ＃」로 바꾼다.
- --apply-link: 지원하는 곳의 주소가 원문을 받은 곳(--link)과 다르면 준다. 메타에 「지원:」 줄로 들어간다.
- --qual: 지원 자격이 profile.json과 어긋나거나 알 수 없을 때 짧은 이유를 준다. 메타에
  「자격: 확인 필요 (<이유>)」로 들어간다. 지원할 수 있는지는 사용자가 정한다.
- --qual-quote: 자격 근거가 된 원문 문구. 여러 번 줄 수 있다. --text 원문에 글자 그대로 있어야 하고
  (띄어쓰기와 줄바꿈 차이는 같은 것으로 본다), 없으면 만들지 않는다. 원문 위 「자격 대조」 칸에 옮긴다.
- 메타 아래에는 --text 파일의 원문을 그대로 붙인다.

만들지 않는 경우(종료 코드 1)
- 같은 링크의 공고 파일이 작업 폴더에 이미 있다.
- 회사 폴더에 00_공고원문.md(또는 00_공고.md)가 바로 있다(공고가 하나인 회사). 사용자에게 묻고, 그 파일을
  「1_<직무>_<MMDD>/」 폴더로 옮긴 뒤 다시 돌린다.
- 만들려는 폴더나 파일이 이미 있다. 이미 있는 폴더는 덮어쓰지 않는다.

사용
  python3 -I new_posting.py --root 채용 --company 가나전자 --title "2026 하반기 신입사원 상품기획 (정규직)" \\
      --deadline "2026-12-20 17:00" --link https://example.com/jobs/1 --track 대기업 --kind 정규직 \\
      --text <원문 파일> [--role 상품기획] [--apply-link https://example.com/apply/1] \\
      [--qual "본문은 신입 가능, 메타는 경력만" --qual-quote "신입/경력(1년 이상)" --qual-quote "경력 구분: 경력"]
  python3 -I new_posting.py --selftest
--deadline: 「2026-12-20 17:00」, 「2026-12-20」, 「상시」. 「24:00」도 그대로 받는다.
종료 코드: 0 만듦 · 1 만들지 않음 · 2 입력 오류
"""
import argparse
import datetime as dt
import re
import sys
from pathlib import Path

POSTING_FILES = ("00_공고원문.md", "00_공고.md")
COMMENT_RE = re.compile(r"(?:^|\s)#.*$")             # board_sync.py와 같은 주석 규칙
DUE_RE = re.compile(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})\.?(?:\s+(\d{1,2}):(\d{2}))?")
BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
CORP = re.compile(r"\(주\)|㈜|\(株\)|주식회사")
ROLE_DROP = re.compile(
    r"\d{2,4}\s*년도?|\d{4}|상반기|하반기|동계|하계|상시|수시|정기|공개|신입\s*사원|신입|경력\s*사원|경력|사원|"
    r"채용연계형|체험형|채용|모집|공채|정규직|계약직|인턴십|인턴|담당자|구성원|직원|공고|분야|부문|및|각|"
    r"No\.\s*\d+")
ROLE_MAX = 20
QUAL_MAX = 60
URL_RE = re.compile(r"https?://\S+")


class Refused(Exception):
    """만들지 않고 멈춘다(종료 코드 1)."""


# ---------- 이름 ----------

def clean_company(name):
    s = CORP.sub(" ", name)
    s = BAD_CHARS.sub("", s)
    s = re.sub(r"\s+", " ", s).strip().lstrip("._ ").strip()
    if not s:
        raise ValueError(f"회사 이름으로 쓸 글자가 없습니다: 「{name}」")
    return s


def clean_role(text):
    s = re.sub(r"[\s()\[\]{}<>【】「」『』〈〉《》]+", "", text)
    s = BAD_CHARS.sub("", s).lstrip(".")
    return s[:ROLE_MAX]


def role_from_title(title, company=""):
    """공고 이름에서 직무만 남긴다. 「[가나전자] 2026 하반기 신입사원 상품기획 (정규직)」이면 「상품기획」."""
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)|【[^】]*】|<[^>]*>|「[^」]*」", " ", title)
    if company:
        s = s.replace(company, " ")
    s = ROLE_DROP.sub(" ", s)
    s = re.sub(r"[·,/&+\-_~:|]+", " ", s)
    role = clean_role(s)
    return role or clean_role(title) or "공고"


# ---------- 값 ----------

def parse_deadline(s):
    """(메타에 쓸 마감, 날짜 또는 None). 읽지 못하면 ValueError."""
    s = s.strip()
    if s == "상시":
        return "상시", None
    m = DUE_RE.fullmatch(s)
    if not m:
        raise ValueError(f"마감을 읽지 못했습니다: 「{s}」. 「2026-12-20 17:00」, 「2026-12-20」, 「상시」 가운데 하나로 씁니다")
    d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if not m.group(4):
        return d.isoformat(), d
    h, mi = int(m.group(4)), int(m.group(5))
    if not ((h < 24 and mi < 60) or (h, mi) == (24, 0)):
        raise ValueError(f"마감 시각을 읽지 못했습니다: 「{s}」")
    return f"{d.isoformat()} {h:02d}:{mi:02d}", d


def meta_value(v):
    v = re.sub(r"\s+", " ", str(v)).strip()
    return re.sub(r"(^|(?<=\s))#", "＃", v)


def read_meta(text):
    """board_sync.py와 같은 방식으로 첫머리 메타를 읽는다. 메타가 없으면 빈 사전."""
    lines = text.lstrip("﻿").splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or lines[i].strip() != "---":
        return {}
    meta = {}
    for raw in lines[i + 1:]:
        if raw.strip() == "---":
            return meta
        line = COMMENT_RE.sub("", raw.strip()).strip()
        key, sep, val = line.partition(":")
        if sep and key.strip():
            meta[key.strip()] = val.strip()
    return {}


def posting_files(root):
    """작업 폴더의 공고 파일. 회사 폴더 바로 아래와 그 아래 폴더 한 층만 본다."""
    for co in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
        for name in POSTING_FILES:
            if (co / name).is_file():
                yield co / name
        for sub in sorted(p for p in co.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
            for name in POSTING_FILES:
                if (sub / name).is_file():
                    yield sub / name


def same_link(a, b):
    return a.strip().rstrip("/") == b.strip().rstrip("/")


def squash(s):
    return re.sub(r"\s+", " ", s).strip()


def qual_block(qual, quotes, text):
    """원문 위에 붙일 「자격 대조」 칸. 원문에 없는 문구가 있으면 ValueError."""
    if not qual and not quotes:
        return ""
    flat = squash(text)
    lines = ["## 자격 대조 (보드에 넣을 때 적음)", ""]
    if qual:
        lines.append(f"- 확인 필요: {qual}. 지원할 수 있는지는 사용자가 정한다.")
    for q in quotes:
        q = squash(q)
        if not q or q not in flat:
            raise ValueError(f"원문에 없는 문구입니다: 「{q}」. --text 원문에서 글자 그대로 옮깁니다")
        lines.append(f"- 원문: 「{q}」")
    return "\n".join(lines) + "\n\n"


# ---------- 만들기 ----------

def make_posting(root, company, title, deadline, link, track, kind, text, role=None, today=None,
                 apply_link=None, qual=None, quotes=()):
    """공고 폴더를 만들고 (만든 파일 경로, 알릴 말 목록)을 돌려준다."""
    root = Path(root)
    today = today or dt.date.today()
    if not root.is_dir():
        raise ValueError(f"작업 폴더가 없습니다: {root}")
    if not URL_RE.fullmatch(link.strip()):
        raise ValueError(f"링크가 http로 시작하는 주소가 아닙니다: 「{link}」")
    apply_link = (apply_link or "").strip()
    if apply_link and not URL_RE.fullmatch(apply_link):
        raise ValueError(f"지원 주소가 http로 시작하는 주소가 아닙니다: 「{apply_link}」")
    if not title.strip():
        raise ValueError("공고 이름이 비었습니다")
    qual = squash(qual or "")
    if len(qual) > QUAL_MAX:
        raise ValueError(f"자격 이유는 {QUAL_MAX}자 안으로 짧게 씁니다. 근거 문구는 --qual-quote로 줍니다")
    due, due_date = parse_deadline(deadline)
    head_block = qual_block(qual, quotes, text)
    notes = []
    if due_date and due_date < today:
        notes.append(f"마감({due})이 이미 지났습니다. 그래도 만들었습니다")
    if qual and not quotes:
        notes.append("자격 근거 문구가 없습니다. --qual-quote로 원문 문구를 남기면 사용자가 바로 대조할 수 있습니다")

    for f in posting_files(root):
        got = read_meta(f.read_text(encoding="utf-8-sig", errors="replace"))
        if got.get("링크") and same_link(got["링크"], link):
            raise Refused(f"같은 링크의 공고가 이미 있습니다: {f.parent.relative_to(root).as_posix()}")
        if apply_link and got.get("지원") and same_link(got["지원"], apply_link):
            notes.append(f"같은 지원 주소를 쓰는 공고가 있습니다: {f.parent.relative_to(root).as_posix()}. 같은 공고인지 봅니다")

    co_name = clean_company(company)
    co_dir = root / co_name
    for name in POSTING_FILES:
        if (co_dir / name).is_file():
            raise Refused(f"회사 폴더에 {name}이 바로 있습니다(공고가 하나인 회사). 사용자에게 묻고, 그 파일을 "
                          f"「1_<직무>_<MMDD>/」 폴더로 옮긴 뒤 다시 돌립니다")

    if role:
        role_name = clean_role(role)
        if not role_name:
            raise ValueError(f"직무로 쓸 글자가 없습니다: 「{role}」")
    else:
        role_name = role_from_title(title, co_name)
        notes.append(f"직무를 공고 이름에서 「{role_name}」으로 줄였습니다. 다르면 --role로 다시 줍니다")
    seq = 1
    if co_dir.is_dir():
        nums = [int(m.group(1)) for p in co_dir.iterdir() if p.is_dir() for m in [re.match(r"(\d+)_", p.name)] if m]
        seq = max(nums, default=0) + 1
    d = due_date or today
    post_dir = co_dir / f"{seq}_{role_name}_{d.month:02d}{d.day:02d}"

    meta = [("회사", co_name), ("공고", title), ("링크", link)] + ([("지원", apply_link)] if apply_link else []) + \
        [("마감", due), ("트랙", track), ("고용형태", kind), ("상태", "준비"), ("준비", "시작 전")] + \
        ([("자격", f"확인 필요 ({qual})")] if qual else [])
    head = "---\n" + "".join(f"{k}: {meta_value(v)}\n" for k, v in meta) + "---\n"
    body = head_block + text.lstrip("﻿")
    co_dir.mkdir(parents=False, exist_ok=True)
    try:
        post_dir.mkdir(exist_ok=False)
    except FileExistsError:
        raise Refused(f"폴더가 이미 있어 덮어쓰지 않았습니다: {post_dir.relative_to(root).as_posix()}") from None
    out = post_dir / POSTING_FILES[0]
    with open(out, "x", encoding="utf-8") as f:
        f.write(head + "\n" + body + ("" if body.endswith("\n") else "\n"))
    return out, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description="공고 폴더를 만들고 00_공고원문.md를 쓴다")
    ap.add_argument("--root", help="작업 폴더(예: 채용)")
    ap.add_argument("--company")
    ap.add_argument("--title")
    ap.add_argument("--deadline", help="2026-12-20 17:00 | 2026-12-20 | 상시")
    ap.add_argument("--link")
    ap.add_argument("--track", default="")
    ap.add_argument("--kind", default="")
    ap.add_argument("--text", help="공고 원문 파일(UTF-8)")
    ap.add_argument("--role", help="폴더 이름에 쓸 직무. 주지 않으면 공고 이름에서 줄인다")
    ap.add_argument("--apply-link", help="지원하는 곳의 주소(원문을 받은 --link와 다를 때)")
    ap.add_argument("--qual", help="지원 자격이 profile과 어긋나거나 알 수 없을 때 짧은 이유(메타 「자격: 확인 필요 (이유)」)")
    ap.add_argument("--qual-quote", action="append", default=[], help="자격 근거가 된 원문 문구. 원문에 글자 그대로 있어야 한다")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest ok")
        return 0
    need = [k for k in ("root", "company", "title", "deadline", "link", "text") if not getattr(a, k)]
    if need:
        ap.error("빠진 인자: " + ", ".join("--" + k for k in need))
    try:
        text = Path(a.text).read_text(encoding="utf-8-sig")
        out, notes = make_posting(a.root, a.company, a.title, a.deadline, a.link, a.track, a.kind, text, a.role,
                                  apply_link=a.apply_link, qual=a.qual, quotes=a.qual_quote)
    except Refused as err:
        print("만들지 않음:", err)
        return 1
    except (OSError, ValueError, UnicodeDecodeError) as err:
        print("입력 오류:", err, file=sys.stderr)
        return 2
    print("ok", out)
    for n in notes:
        print("참고", n)
    return 0


# ---------- 시험 ----------

def selftest():
    import contextlib
    import io
    import subprocess
    import tempfile

    assert role_from_title("[가나전자] 2026 하반기 신입사원 상품기획 (정규직)", "가나전자") == "상품기획"
    assert role_from_title("2027년 상반기 신입 채용 - 서비스기획 / 데이터 분석") == "서비스기획데이터분석"
    assert role_from_title("(채용연계형 인턴) 모집") == "채용연계형인턴모집"     # 남는 말이 없으면 공고 이름을 줄여 쓴다
    assert clean_role('AI/ML: "기획" <신입>?') == "AIML기획신입" and clean_role(".hidden") == "hidden"
    assert len(clean_role("가" * 30)) == ROLE_MAX
    assert clean_company("(주)가나전자") == "가나전자" and clean_company("다라소프트 주식회사") == "다라소프트"
    assert clean_company("._마바/테크") == "마바테크"
    assert parse_deadline("2026.12.5 9:00") == ("2026-12-05 09:00", dt.date(2026, 12, 5))
    assert parse_deadline("2026-12-20 24:00")[0] == "2026-12-20 24:00" and parse_deadline("상시") == ("상시", None)
    for bad in ("12월 말", "2026-02-30", "2026-12-20 24:30"):
        try:
            parse_deadline(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    assert meta_value("C# 개발 #3\n둘째 줄") == "C# 개발 ＃3 둘째 줄" and meta_value("#1") == "＃1"

    today = dt.date(2026, 12, 5)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "채용"
        for rel, text in {
            "_공통/sources.json": "{}",
            "가나전자/1_마케팅_1031/00_공고원문.md": "---\n회사: 가나전자\n링크: https://example.com/jobs/1  # 메모\n---\n",
            "가나전자/3_영업관리_1101(탈락)/00_공고.md": "메타 없는 옛 공고\n",
            "가나전자/면접준비/메모.md": "x",
            "다라소프트/00_공고원문.md": "---\n회사: 다라소프트\n링크: https://example.com/jobs/2\n---\n",
        }.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        raw = "상품기획 신입사원을 모집합니다.\n#해시로 시작하는 줄도 그대로 둔다\n"

        out, notes = make_posting(root, "(주)가나전자", "[가나전자] 2026 하반기 신입사원 상품기획 (정규직)",
                                  "2026-12-20 17:00", "https://example.com/jobs/3", "대기업", "정규직", raw, today=today)
        assert out == root / "가나전자" / "4_상품기획_1220" / "00_공고원문.md", out
        text = out.read_text(encoding="utf-8")
        meta = read_meta(text)
        assert meta == {"회사": "가나전자", "공고": "[가나전자] 2026 하반기 신입사원 상품기획 (정규직)",
                        "링크": "https://example.com/jobs/3", "마감": "2026-12-20 17:00", "트랙": "대기업",
                        "고용형태": "정규직", "상태": "준비", "준비": "시작 전"}, meta
        assert text.endswith(raw) and any("상품기획" in n for n in notes)

        # 같은 링크(끝의 / 차이 포함)는 만들지 않는다
        for link in ("https://example.com/jobs/1/", "https://example.com/jobs/3"):
            try:
                make_posting(root, "가나전자", "다른 공고", "상시", link, "", "", "x", "기획", today=today)
            except Refused as err:
                assert "같은 링크" in str(err)
            else:
                raise AssertionError(link)
        # 공고가 하나인 회사 폴더
        try:
            make_posting(root, "다라소프트", "서비스기획", "2026-12-10", "https://example.com/jobs/9", "", "", "x", today=today)
        except Refused as err:
            assert "바로 있습니다" in str(err)
        else:
            raise AssertionError("direct")
        # 상시 공고는 오늘 월일, 새 회사는 1번, 「 #」은 메타에서 바꾼다
        out, _ = make_posting(root, "마바테크", "운영 기획 #2", "상시", "https://example.com/jobs/10#apply", "중견",
                              "체험형·계약직", raw, role="운영/기획", today=today)
        assert out.parent.name == "1_운영기획_1205"
        m = read_meta(out.read_text(encoding="utf-8"))
        assert m["공고"] == "운영 기획 ＃2" and m["링크"] == "https://example.com/jobs/10#apply" and m["마감"] == "상시"
        # 이미 있는 폴더는 덮어쓰지 않는다
        (root / "카타물산" / "1_기획_1220").mkdir(parents=True)
        (root / "카타물산" / "1_기획_1220" / "keep.txt").write_text("keep", encoding="utf-8")
        out, _ = make_posting(root, "카타물산", "기획", "2026-12-20", "https://example.com/jobs/11", "", "", raw,
                              role="기획", today=today)
        assert out.parent.name == "2_기획_1220" and (root / "카타물산" / "1_기획_1220" / "keep.txt").exists()
        (root / "카타물산" / "3_기획_1220").write_text("같은 이름의 파일", encoding="utf-8")   # 순번 셈에서 빠지는 파일
        try:
            make_posting(root, "카타물산", "기획", "2026-12-20", "https://example.com/jobs/12", "", "", raw,
                         role="기획", today=today)
        except Refused as err:
            assert "덮어쓰지 않았습니다" in str(err)
        else:
            raise AssertionError("덮어쓰기")
        assert (root / "카타물산" / "3_기획_1220").read_text(encoding="utf-8") == "같은 이름의 파일"

        # 지원 주소와 자격 대조: 메타에 「지원」, 「자격」 줄, 원문 위에 원문 문구 그대로
        src_text = ("모으기 사이트 표시: 채용 구분 경력 · 졸업예정자 지원 불가\n\n# 사업기획 담당자\n"
                    "채용형태\n- 신입/경력(1년 이상\n  ~ 5년 이내)\n학력\n대학졸업(4년) 이상\n")
        out, notes = make_posting(root, "파하모빌리티", "사업기획 담당자 채용", "2026-12-27 23:59",
                                  "https://example.com/board/77", "대기업", "정규직", src_text, role="사업기획",
                                  today=today, apply_link="https://example.com/careers/apply/77",
                                  qual="본문은 신입 가능, 사이트 표시는 경력만",
                                  quotes=["신입/경력(1년 이상 ~ 5년 이내)", "채용 구분 경력"])
        text = out.read_text(encoding="utf-8")
        m = read_meta(text)
        assert m["지원"] == "https://example.com/careers/apply/77" and m["링크"] == "https://example.com/board/77"
        assert m["자격"] == "확인 필요 (본문은 신입 가능, 사이트 표시는 경력만)", m
        assert list(m)[:4] == ["회사", "공고", "링크", "지원"] and list(m)[-1] == "자격"
        body = text.split("---\n", 2)[2]
        assert body.lstrip().startswith("## 자격 대조") and body.endswith(src_text), body
        assert "- 원문: 「신입/경력(1년 이상 ~ 5년 이내)」" in body and "- 원문: 「채용 구분 경력」" in body
        assert not any("자격 근거" in n for n in notes), notes
        _, notes = make_posting(root, "파하모빌리티", "데이터 기획", "2026-12-27", "https://example.com/board/78", "", "",
                                src_text, role="데이터", today=today, qual="경력 조건 미확인",
                                apply_link="https://example.com/careers/apply/77/")
        assert any("자격 근거 문구가 없습니다" in n for n in notes) and any("같은 지원 주소" in n for n in notes), notes
        for kw, piece in (({"quotes": ["신입 우대"]}, "원문에 없는 문구"), ({"apply_link": "careers/apply"}, "지원 주소가"),
                          ({"qual": "가" * 61}, "짧게")):
            try:
                make_posting(root, "파하모빌리티", "운영", "2026-12-27", "https://example.com/board/79", "", "",
                             src_text, role="운영", today=today, **kw)
            except ValueError as err:
                assert piece in str(err), (piece, err)
            else:
                raise AssertionError(kw)
        assert not list((root / "파하모빌리티").glob("*_운영_*"))    # 오류면 폴더를 만들지 않는다

        # 명령줄과 종료 코드
        src = Path(tmp) / "원문.txt"
        src.write_text(raw, encoding="utf-8")
        args = ["--root", str(root), "--company", "사아은행", "--title", "디지털 기획", "--deadline", "2026-12-28",
                "--link", "https://example.com/jobs/20", "--track", "대기업", "--kind", "정규직", "--text", str(src)]
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            assert main(args) == 0
            assert main(args) == 1
        assert "사아은행/1_디지털기획_1228" in buf.getvalue().replace("\\", "/")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert main(args[:7] + ["12월 말"] + args[8:]) == 2
            assert main(args[:9] + ["example.com/x"] + args[10:]) == 2
            assert main(args[:9] + ["https://example.com/jobs/21"] + args[10:] +
                        ["--qual-quote", "원문에 없는 말"]) == 2
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(args[:9] + ["https://example.com/jobs/21"] + args[10:] +
                        ["--apply-link", "https://example.com/apply/21", "--qual", "졸업예정자 지원 조건 미확인",
                         "--qual-quote", "상품기획 신입사원을"]) == 0
        made = read_meta((root / "사아은행" / "2_디지털기획_1228" / "00_공고원문.md").read_text(encoding="utf-8"))
        assert made["지원"] == "https://example.com/apply/21" and made["자격"].startswith("확인 필요 (")

        # job-board의 board_sync.py가 있으면, 만든 공고를 경고 없이 읽는지 본다(가져오지 않고 따로 돌린다)
        sync = Path(__file__).resolve().parents[2] / "job-board" / "scripts" / "board_sync.py"
        if sync.is_file():
            clean = Path(tmp) / "clean"
            clean.mkdir()
            make_posting(clean, "가나전자", "상품기획 #1", "2099-12-20 24:00", "https://example.com/jobs/1#a",
                         "대기업", "정규직", raw, today=today)
            make_posting(clean, "마바테크", "사업기획", "2099-12-27", "https://example.com/jobs/2", "중견", "정규직",
                         src_text, today=today, apply_link="https://example.com/apply/2", qual="경력 조건 확인 필요",
                         quotes=["대학졸업(4년) 이상"])
            r = subprocess.run([sys.executable, "-I", str(sync), str(clean), "--check"], capture_output=True, text=True)
            assert r.returncode == 0 and "공고 2건 · 오류 0 · 경고 0" in r.stdout, r.stdout + r.stderr


if __name__ == "__main__":
    sys.exit(main())
