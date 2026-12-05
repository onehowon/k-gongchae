#!/usr/bin/env python3
"""다른 회사 이름 찾기. 지난 지원서를 고쳐 쓸 때 다른 회사 이름이 남았는지 본다.

찾을 이름
- --root <작업 폴더>: 회사 폴더 이름. _나 .으로 시작하는 폴더(_공통, _보드 등)는 뺀다.
- --board <board_data.json>: 지원 보드의 todo, pending, failed에 있는 회사(co).
- --names: 쉼표로 준 이름.
빼는 이름
- --company로 준 이름(지원하는 회사와 그 별칭). 지원 회사 이름 안에 든 다른 이름
  (예: 「가나전자」 안의 「가나」)은 세지 않는다.
- --root를 주면 검사할 파일이 들어 있는 회사 폴더 이름도 지원 회사로 본다.
- --root를 주면 <작업 폴더>/_공통/profile.json의 career[].org(전에 다닌 회사)를 뺀다. 경험을 쓰면
  전에 다닌 회사 이름은 자연히 나오기 때문이다. 다만 그 회사에 지원한 글을 고쳐 쓸 때는 이 이름을 잡지 못한다.
  --names로 직접 준 이름은 전에 다닌 회사여도 찾는다.

본문뿐 아니라 HTML의 <title>, 속성, 주석과 파일 이름도 본다. .docx .pptx .xlsx .hwpx는 압축을 풀어
문서 속성(제목, 작성자)까지 본다. PDF는 읽지 못하니 만든 원본을 검사한다.

사용
  python3 -I mixcheck.py <파일> --company "가나전자,GANA" --root 채용 [--names 다라소프트,마바테크]
  python3 -I mixcheck.py <파일> --company "가나전자,GANA" --board 채용/_보드/board_data.json
  python3 -I mixcheck.py --selftest

종료 코드: 0 없음, 1 발견, 2 입력 오류.
  --root나 --board를 줬는데 지원 회사 말고 찾을 이름이 없으면(첫 지원) 안내만 하고 0으로 끝난다.
  셋 다 주지 않으면 2다.
"""
import argparse
import html
import json
import os
import re
import sys
import zipfile

ZIP_EXT = (".docx", ".pptx", ".xlsx", ".hwpx", ".odt")
LEGAL = re.compile(r"\(주\)|㈜|\(유\)|주식회사|유한회사")


def clean_name(name):
    """「(주)가나전자」, 「가나전자 (DX부문)」 같은 표기를 다듬어 후보 이름 목록으로 만든다."""
    n = LEGAL.sub("", str(name or "")).strip()
    out = [n] if n else []
    if "(" in n:
        head = n.split("(", 1)[0].strip()
        if head:
            out.append(head)
    return [x for x in out if len(x) >= 2]


def board_names(path):
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    out = []
    for key in ("todo", "pending", "failed"):
        for row in data.get(key, []) or []:
            for n in clean_name(row.get("co")):
                out.append((n, "보드 " + key))
    return out


def root_names(root):
    """작업 폴더의 회사 폴더 이름. _나 .으로 시작하는 폴더는 회사가 아니다."""
    out = []
    for name in sorted(os.listdir(root)):
        if name.startswith(("_", ".")) or not os.path.isdir(os.path.join(root, name)):
            continue
        for n in clean_name(name):
            out.append((n, "회사 폴더"))
    return out


def career_orgs(root):
    """<작업 폴더>/_공통/profile.json의 career[].org. 파일이 없으면 빈 목록."""
    path = os.path.join(root, "_공통", "profile.json")
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    rows = data.get("career") if isinstance(data, dict) else None
    return [n for c in rows or [] if isinstance(c, dict) for n in clean_name(c.get("org"))]


def company_of(path, root):
    """파일이 <작업 폴더>/<회사>/ 아래에 있으면 그 회사 폴더 이름."""
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(root))
    parts = rel.split(os.sep)
    if len(parts) < 2 or parts[0] == ".." or parts[0].startswith(("_", ".")):
        return None
    return parts[0]


def name_re(name):
    chars = [c for c in name if not c.isspace()]
    if len(chars) >= 3:
        # 「가나 전자」처럼 띄어 쓴 경우도 찾는다. 두 글자 이름은 「결과가 나왔다」 같은 오탐이 많아 그대로 찾는다.
        body = r"\s?".join(re.escape(c) for c in chars)
    else:
        body = r"\s*".join(re.escape(p) for p in name.split())
    pre = r"(?<![A-Za-z])" if re.match(r"[A-Za-z]", name) else ""
    post = r"(?![A-Za-z])" if re.search(r"[A-Za-z]$", name) else ""
    return re.compile(pre + body + post, re.I)


def read_parts(path):
    """[(위치 이름, 글)]. 일반 파일은 위치 이름이 빈 문자열이다."""
    low = path.lower()
    if low.endswith(".pdf"):
        raise ValueError("PDF는 읽지 못합니다. PDF를 만든 원본(html, docx, md)을 검사하고, PDF 속성의 제목은 따로 확인하세요")
    if low.endswith(ZIP_EXT):
        parts = []
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if not info.filename.endswith(".xml"):
                    continue
                xml = z.read(info).decode("utf-8", "replace")
                xml = re.sub(r"</(?:w:p|a:p|hp:p|text:p)>", "\n", xml)
                text = html.unescape(re.sub(r"<[^>]+>", "", xml))
                if text.strip():
                    parts.append((info.filename, text))
        return parts
    with open(path, "rb") as f:
        data = f.read()
    try:
        raw = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raw = data.decode("cp949")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    if low.endswith((".html", ".htm")):
        raw = html.unescape(raw)
    return [("", raw)]


def find_mixes(text, candidates, company):
    """[(시작, 끝, 찾은 이름, 출처)]"""
    own = [m.span() for c in company for m in name_re(c).finditer(text)]
    hits = []
    for name, src in candidates:
        for m in name_re(name).finditer(text):
            s, e = m.span()
            if any(a <= s and e <= b for a, b in own):
                continue
            hits.append((s, e, m.group(0), src))
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    out, last_end = [], -1
    for h in hits:
        if h[0] < last_end:
            continue
        out.append(h)
        last_end = h[1]
    return out


def build_candidates(board, names, company, root=None, allow=()):
    """찾을 이름 [(이름, 출처)]. allow(전에 다닌 회사)는 회사 폴더와 보드에서 온 이름에서만 뺀다."""
    found = (root_names(root) if root else []) + (board_names(board) if board else [])
    keep = {a.lower() for a in allow}
    cands = [(n, src) for n, src in found if n.lower() not in keep]
    for n in names:
        for c in clean_name(n):
            cands.append((c, "--names"))
    own = {c.lower() for c in company}
    seen, out = set(), []
    for n, src in cands:
        if n.lower() in own or n.lower() in seen:
            continue
        seen.add(n.lower())
        out.append((n, src))
    return out


def check_file(path, candidates, company):
    """[(위치, 찾은 이름, 출처, 발췌)]"""
    out = []
    base = os.path.basename(path)
    for s, e, found, src in find_mixes(base, candidates, company):
        out.append(("%s:파일 이름" % path, found, src, base))
    for part, text in read_parts(path):
        for s, e, found, src in find_mixes(text, candidates, company):
            line = text.count("\n", 0, s) + 1
            ls = text.rfind("\n", 0, s) + 1
            le = text.find("\n", e)
            le = len(text) if le < 0 else le
            a, b = max(ls, s - 20), min(le, e + 20)
            ex = ("…" if a > ls else "") + text[a:b].strip() + ("…" if b < le else "")
            loc = "%s:%s:%d" % (path, part, line) if part else "%s:%d" % (path, line)
            out.append((loc, found, src, ex))
    return out


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="지원서에 다른 회사 이름이 남았는지 찾는다.")
    ap.add_argument("file", nargs="?", help="검사할 파일")
    ap.add_argument("--company", help="지원하는 회사 이름과 별칭, 쉼표로 구분")
    ap.add_argument("--root", help="작업 폴더(예: 채용). 회사 폴더 이름을 찾을 이름으로 쓴다")
    ap.add_argument("--board", help="지원 보드 파일(예: 채용/_보드/board_data.json)")
    ap.add_argument("--names", default="", help="더 찾을 회사 이름, 쉼표로 구분")
    ap.add_argument("--selftest", action="store_true", help="내장 시험을 돌린다")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest 통과")
        return 0
    if not a.file or not a.company:
        ap.error("파일과 --company 가 필요합니다")
    company = [c.strip() for c in a.company.split(",") if c.strip()]
    allow = []
    if a.root:
        if not os.path.isdir(a.root):
            print("작업 폴더가 없습니다: %s" % a.root, file=sys.stderr)
            return 2
        home = company_of(a.file, a.root)
        if home:
            company.append(home)
        try:
            allow = career_orgs(a.root)
        except (OSError, ValueError) as e:
            print("_공통/profile.json을 읽지 못해 전에 다닌 회사를 빼지 못했습니다: %s" % e, file=sys.stderr)
    company = sorted({x for c in company for x in clean_name(c) + [c]}, key=len, reverse=True)
    names = [n.strip() for n in a.names.split(",") if n.strip()]
    try:
        candidates = build_candidates(a.board, names, company, a.root, allow)
    except (OSError, ValueError) as e:
        print("보드 파일을 읽지 못했습니다: %s" % e, file=sys.stderr)
        return 2
    skipped = [n for n, _ in (root_names(a.root) if a.root else []) if n.lower() in {x.lower() for x in allow}]
    if skipped:
        print("전에 다닌 회사라 찾지 않은 이름: %s" % ", ".join(skipped))
    if not candidates:
        if not (a.root or a.board):
            print("찾을 이름이 없습니다. --root, --board, --names 가운데 하나를 주세요", file=sys.stderr)
            return 2
        # 첫 지원이면 작업 폴더에 지원 회사 폴더뿐이다. 입력 오류가 아니다
        print("찾을 다른 회사 이름이 없어 건너뜁니다. 작업 폴더와 보드에 지원 회사 말고 다른 회사가 없습니다. "
              "지난 지원서를 고쳐 썼다면 그 회사 이름을 --names로 줍니다")
        return 0
    try:
        asked = {n.lower() for n in names}
        found = check_file(a.file, candidates, company + [x for x in allow if x.lower() not in asked])
    except (OSError, ValueError, zipfile.BadZipFile, UnicodeDecodeError) as e:
        print("%s: %s" % (a.file, e), file=sys.stderr)
        return 2
    for loc, name, src, ex in found:
        print("%s: 「%s」 (%s) %s" % (loc, name, src, ex))
    if found:
        print("다른 회사 이름 %d건. 지원 회사(%s)에 맞게 고치거나, 일부러 쓴 곳인지 확인합니다" % (len(found), ", ".join(company)))
        return 1
    print("다른 회사 이름이 없습니다(후보 %d개 확인)" % len(candidates))
    return 0


def selftest():
    assert clean_name("(주)가나전자") == ["가나전자"]
    assert clean_name("다라소프트 (클라우드)") == ["다라소프트 (클라우드)", "다라소프트"]
    assert clean_name("가") == []
    company = ["가나전자", "GANA"]
    cands = build_candidates(None, ["다라소프트", "가나", "가나전자", "MABA", "마바테크"], company)
    assert [c for c, _ in cands] == ["다라소프트", "가나", "MABA", "마바테크"], cands
    text = ("가나전자에 지원합니다.\n다라소프트에서 배운 점을\n마바 테크와 비교하면\n"
            "GANA와 MABA, mabaX, maba.\n가나 브랜드\n")
    got = [(t, text.count("\n", 0, s) + 1) for s, e, t, _ in find_mixes(text, cands, company)]
    assert got == [("다라소프트", 2), ("마바 테크", 3), ("MABA", 4), ("maba", 4), ("가나", 5)], got
    assert find_mixes("마바테크", [("마바 테크", "x")], []) != []
    assert find_mixes("결과가 나왔다", [("가나", "x")], []) == []
    # 파일: 이름, HTML 제목, docx 속성
    import contextlib
    import io
    import tempfile
    d = tempfile.mkdtemp(prefix="mixcheck_")
    board = os.path.join(d, "board_data.json")
    with open(board, "w", encoding="utf-8") as f:
        json.dump({"todo": [{"co": "가나전자"}, {"co": "(주)사아은행"}],
                   "pending": [{"co": "자차플랫폼"}], "failed": [{"co": "카타물산"}]}, f, ensure_ascii=False)
    p = os.path.join(d, "자차플랫폼_자소서.html")
    with open(p, "w", encoding="utf-8") as f:
        f.write("<html><head><title>카타물산 포트폴리오</title></head>\n<body>가나전자 상품기획\n"
                "<img alt=\"사아은행 로고\"></body></html>\n")
    got = check_file(p, build_candidates(board, [], ["가나전자"]), ["가나전자"])
    assert [(loc.split(":", 1)[1], n) for loc, n, _, _ in got] == \
        [("파일 이름", "자차플랫폼"), ("1", "카타물산"), ("3", "사아은행")], got
    dx = os.path.join(d, "a.docx")
    with zipfile.ZipFile(dx, "w") as z:
        z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>가나</w:t></w:r>"
                                        "<w:r><w:t>전자 지원</w:t></w:r></w:p><w:p><w:t>카타</w:t><w:t>물산</w:t></w:p>"
                                        "</w:body></w:document>")
        z.writestr("docProps/core.xml", "<cp:coreProperties><dc:title>사아은행 자기소개서</dc:title></cp:coreProperties>")
    got = check_file(dx, build_candidates(board, [], ["가나전자"]), ["가나전자"])
    assert sorted(n for _, n, _, _ in got) == ["사아은행", "카타물산"], got
    assert any("docProps/core.xml" in loc for loc, *_ in got)
    with contextlib.redirect_stdout(io.StringIO()):
        assert main([p, "--company", "가나전자", "--board", board]) == 1
        clean = os.path.join(d, "clean.md")
        with open(clean, "w", encoding="utf-8") as f:
            f.write("가나전자 상품기획에 지원합니다.\n")
        assert main([clean, "--company", "가나전자,GANA", "--board", board, "--names", "마바테크"]) == 0
    with contextlib.redirect_stderr(io.StringIO()):
        assert main([os.path.join(d, "x.pdf"), "--company", "가나전자", "--board", board]) == 2
        assert main([clean, "--company", "가나전자"]) == 2
        assert main([clean, "--company", "가나전자", "--root", os.path.join(d, "없음")]) == 2

    # --root: 회사 폴더 이름을 찾고, 지원 회사 폴더와 전에 다닌 회사는 뺀다
    root = os.path.join(d, "채용")
    for sub in ("_공통", "_보드", ".git", "가나전자/1_상품기획_1220", "다라소프트", "마바테크/1_IT기획_1110", "(주)사아은행"):
        os.makedirs(os.path.join(root, sub))
    with open(os.path.join(root, "_공통", "profile.json"), "w", encoding="utf-8") as f:
        json.dump({"career": [{"org": "다라소프트", "role": "운영 인턴"}, {"org": ""}]}, f, ensure_ascii=False)
    assert [n for n, _ in root_names(root)] == ["사아은행", "가나전자", "다라소프트", "마바테크"]
    assert career_orgs(root) == ["다라소프트"] and career_orgs(d) == []
    assert company_of(os.path.join(root, "가나전자", "1_상품기획_1220", "03_자소서.md"), root) == "가나전자"
    assert company_of(os.path.join(root, "_공통", "x.md"), root) is None and company_of(clean, root) is None
    cands = build_candidates(None, ["다라소프트"], ["가나전자"], root, ["다라소프트"])
    assert cands == [("사아은행", "회사 폴더"), ("마바테크", "회사 폴더"), ("다라소프트", "--names")], cands
    essay = os.path.join(root, "가나전자", "1_상품기획_1220", "03_자소서.md")
    with open(essay, "w", encoding="utf-8") as f:
        f.write("다라소프트 운영 인턴으로 일하며 배운 점을 가나전자 상품기획에 쓰겠습니다.\n")
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert main([essay, "--company", "GANA", "--root", root]) == 0    # 폴더로 지원 회사를 안다
    assert "전에 다닌 회사라 찾지 않은 이름: 다라소프트" in out.getvalue()
    with open(essay, "a", encoding="utf-8") as f:
        f.write("마바테크의 IT 기획 업무와 _보드 화면을 보았습니다.\n")
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert main([essay, "--company", "가나전자", "--root", root]) == 1
    assert out.getvalue().count("(회사 폴더)") == 1 and "「마바테크」" in out.getvalue()
    with contextlib.redirect_stdout(io.StringIO()) as out:    # --names로 직접 준 이름은 전에 다닌 회사여도 찾는다
        assert main([essay, "--company", "가나전자", "--root", root, "--names", "다라소프트"]) == 1
    assert "「다라소프트」 (--names)" in out.getvalue()

    # 첫 지원: 작업 폴더에 지원 회사 폴더(와 전에 다닌 회사 폴더)뿐이면 입력 오류가 아니라 안내하고 0
    first = os.path.join(d, "첫지원")
    for sub in ("_공통", "가나전자/1_상품기획_1220", "다라소프트"):
        os.makedirs(os.path.join(first, sub))
    with open(os.path.join(first, "_공통", "profile.json"), "w", encoding="utf-8") as f:
        json.dump({"career": [{"org": "다라소프트"}]}, f, ensure_ascii=False)
    essay2 = os.path.join(first, "가나전자", "1_상품기획_1220", "03_자소서.md")
    with open(essay2, "w", encoding="utf-8") as f:
        f.write("다라소프트 인턴 경험을 가나전자 상품기획에 쓰겠습니다.\n")
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert main([essay2, "--company", "가나전자", "--root", first]) == 0
    assert "찾을 다른 회사 이름이 없어 건너뜁니다" in out.getvalue() and "찾지 않은 이름: 다라소프트" in out.getvalue()
    empty_board = os.path.join(d, "empty_board.json")
    with open(empty_board, "w", encoding="utf-8") as f:
        json.dump({"todo": [{"co": "가나전자"}]}, f, ensure_ascii=False)
    with contextlib.redirect_stdout(io.StringIO()):
        assert main([essay2, "--company", "가나전자", "--board", empty_board]) == 0
        assert main([essay2, "--company", "가나전자", "--root", first, "--names", "마바테크"]) == 0


if __name__ == "__main__":
    sys.exit(main())
