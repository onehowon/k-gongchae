#!/usr/bin/env python3
"""자기소개서 글자 수 세기. 채용 사이트마다 세는 법이 달라서 여러 셈법을 한 번에 보여 준다.

셈법
  incl   공백 포함, 줄바꿈 1자 (기본)
  incl2  공백 포함, 줄바꿈 2자 (줄바꿈을 CR LF 두 글자로 세는 사이트)
  incl0  공백 포함, 줄바꿈 0자 (줄바꿈은 세지 않는 사이트)
  excl   공백 제외 (띄어쓰기, 탭, 줄바꿈을 모두 빼고 셈)
  utf8   UTF-8 바이트 (한글 3바이트, 줄바꿈 1바이트)
  cp949  한글 2바이트 (영문, 숫자, 기호 1바이트, 그 밖의 글자 2바이트, 줄바꿈 1바이트)
바이트 셈에서 줄바꿈을 2바이트로 세는 사이트라면 출력의 「줄바꿈 N개」만큼 더한다.

글 앞뒤의 빈칸과 빈 줄은 세지 않는다. 붙여 넣을 때 보통 빠지기 때문이다.

--by-heading: 마크다운 제목(#)마다 따로 센다. 제목 줄과 「>」로 시작하는 메모 줄은 세지 않는다.
  메모 줄에 「제한 700자」가 있으면 그 문항의 제한으로 쓰고,
  「공백 제외」, 「줄바꿈 2자」, 「줄바꿈 0자」, 「UTF-8」, 「바이트」가 있으면 그 셈법으로 판정한다.
  명령줄의 --limit, --method가 메모 줄보다 앞선다.

사용
  python3 -I charcount.py <파일 또는 -> [--limit N] [--method incl|incl2|incl0|excl|utf8|cp949]
  python3 -I charcount.py 채용/가나전자/3_상품기획_1220/03_자소서.md --by-heading
  python3 -I charcount.py --selftest

종료 코드: 0 제한 안(또는 제한 없음), 1 판정 셈법으로 제한을 넘음, 2 입력 오류.
"""
import argparse
import re
import sys
import unicodedata

METHODS = ["incl", "incl2", "incl0", "excl", "utf8", "cp949"]
LABELS = {
    "incl": "공백 포함 (줄바꿈 1자)",
    "incl2": "공백 포함 (줄바꿈 2자)",
    "incl0": "공백 포함 (줄바꿈 0자)",
    "excl": "공백 제외",
    "utf8": "UTF-8 바이트",
    "cp949": "한글 2바이트",
}
WS = re.compile(r"[\s 　​]")


def counts(text):
    """셈법별 숫자와 줄바꿈 수."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    nl = text.count("\n")
    base = len(text)
    return {
        "incl": base,
        "incl2": base + nl,
        "incl0": base - nl,
        "excl": len(WS.sub("", text)),
        "utf8": len(text.encode("utf-8")),
        "cp949": sum(1 if ord(c) < 128 else 2 for c in text),
    }, nl


def method_from_meta(meta):
    if "공백 제외" in meta or "공백제외" in meta:
        return "excl"
    if "줄바꿈 2자" in meta:
        return "incl2"
    if "줄바꿈 0자" in meta or "줄바꿈 제외" in meta:
        return "incl0"
    if "UTF-8" in meta.upper():
        return "utf8"
    if "바이트" in meta:
        return "cp949"
    return None


def split_sections(raw):
    """[(제목, 본문, 메모 줄들)]. 제목이 없는 앞부분도 본문이 있으면 넣는다."""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    sections, title, body, meta = [], "(제목 없음)", [], []
    fence = False
    for line in raw.split("\n"):
        if re.match(r"\s*(```|~~~)", line):
            fence = not fence
        if not fence and re.match(r"#{1,6}\s", line):
            sections.append((title, "\n".join(body), " ".join(meta)))
            title, body, meta = line.lstrip("#").strip(), [], []
        elif not fence and line.lstrip().startswith(">"):
            meta.append(line.lstrip()[1:].strip())
        else:
            body.append(line)
    sections.append((title, "\n".join(body), " ".join(meta)))
    return [s for s in sections if s[1].strip()]


def pad(s, width):
    """터미널에서 한글이 두 칸을 차지하는 것을 셈해 오른쪽을 채운다."""
    w = sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)
    return s + " " * max(0, width - w)


def report(title, text, limit, method):
    """출력 줄 목록과 넘었는지를 돌려준다."""
    c, nl = counts(text)
    head = title
    if limit:
        unit = "바이트" if method in ("utf8", "cp949") else "자"
        head += "  [제한 %s%s, 판정: %s]" % (format(limit, ","), unit, LABELS[method])
    lines = [head]
    for m in METHODS:
        mark = "▶" if (limit and m == method) else " "
        unit = "바이트" if m in ("utf8", "cp949") else "자"
        row = "%s %s %7s%s" % (mark, pad(LABELS[m], 24), format(c[m], ","), pad(unit, 6))
        if limit:
            diff = limit - c[m]
            row += "   %s %s" % ("남음" if diff >= 0 else "넘음", format(abs(diff), ","))
        lines.append(row)
    lines.append("  줄바꿈 %d개" % nl)
    over = bool(limit) and c[method] > limit
    if limit:
        ratio = c[method] * 100 // limit
        note = "제한의 %d%%" % ratio
        if over:
            note += ". 제한을 넘었습니다. 글자를 줄이기보다 내용을 하나 덜어 냅니다"
        lines.append("  " + note)
    return lines, over


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="자기소개서 글자 수를 사이트별 셈법으로 센다.")
    ap.add_argument("file", nargs="?", help="글 파일. - 이면 표준 입력")
    ap.add_argument("--limit", type=int, help="글자 수 제한")
    ap.add_argument("--method", choices=METHODS, help="제한 판정에 쓸 셈법(기본 incl, 공백 포함)")
    ap.add_argument("--by-heading", action="store_true", help="마크다운 제목마다 따로 센다")
    ap.add_argument("--selftest", action="store_true", help="내장 시험을 돌린다")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest 통과")
        return 0
    if not a.file:
        ap.error("파일을 주세요")
    try:
        if a.file == "-":
            raw = sys.stdin.read()
        else:
            with open(a.file, "rb") as f:
                data = f.read()
            try:
                raw = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                raw = data.decode("cp949")
    except (OSError, UnicodeDecodeError) as e:
        print("파일을 읽지 못했습니다: %s" % e, file=sys.stderr)
        return 2

    any_over = False
    if a.by_heading:
        secs = split_sections(raw)
        if not secs:
            print("셀 글이 없습니다")
            return 0
        for i, (title, body, meta) in enumerate(secs):
            m = re.search(r"제한\s*([\d,]+)\s*(?:자|바이트)", meta)
            limit = a.limit or (int(m.group(1).replace(",", "")) if m else None)
            method = a.method or method_from_meta(meta) or "incl"
            lines, over = report(title, body, limit, method)
            any_over = any_over or over
            if i:
                print()
            print("\n".join(lines))
    else:
        lines, any_over = report(a.file if a.file != "-" else "(표준 입력)", raw, a.limit, a.method or "incl")
        print("\n".join(lines))
    return 1 if any_over else 0


def selftest():
    c, nl = counts("가나 다\n라")
    assert nl == 1
    assert c == {"incl": 6, "incl2": 7, "incl0": 5, "excl": 4, "utf8": 14, "cp949": 10}, c
    c, nl = counts("\n\n  AB 12.\r\n\r\n가 \n")
    assert nl == 2 and c["incl"] == 9 and c["excl"] == 6 and c["cp949"] == 10 and c["utf8"] == 11, c
    c, _ = counts("가　나 다")
    assert c["excl"] == 3 and c["incl"] == 5, c
    assert method_from_meta("제한 1,000자 · 공백 제외") == "excl"
    assert method_from_meta("제한 1500바이트") == "cp949"
    assert method_from_meta("제한 700자") is None
    md = ("# 가나전자 상품기획\n\n## 1. 지원 동기\n> 제한 10자\n\n가나다라마 바사\n\n"
          "## 2. 협업\n> 제한 1,000자 · 공백 제외\n\n```\n# 코드 안 제목은 제목이 아니다\n```\n본문\n")
    secs = split_sections(md)
    assert [s[0] for s in secs] == ["1. 지원 동기", "2. 협업"], secs
    assert counts(secs[0][1])[0]["incl"] == 8
    assert "제한 1,000자" in secs[1][2] and "코드 안 제목" in secs[1][1]
    lines, over = report("t", "가" * 11, 10, "incl")
    assert over and any("넘음 1" in l for l in lines), lines
    lines, over = report("t", "가 나", 3, "excl")
    assert not over and any("▶ 공백 제외" in l for l in lines), lines
    lines, over = report("t", "가나", None, "incl")
    assert not over and not any("남음" in l for l in lines)
    import contextlib
    import io
    import os
    import tempfile
    d = tempfile.mkdtemp(prefix="charcount_")
    p = os.path.join(d, "a.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write(md)
    with contextlib.redirect_stdout(io.StringIO()):
        assert main([p, "--by-heading"]) == 0     # 「가나다라마 바사」 8자 < 10자
        assert main([p, "--by-heading", "--limit", "5"]) == 1
        assert main([p, "--limit", "10000"]) == 0
    with contextlib.redirect_stderr(io.StringIO()):
        assert main([os.path.join(d, "없는파일.md")]) == 2


if __name__ == "__main__":
    sys.exit(main())
