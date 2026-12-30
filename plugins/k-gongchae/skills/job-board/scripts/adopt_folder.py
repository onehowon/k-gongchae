#!/usr/bin/env python3
"""「예전 지원 폴더 들여와 줘」에 쓴다. 이 플러그인을 쓰기 전에 만든 지원 폴더 하나를 공고 폴더로 들여온다.

만드는 곳: <작업 폴더>/<회사>/<순번>_<직무>_<MMDD>/
- 00_공고원문.md  메타를 쓰고, 옛 폴더에 공고 파일이 하나면 그 글을 아래에 붙인다.
- 09_옛자료.md    옛 폴더의 파일 목록. 종류와 처리(복사함, 그대로 둠)를 적는다.
- 종류마다 글 파일이 하나뿐이면 정해진 이름으로 복사한다. 여러 개면 고르지 않고 목록에만 적는다.
    자소서(.md .txt)는 03_자소서.md, 리서치는 01_리서치.md, 지원서 입력값은 02_지원서_입력값.md,
    이력서(.pdf)는 05_이력서.pdf, 포트폴리오(.pdf)는 원래 이름 그대로.
- 옛 폴더는 읽기만 한다. 옮기거나 고치지 않는다. 하위 폴더는 들어가지 않고 목록에 이름만 적는다.
- 종류는 파일 이름으로만 가린다(자소서, 리서치·조사·분석, 공고·JD, 지원서·입력값, 포폴·포트폴리오, 이력서·경력기술서).
  이름으로 알 수 없는 파일은 「기타」로 적고 복사하지 않는다.
- 폴더 이름 규칙과 메타 꼴은 job-scan의 new_posting.py와 같다. MMDD는 마감, 없으면 제출일, 없으면 오늘이다.

만들지 않는 경우(종료 코드 1)
- 같은 회사와 공고 이름의 공고 파일이 작업 폴더에 이미 있다.
- 회사 폴더에 00_공고원문.md가 바로 있다(공고가 하나인 회사).

사용
  python3 -I adopt_folder.py --root 채용 --company 가나전자 --title "상품기획 신입" --from <옛 폴더> \\
      --sent 2026-10-20 --status 끝 --result 탈락 --end-stage 서류 --track 대기업 --kind 정규직 \\
      [--deadline 2026-10-21] [--link https://example.com/jobs/1] [--role 상품기획] [--stages "서류|done, 면접|now"] [--no-copy]
  python3 -I adopt_folder.py --selftest
--from을 주지 않으면 메타만 든 공고 폴더를 만든다(지원 기록만 남기고 싶을 때).
--no-copy는 아무것도 복사하지 않고 목록만 만든다(밖으로 내보내면 안 되는 폴더).
종료 코드: 0 만듦 · 1 만들지 않음 · 2 입력 오류
"""
import argparse
import datetime as dt
import importlib.util
import shutil
import sys
import unicodedata
from pathlib import Path

_NP = Path(__file__).resolve().parents[2] / "job-scan" / "scripts" / "new_posting.py"
_spec = importlib.util.spec_from_file_location("new_posting", _NP)
np_ = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(np_)   # 이름 규칙과 메타 읽기는 new_posting.py 것을 그대로 쓴다

STATES = ("준비", "제출", "진행", "끝")
RESULTS = ("최종 합격", "합격", "탈락", "포기·불참", "포기", "불참", "미통보")
TEXT_EXT = (".md", ".txt")
INDEX = "09_옛자료.md"
# (종류, 이름에 든 말, 복사할 확장자, 복사할 이름. None이면 원래 이름). 위에서부터 먼저 맞는 종류로 본다.
KINDS = (
    ("자소서", ("자소서", "자기소개"), TEXT_EXT, "03_자소서.md"),
    ("리서치", ("리서치", "조사", "분석", "research"), TEXT_EXT, "01_리서치.md"),
    ("공고", ("공고", "jd", "모집요강"), TEXT_EXT, None),
    ("입력값", ("입력값", "지원서", "복붙"), TEXT_EXT, "02_지원서_입력값.md"),
    ("포트폴리오", ("포폴", "포트폴리오", "portfolio"), (".pdf",), None),
    ("이력서", ("이력서", "경력기술서", "resume"), (".pdf",), "05_이력서.pdf"),
)


def nfc(s):
    return unicodedata.normalize("NFC", s)


def kind_of(name):
    low = nfc(name).lower()
    for kind, words, _, _ in KINDS:
        if any(w in low for w in words):
            return kind
    return "기타"


def scan(old):
    """옛 폴더 바로 아래를 읽어 (파일 목록, 폴더 이름 목록)을 돌려준다. 숨김 파일과 백업은 뺀다."""
    files, dirs = [], []
    for p in sorted(old.iterdir(), key=lambda p: nfc(p.name)):
        name = nfc(p.name)
        if name.startswith(".") or ".bak" in name.lower():
            continue
        (dirs if p.is_dir() else files).append(p)
    return files, dirs


def plan(files):
    """파일마다 (경로, 종류, 복사할 이름 또는 None, 처리 글). 종류마다 복사할 수 있는 파일이 하나일 때만 복사한다."""
    by_kind = {}
    for p in files:
        by_kind.setdefault(kind_of(p.name), []).append(p)
    rows = []
    for p in files:
        kind = kind_of(p.name)
        rule = next((k for k in KINDS if k[0] == kind), None)
        if not rule:
            rows.append((p, kind, None, "그대로 둠"))
            continue
        ok = [q for q in by_kind[kind] if q.suffix.lower() in rule[2]]
        if p not in ok:
            rows.append((p, kind, None, "그대로 둠"))
        elif len(ok) > 1:
            rows.append((p, kind, None, f"그대로 둠({kind} 파일이 {len(ok)}개라 고르지 않음)"))
        elif kind == "공고":
            rows.append((p, kind, np_.POSTING_FILES[0], f"글을 {np_.POSTING_FILES[0]}에 붙임"))
        else:
            dest = rule[3] or nfc(p.name)
            rows.append((p, kind, dest, f"복사함: {dest}"))
    return rows


def adopt(root, company, title, old=None, deadline=None, sent=None, status="끝", result=None, end_stage=None,
          stages=None, track="", kind="", link=None, role=None, copy=True, today=None):
    """공고 폴더를 만들고 (만든 폴더, 알릴 말 목록)을 돌려준다."""
    root = Path(root)
    today = today or dt.date.today()
    if not root.is_dir():
        raise ValueError(f"작업 폴더가 없습니다: {root}")
    if not title.strip():
        raise ValueError("공고 이름이 비었습니다")
    if status not in STATES:
        raise ValueError(f"상태는 {', '.join(STATES)} 가운데 하나입니다: 「{status}」")
    if result and result not in RESULTS:
        raise ValueError(f"결과는 {', '.join(RESULTS)} 가운데 하나입니다: 「{result}」")
    if status == "끝" and not result:
        raise ValueError("상태가 끝이면 --result가 있어야 합니다")
    link = (link or "").strip()
    if link and not np_.URL_RE.fullmatch(link):
        raise ValueError(f"링크가 http로 시작하는 주소가 아닙니다: 「{link}」")
    due, due_date = np_.parse_deadline(deadline) if deadline else ("", None)
    sent_txt, sent_date = np_.parse_deadline(sent) if sent else ("", None)
    if sent and not sent_date:
        raise ValueError(f"제출일은 날짜로 씁니다: 「{sent}」")
    if old is not None:
        old = Path(old)
        if not old.is_dir():
            raise ValueError(f"옛 폴더가 없습니다: {old}")
        if root.resolve() in [old.resolve(), *old.resolve().parents]:
            raise ValueError("옛 폴더가 작업 폴더 안에 있습니다. 이미 들여온 폴더는 다시 들여오지 않습니다")

    co_name = np_.clean_company(company)
    for f in np_.posting_files(root):
        got = np_.read_meta(f.read_text(encoding="utf-8-sig", errors="replace"))
        if nfc(got.get("회사", "")) == nfc(co_name) and nfc(got.get("공고", "")) == nfc(np_.meta_value(title)):
            raise np_.Refused(f"같은 회사와 공고 이름의 공고가 이미 있습니다: {f.parent.relative_to(root).as_posix()}")
    co_dir = root / co_name
    for name in np_.POSTING_FILES:
        if (co_dir / name).is_file():
            raise np_.Refused(f"회사 폴더에 {name}이 바로 있습니다(공고가 하나인 회사). 그 파일을 "
                              f"「1_<직무>_<MMDD>/」 폴더로 옮긴 뒤 다시 돌립니다")

    notes = []
    if role:
        role_name = np_.clean_role(role)
        if not role_name:
            raise ValueError(f"직무로 쓸 글자가 없습니다: 「{role}」")
    else:
        role_name = np_.role_from_title(title, co_name)
    seq = 1
    if co_dir.is_dir():
        nums = [int(n) for n in (p.name.split("_", 1)[0] for p in co_dir.iterdir() if p.is_dir()) if n.isdigit()]
        seq = max(nums, default=0) + 1
    d = due_date or sent_date or today
    post_dir = co_dir / f"{seq}_{role_name}_{d.month:02d}{d.day:02d}"

    files, dirs = scan(old) if old is not None else ([], [])
    rows = plan(files)
    if not copy:
        rows = [(p, k, None, "그대로 둠(복사하지 않기로 함)") for p, k, _, _ in rows]
    body = "(공고 원문 없음. 예전 지원 기록에서 들여왔다.)\n"
    for p, k, dest, _ in rows:
        if k == "공고" and dest:
            body = p.read_text(encoding="utf-8-sig", errors="replace").lstrip("﻿")
            if np_.read_meta(body):
                notes.append(f"{nfc(p.name)}에 이미 메타가 있어 원문으로 붙이지 않았습니다. 직접 확인합니다")
                body = "(공고 원문 없음. 예전 지원 기록에서 들여왔다.)\n"

    meta = [("회사", co_name), ("공고", title)] + ([("링크", link)] if link else []) + \
        ([("마감", due)] if due else []) + [("트랙", track), ("고용형태", kind), ("상태", status)] + \
        ([("준비", "시작 전")] if status == "준비" else []) + \
        ([("제출일", sent_txt)] if sent_txt else []) + ([("단계", stages)] if stages else []) + \
        ([("결과", result)] if result else []) + ([("끝난 단계", end_stage)] if end_stage else [])
    head = "---\n" + "".join(f"{k}: {np_.meta_value(v)}\n" for k, v in meta) + "---\n"

    co_dir.mkdir(parents=False, exist_ok=True)
    try:
        post_dir.mkdir(exist_ok=False)
    except FileExistsError:
        raise np_.Refused(f"폴더가 이미 있어 덮어쓰지 않았습니다: {post_dir.relative_to(root).as_posix()}") from None
    with open(post_dir / np_.POSTING_FILES[0], "x", encoding="utf-8") as f:
        f.write(head + "\n" + body + ("" if body.endswith("\n") else "\n"))
    for p, k, dest, _ in rows:
        if dest and k != "공고":
            shutil.copy2(p, post_dir / dest)
    if old is not None:
        lines = [f"# 옛 자료 (들여온 날 {today.isoformat()})", "", f"원래 폴더: `{nfc(str(old.resolve()))}`", "",
                 "원래 폴더는 그대로 있다. 아래에서 「그대로 둠」인 파일은 원래 폴더에서 읽는다.", "",
                 "| 종류 | 파일 | 처리 |", "|---|---|---|"]
        lines += [f"| {k} | {nfc(p.name)} | {how} |" for p, k, _, how in rows]
        lines += [f"| 폴더 | {nfc(p.name)}/ | 그대로 둠(들어가 보지 않음) |" for p in dirs]
        (post_dir / INDEX).write_text("\n".join(lines) + "\n", encoding="utf-8")
        many = sorted({k for _, k, _, how in rows if "고르지 않음" in how})
        if many:
            notes.append(f"{', '.join(many)} 파일이 여러 개라 복사하지 않았습니다. {INDEX}를 보고 낸 판을 골라 옮깁니다")
    if not due:
        notes.append("마감을 주지 않아 메타에 마감이 없습니다")
    if not link:
        notes.append("링크를 주지 않아 메타에 링크가 없습니다")
    return post_dir, notes


def selftest():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        root, old = tmp / "채용", tmp / "옛" / "가나전자"
        root.mkdir()
        old.mkdir(parents=True)
        (old / "07_자소서.md").write_text("# 자소서\n본문\n", encoding="utf-8")
        (old / "08_회사리서치.md").write_text("리서치\n", encoding="utf-8")
        (old / "공고분석.md").write_text("분석\n", encoding="utf-8")
        (old / "채용공고.txt").write_text("상품기획 신입을 뽑습니다\n", encoding="utf-8")
        (old / "홍길동_이력서.pdf").write_bytes(b"%PDF-1.4")
        (old / "포폴_소스.html").write_text("<html>", encoding="utf-8")
        (old / "자소서.md.bak3").write_text("x", encoding="utf-8")
        (old / "assets").mkdir()
        day = dt.date(2026, 12, 30)
        d, notes = adopt(root, "(주)가나전자", "상품기획 신입", old, sent="2026-10-20", result="탈락", end_stage="서류",
                         track="대기업", kind="정규직", today=day)
        assert d.name == "1_상품기획_1020", d.name
        got = sorted(p.name for p in d.iterdir())
        assert got == ["00_공고원문.md", "03_자소서.md", "05_이력서.pdf", INDEX], got   # 리서치는 두 개라 고르지 않는다
        text = (d / "00_공고원문.md").read_text(encoding="utf-8")
        meta = np_.read_meta(text)
        assert meta["결과"] == "탈락" and meta["제출일"] == "2026-10-20" and "마감" not in meta, meta
        assert "상품기획 신입을 뽑습니다" in text
        idx = (d / INDEX).read_text(encoding="utf-8")
        assert "리서치 파일이 2개라 고르지 않음" in idx and "| 폴더 | assets/ |" in idx and ".bak3" not in idx, idx
        assert "| 포트폴리오 | 포폴_소스.html | 그대로 둠 |" in idx, idx
        assert any("리서치" in n for n in notes), notes
        assert sorted(p.name for p in old.iterdir()) == sorted(
            ["07_자소서.md", "08_회사리서치.md", "공고분석.md", "채용공고.txt", "홍길동_이력서.pdf", "포폴_소스.html",
             "자소서.md.bak3", "assets"]), "옛 폴더가 바뀌었다"
        try:
            adopt(root, "가나전자", "상품기획 신입", old, sent="2026-10-20", result="탈락", today=day)
            raise AssertionError("같은 공고를 두 번 들여왔다")
        except np_.Refused:
            pass
        d2, _ = adopt(root, "가나전자", "디지털기획 인턴", old, deadline="2026-11-28 17:00", status="진행",
                      stages="서류|done, 면접|now", copy=False, today=day)
        assert d2.name == "2_디지털기획_1128", d2.name
        assert sorted(p.name for p in d2.iterdir()) == ["00_공고원문.md", INDEX]
        d3, _ = adopt(root, "다라소프트", "영업지원", None, sent="2026-09-01", result="미통보", today=day)
        assert sorted(p.name for p in d3.iterdir()) == ["00_공고원문.md"]
        for bad in (dict(status="끝"), dict(result="떨어짐"), dict(status="대기", result="탈락"), dict(link="example.com", result="탈락")):
            try:
                adopt(root, "마바테크", "IT기획", None, today=day, **bad)
                raise AssertionError(f"틀린 값을 받았다: {bad}")
            except ValueError:
                pass
        try:
            adopt(root, "가나전자", "또", d, result="탈락", today=day)
            raise AssertionError("작업 폴더 안의 폴더를 들여왔다")
        except ValueError:
            pass
    print("selftest 통과")


def main(argv=None):
    ap = argparse.ArgumentParser(description="예전 지원 폴더 하나를 공고 폴더로 들여온다.")
    ap.add_argument("--root", help="작업 폴더(예: 채용)")
    ap.add_argument("--company")
    ap.add_argument("--title")
    ap.add_argument("--from", dest="old", help="옛 폴더. 주지 않으면 메타만 든 공고 폴더를 만든다")
    ap.add_argument("--deadline", help="2026-12-20 17:00 | 2026-12-20 | 상시")
    ap.add_argument("--sent", help="제출일 2026-12-18")
    ap.add_argument("--status", default="끝", help="준비 | 제출 | 진행 | 끝 (기본 끝)")
    ap.add_argument("--result", help="최종 합격 | 탈락 | 포기·불참 | 미통보")
    ap.add_argument("--end-stage", help="끝난 단계(서류, 인적성, 1차 면접, 제출 전)")
    ap.add_argument("--stages", help="단계 메타 한 줄. 「서류|done, 면접|now」")
    ap.add_argument("--track", default="")
    ap.add_argument("--kind", default="")
    ap.add_argument("--link")
    ap.add_argument("--role", help="폴더 이름에 쓸 직무. 주지 않으면 공고 이름에서 줄인다")
    ap.add_argument("--no-copy", action="store_true", help="복사하지 않고 목록만 만든다")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        return 0
    if not (a.root and a.company and a.title):
        ap.error("--root, --company, --title이 있어야 합니다")
    try:
        d, notes = adopt(a.root, a.company, a.title, a.old, a.deadline, a.sent, a.status, a.result, a.end_stage,
                         a.stages, a.track, a.kind, a.link, a.role, not a.no_copy)
    except np_.Refused as e:
        print(f"만들지 않음: {e}")
        return 1
    except ValueError as e:
        print(f"입력 오류: {e}", file=sys.stderr)
        return 2
    print(f"ok {d}")
    for n in notes:
        print(f"- {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
