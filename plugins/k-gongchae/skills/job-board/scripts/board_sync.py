#!/usr/bin/env python3
"""회사별 공고 폴더를 읽어 지원 보드 데이터(board_data.json)와 결과 대시보드 데이터를 만든다.

원본은 공고 폴더마다 있는 00_공고원문.md(또는 00_공고.md) 첫머리의 메타다. 여기서 만드는 JSON은
다시 만들 때마다 덮어쓰는 파일이라 손으로 고치지 않는다.

사용
  python3 -I board_sync.py <작업 폴더> [-o <작업 폴더>/_보드/board_data.json] [--results <results.json>]
                          [--title "2026 하반기 공채"] [--check]
  python3 -I board_sync.py --selftest

폴더 읽는 법
- 작업 폴더 바로 아래 폴더 하나가 회사 하나다. _나 .으로 시작하는 폴더(_공통, _수집, _보드)는 뺀다.
- 회사 폴더에 00_공고원문.md나 00_공고.md가 바로 있으면 공고가 하나인 회사로 본다.
  없으면 그 아래 폴더 가운데 이 파일이 있는 폴더 하나하나가 공고다.
- 메타는 첫 줄 ---과 다음 --- 사이의 「키: 값」 줄이다. 앞에 공백이 있는 # 뒤는 주석이다.
- 메타가 없으면 폴더 이름 끝의 (탈락), (합격), (불참)으로 결과를 짐작하고 경고한다.

메타
  회사 공고 링크 지원 마감 트랙 고용형태 상태 준비 자격 제출일 단계 다음 결과 끝난 단계
  지원  지원하는 곳의 주소. 원문을 받은 곳(링크)과 다를 때만 쓴다(선택)
  자격  「확인 필요 (짧은 이유)」. 지원 자격이 profile과 어긋나거나 알 수 없을 때(선택). 보드의 공고 이름 아래에 보인다
  상태  준비, 제출, 진행, 끝
  준비  시작 전, 초안, 서류 완성 (상태가 준비일 때)
  결과  최종 합격, 탈락, 포기·불참, 미통보 (상태가 끝일 때. 「합격」, 「포기」, 「불참」도 받는다)
  단계  「서류|done, 인적성|now, 1차 면접|todo」. 단계 상태는 done, now, todo, out
  마감  「2026-12-20 17:00」, 「2026-12-20」, 「상시」. 「24:00」은 그대로 둔다(달력 파일은 23:59로 넣는다)

보드에 넣는 곳
- 준비는 todo, 제출과 진행은 pending, 끝은 failed에 넣는다. 최종 합격은 단계를 모두 done으로 바꿔 pending에 둔다.
- 끝난 단계가 「제출 전」인 포기, 또는 제출일과 끝난 단계가 모두 없는 포기는 낸 적 없는 공고로 보고 뺀다.

--check
  파일을 만들지 않고 문제만 알린다. 오류는 값이 틀려 보드에 바르게 들어가지 못한 것, 경고는 짐작이나
  기본값으로 채운 것과 마감이 지난 「준비」 공고, 참고는 공고 파일이 없어 건너뛴 폴더다.

종료 코드: 0 만듦(--check면 오류와 경고 없음) · 1 오류가 있음(--check면 경고도) · 2 입력 오류
"""
import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

POSTING_FILES = ("00_공고원문.md", "00_공고.md")
KEYS = ("회사", "공고", "링크", "지원", "마감", "트랙", "고용형태", "상태", "준비", "자격", "제출일", "단계", "다음", "결과",
        "끝난 단계")
STATES = ("준비", "제출", "진행", "끝")
PREPS = ("시작 전", "초안", "서류 완성")
RESULTS = ("최종 합격", "탈락", "포기·불참", "미통보")
RESULT_ALIAS = {"합격": "최종 합격", "포기": "포기·불참", "불참": "포기·불참", "포기/불참": "포기·불참",
                "포기.불참": "포기·불참", "포기 불참": "포기·불참", "포기,불참": "포기·불참", "불합격": "탈락"}
STEP_STATES = ("done", "now", "todo", "out")
# 메타가 없을 때만 보는 폴더 이름 꼬리. (결과, 끝난 단계)
SUFFIX = {"(탈락)": ("탈락", ""), "(합격)": ("최종 합격", ""), "(불참)": ("포기·불참", "면접")}
NOT_SENT = "제출 전"
COMMENT_RE = re.compile(r"(?:^|\s)#.*$")
DUE_RE = re.compile(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})\.?(?:\s+(\d{1,2}):(\d{2}))?")
DATE_RE = re.compile(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})\.?")
LEVELS = ("오류", "경고", "참고")


# ---------- 읽기 ----------

def read_meta(text):
    """(메타, 문제 목록). 첫머리에 --- 블록이 없으면 메타는 None이다."""
    lines = text.lstrip("﻿").splitlines()
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or lines[i].strip() != "---":
        return None, []
    meta, probs = {}, []
    for j in range(i + 1, len(lines)):
        raw = lines[j].strip()
        if raw == "---":
            return meta, probs
        line = COMMENT_RE.sub("", raw).strip()
        if not line:
            continue
        key, sep, val = line.partition(":")
        key, val = key.strip(), val.strip()
        if not sep or not key:
            probs.append(("경고", f"{j + 1}번째 줄을 읽지 못했습니다: 「{raw}」. 「키: 값」으로 씁니다"))
            continue
        if key not in KEYS:
            probs.append(("경고", f"모르는 키라서 읽지 않았습니다: 「{key}」({j + 1}번째 줄). 오타인지 봅니다"))
            continue
        if key in meta:
            probs.append(("경고", f"같은 키가 두 번 있어 뒤의 값을 썼습니다: 「{key}」"))
        meta[key] = val
    return None, [("오류", "메타의 끝 줄(---)이 없습니다")]


def parse_date(s):
    m = DATE_RE.fullmatch(s.strip())
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def parse_due(s):
    """(보드에 쓸 마감 글, 날짜, (시, 분)). 「상시」면 날짜가 None. 읽지 못하면 None."""
    s = s.strip()
    if s == "상시":
        return "상시", None, None
    m = DUE_RE.fullmatch(s)
    if not m:
        return None
    try:
        d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None
    if not m.group(4):
        return d.isoformat(), d, None
    h, mi = int(m.group(4)), int(m.group(5))
    if not ((h < 24 and mi < 60) or (h, mi) == (24, 0)):
        return None
    return f"{d.isoformat()} {h:02d}:{mi:02d}", d, (h, mi)


def parse_steps(s):
    """「서류|done, 인적성|now」를 [(이름, 상태)]로 읽는다. 문제 목록도 돌려준다."""
    steps, probs = [], []
    for seg in s.split(","):
        seg = seg.strip()
        if not seg:
            continue
        name, _, st = seg.partition("|")
        name, st = name.strip(), st.strip().lower()
        if not name:
            probs.append(f"단계 「{seg}」에 이름이 없어 뺐습니다")
            continue
        if st not in STEP_STATES:
            probs.append(f"단계 「{seg}」의 상태를 읽지 못해 todo로 봤습니다. done, now, todo, out 가운데 하나를 씁니다")
            st = "todo"
        steps.append((name, st))
    return steps, probs


def strip_suffix(name):
    for suf in SUFFIX:
        if name.endswith(suf):
            return name[:-len(suf)].strip(), suf
    return name, None


def folder_title(name):
    """「3_영업관리_1101(탈락)」에서 「영업관리」를 꺼낸다."""
    base, _ = strip_suffix(name)
    base = re.sub(r"^\d+_", "", base)
    base = re.sub(r"_\d{4}$", "", base)
    return base.replace("_", " ").strip()


def posting_file(folder):
    for name in POSTING_FILES:
        p = folder / name
        if p.is_file():
            return p
    return None


def order(p):
    m = re.match(r"(\d+)_", p.name)
    return (int(m.group(1)) if m else 10 ** 9, p.name)


def find_postings(root, issues):
    """[(회사 폴더, 공고 폴더, 공고 파일)]"""
    out = []
    for co in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name):
        if co.name.startswith(("_", ".")):
            continue
        subs = sorted((p for p in co.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))), key=order)
        direct = posting_file(co)
        if direct:
            out.append((co, co, direct))
            nested = [s.name for s in subs if posting_file(s)]
            if nested:
                issues.append(("경고", co.name, f"회사 폴더에 공고 파일이 바로 있어 하위 공고 폴더 {len(nested)}개"
                               f"({', '.join(nested)})를 읽지 않았습니다. 바로 있는 파일을 「1_<직무>_<MMDD>/」 폴더로 옮깁니다"))
            continue
        found = False
        for s in subs:
            f = posting_file(s)
            if f:
                out.append((co, s, f))
                found = True
            else:
                issues.append(("참고", f"{co.name}/{s.name}", "공고 파일(00_공고원문.md)이 없어 건너뛰었습니다"))
        if not found:
            issues.append(("참고", co.name, "공고 폴더가 없는 회사 폴더입니다"))
    return out


def load_posting(root, co_dir, post_dir, path, now, issues):
    """공고 하나를 읽어 정리한 사전을 돌려준다. 보드에 넣을 수 없으면 None."""
    where = post_dir.relative_to(root).as_posix()

    def note(level, msg):
        issues.append((level, where, msg))

    meta, probs = read_meta(path.read_text(encoding="utf-8-sig", errors="replace"))
    for level, msg in probs:
        note(level, msg)
    _, suf = strip_suffix(post_dir.name)
    guessed = False
    if meta is None:
        if probs:
            return None
        if not suf:
            note("오류", f"{path.name}에 메타가 없고 폴더 이름에도 결과 표시가 없어 보드에서 뺐습니다. 첫머리에 --- 메타를 씁니다")
            return None
        meta, guessed = {}, True
        note("경고", f"메타가 없어 폴더 이름의 {suf}을 보고 결과를 짐작했습니다. {path.name} 첫머리에 메타를 씁니다")

    co_name = strip_suffix(co_dir.name)[0]
    P = {"dir": where, "co": meta.get("회사", ""), "title": meta.get("공고", ""), "href": meta.get("링크", ""),
         "apply": meta.get("지원", ""), "qual": meta.get("자격", ""),
         "t": meta.get("트랙", ""), "kind": meta.get("고용형태", ""), "next": meta.get("다음", ""),
         "due": "", "due_date": None, "due_time": None, "sent": None, "steps": [], "prep": "",
         "state": meta.get("상태", ""), "result": "", "end_stage": meta.get("끝난 단계", "").strip()}
    if not P["co"]:
        P["co"] = co_name
        if not guessed:
            note("경고", f"회사가 없어 폴더 이름을 썼습니다: 「{co_name}」")
    if not P["title"]:
        P["title"] = folder_title(post_dir.name) if post_dir != co_dir else "(공고 이름 없음)"
        if not guessed:
            note("경고", f"공고가 없어 폴더 이름에서 따왔습니다: 「{P['title']}」")
    for key, name in (("href", "링크가"), ("apply", "지원 주소가")):
        if P[key] and not re.fullmatch(r"https?://\S+", P[key]):
            note("경고", f"{name} http로 시작하는 주소가 아닙니다: 「{P[key]}」")

    # 상태와 결과
    if guessed:
        P["state"] = "끝"
        P["result"], P["end_stage"] = SUFFIX[suf]
    elif not P["state"]:
        if suf:
            P["state"] = "끝"
            P["result"], P["end_stage"] = SUFFIX[suf][0], P["end_stage"] or SUFFIX[suf][1]
            note("경고", f"상태가 없어 폴더 이름의 {suf}을 보고 「끝」으로 봤습니다")
        else:
            note("오류", "상태가 없어 보드에서 뺐습니다. 준비, 제출, 진행, 끝 가운데 하나를 씁니다")
            return None
    elif P["state"] not in STATES:
        note("오류", f"상태 값을 읽지 못해 보드에서 뺐습니다: 「{P['state']}」. 준비, 제출, 진행, 끝 가운데 하나를 씁니다")
        return None
    if P["state"] == "끝" and not P["result"]:
        raw = meta.get("결과", "").strip()
        res = RESULT_ALIAS.get(raw, raw)
        if res in RESULTS:
            P["result"] = res
        elif suf:
            P["result"] = SUFFIX[suf][0]
            P["end_stage"] = P["end_stage"] or SUFFIX[suf][1]
            note("경고", f"결과 값을 읽지 못해 폴더 이름의 {suf}을 보고 짐작했습니다: 「{raw}」")
        else:
            what = f"결과 값을 읽지 못해 보드에서 뺐습니다: 「{raw}」." if raw else "상태가 끝인데 결과가 없어 보드에서 뺐습니다."
            note("오류", f"{what} 최종 합격, 탈락, 포기·불참, 미통보 가운데 하나를 씁니다")
            return None

    # 마감
    raw_due = meta.get("마감", "").strip()
    if raw_due:
        got = parse_due(raw_due)
        if got:
            P["due"], P["due_date"], P["due_time"] = got
        else:
            what = "마감을 읽지 못해 「상시」로 넣었습니다" if P["state"] == "준비" else "마감을 읽지 못했습니다"
            note("오류" if P["state"] == "준비" else "경고",
                 f"{what}: 「{raw_due}」. 「2026-12-20 17:00」, 「2026-12-20」, 「상시」 가운데 하나로 씁니다")
    if P["state"] == "준비":
        if not P["due"]:
            P["due"] = "상시"
            if not raw_due:
                note("경고", "마감이 없어 「상시」로 넣었습니다. 공고에서 마감을 확인해 적습니다")
        elif P["due_date"]:
            h, mi = P["due_time"] or (24, 0)
            end = dt.datetime.combine(P["due_date"], dt.time(0)) + dt.timedelta(hours=h, minutes=mi)
            if now >= end:
                note("경고", f"마감({P['due']})이 지났는데 상태가 준비입니다. 냈으면 「제출」로, "
                             f"안 냈으면 결과 「포기·불참」, 끝난 단계 「{NOT_SENT}」으로 바꿉니다")
        prep = meta.get("준비", "").strip()
        if not prep:
            prep = "시작 전"
            note("경고", "준비가 없어 「시작 전」으로 넣었습니다")
        elif prep not in PREPS:
            note("경고", f"준비 값이 정해진 값이 아닙니다: 「{prep}」. 시작 전, 초안, 서류 완성 가운데 하나를 씁니다")
        P["prep"] = prep
        return P

    # 제출 뒤
    raw_sent = meta.get("제출일", "").strip()
    if raw_sent:
        P["sent"] = parse_date(raw_sent)
        if not P["sent"]:
            note("경고", f"제출일을 읽지 못했습니다: 「{raw_sent}」. 「2026-12-18」처럼 씁니다")
    steps, sprobs = parse_steps(meta.get("단계", ""))
    for msg in sprobs:
        note("경고", msg)
    if not steps:
        if P["state"] == "진행":
            steps = [("서류", "done"), ("다음 전형", "now")]
            note("경고", "상태가 진행인데 단계가 없어 「서류|done, 다음 전형|now」로 넣었습니다")
        elif P["state"] == "제출":
            steps = [("서류", "now")]
    P["steps"] = steps
    if P["result"] == "최종 합격":
        P["steps"] = [(n, "done") for n, _ in steps] or [("서류", "done"), ("최종 합격", "done")]
    if not_sent(P):
        return P
    if not raw_sent and not guessed:
        note("경고", "제출일이 없습니다. 결과 집계에는 마감일을 대신 넣습니다")
    if P["state"] == "끝" and P["result"] == "탈락" and not P["end_stage"] and not guessed:
        note("경고", "끝난 단계가 없어 서류 탈락으로 셉니다. 떨어진 단계를 적습니다")
    if P["state"] == "끝" and P["result"] == "포기·불참" and not P["end_stage"] and not guessed:
        note("경고", f"끝난 단계가 없어 서류 단계에서 그만둔 것으로 봅니다. 제출하지 않았다면 「{NOT_SENT}」을 씁니다")
    missing = {(True, True): "트랙과 고용형태가", (True, False): "트랙이", (False, True): "고용형태가"}.get(
        (not P["t"], not P["kind"]))
    if missing and not guessed:
        note("경고", f"{missing} 없어 결과 집계에서 「미정」으로 셉니다")
    return P


def not_sent(P):
    """낸 적 없는 공고인가(제출 전에 그만둔 공고)."""
    if P["state"] != "끝" or P["result"] != "포기·불참":
        return False
    return P["end_stage"] == NOT_SENT or (not P["end_stage"] and not P["sent"])


# ---------- 보드와 결과 ----------

def end_label(P):
    """끝난 공고의 stage 글. board_build와 results_build가 이 글로 단계를 나눈다."""
    st, r = P["end_stage"], P["result"]
    if r == "탈락":
        return st or "서류"
    if r == "포기·불참":
        if not st or st.startswith("서류"):
            return "서류 단계 포기"
        return st if ("불참" in st or "포기" in st) else f"{st} 불참"
    if r == "미통보":
        return f"{st or '서류'} 결과 미통보"
    return st or r


def flow_text(steps):
    return ",".join(f"{n}|{s}" for n, s in steps)


def mmdd(d):
    return f"{d.month:02d}.{d.day:02d}" if d else ""


def make_board(posts, title):
    todo, pend, fail = [], [], []
    for P in posts:
        base = {"co": P["co"], "title": P["title"], "href": P["href"], "t": P["t"], "dir": P["dir"]}
        if P["apply"]:
            base["apply"] = P["apply"]
        if P["state"] == "준비":
            todo.append(dict(base, due=P["due"], prep=P["prep"], **({"qual": P["qual"]} if P["qual"] else {})))
        elif P["state"] in ("제출", "진행") or P["result"] == "최종 합격":
            pend.append(dict(base, sent=mmdd(P["sent"]), next=P["next"], flow=flow_text(P["steps"]), _d=P["sent"]))
        elif not not_sent(P):
            fail.append(dict(base, stage=end_label(P), when="", _d=P["sent"]))
    far = dt.date(2099, 1, 1)
    todo.sort(key=lambda r: (parse_due(r["due"])[1] or far, r["co"]))
    for rows in (pend, fail):
        rows.sort(key=lambda r: r["_d"] or dt.date(1900, 1, 1), reverse=True)
        for r in rows:
            del r["_d"]
    return {"title": title or "공채 보드",
            "_원본": "회사 폴더의 00_공고원문.md 메타. 이 파일은 board_sync.py가 다시 만들므로 손으로 고치지 않는다.",
            "todo": todo, "pending": pend, "failed": fail}


def is_iv(name):
    return "면접" in name or "인터뷰" in name


def result_row(P):
    """(결과 표 한 줄, 대회 한 줄, 뺀 까닭). 셋 가운데 하나만 값이 있다."""
    steps = P["steps"]
    iv_done = any(is_iv(n) and s in ("done", "now") for n, s in steps)
    st = P["state"]
    if st == "제출":
        res, doc, stage, iv = "미통보", "대기", "서류 결과 대기", False
    elif st == "진행":
        doc = "합격" if steps and steps[0][1] == "done" else "대기"
        res = "진행 중" if doc == "합격" else "미통보"
        now = next((n for n, s in steps if s == "now"), None)
        wait = next((n for n, s in steps if s == "todo"), None)
        stage = f"{now} 진행 중" if now else (f"{wait} 대기" if wait else "진행 중")
        iv = iv_done
    else:
        label = end_label(P)
        if "예선" in label:
            return None, {"co": P["co"], "title": P["title"],
                          "stage": label + (" 탈락" if P["result"] == "탈락" else "")}, None
        r = P["result"]
        if r == "최종 합격":
            res, doc, stage, iv = r, "합격", "최종 합격", any(is_iv(n) for n, _ in steps)
        elif r == "포기·불참" and label.startswith("서류"):
            return None, None, "early_quit"
        else:
            res, stage = r, label
            doc = ("탈락" if r == "탈락" else "대기") if label.startswith("서류") else "합격"
            iv = is_iv(label) or iv_done
    sent, est = P["sent"], False
    if not sent:
        if not P["due_date"]:
            return None, None, "no_date"
        sent, est = P["due_date"], True
    row = {"co": P["co"], "title": P["title"], "t": P["t"] or "미정", "kind": P["kind"] or "미정",
           "sent": mmdd(sent), "res": res, "stage": stage, "doc": doc, "iv": iv, "_d": sent}
    if est:
        row["est"] = True
    return row, None, None


def make_results(posts, today, title):
    apps, contests, why = [], [], {"early_quit": 0, "no_date": 0}
    plain_doc_fail = 0
    for P in posts:
        if P["state"] == "준비" or not_sent(P):
            continue
        row, contest, skip = result_row(P)
        if row:
            apps.append(row)
            if P["result"] == "탈락" and not P["end_stage"]:
                plain_doc_fail += 1
        elif contest:
            contests.append(contest)
        else:
            why[skip] += 1
    apps.sort(key=lambda r: r["_d"], reverse=True)
    dates = [r.pop("_d") for r in apps]
    notes = []
    if plain_doc_fail:
        notes.append(f"끝난 단계가 적히지 않은 탈락 {plain_doc_fail}건은 서류 탈락으로 셌습니다.")
    if why["early_quit"]:
        notes.append(f"서류 결과가 나오기 전에 그만둔 지원 {why['early_quit']}건은 집계에서 뺐습니다.")
    if why["no_date"]:
        notes.append(f"제출일과 마감이 모두 없는 지원 {why['no_date']}건은 집계에서 뺐습니다.")
    sub = ""
    if dates:
        a, b = min(dates), max(dates)
        sub = f"{a.month}월에 낸" if (a.year, a.month) == (b.year, b.month) else f"{a.month}월부터 {b.month}월까지 낸"
    return {"title": title or "지원 결과", "asof": mmdd(today), "subtitle": sub,
            "apps": apps, "contests": contests, "notes": notes}


def sync(root, now=None, title=None):
    """작업 폴더를 읽어 (보드, 결과, 문제 목록)을 돌려준다. 문제는 (수준, 위치, 글)."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"작업 폴더가 없습니다: {root}")
    now = now or dt.datetime.now()
    issues, posts = [], []
    for co_dir, post_dir, path in find_postings(root, issues):
        P = load_posting(root, co_dir, post_dir, path, now, issues)
        if P:
            posts.append(P)
    seen = {}
    for P in posts:
        for key, label in (((P["co"], P["title"]), "회사와 공고 이름이"), ((P["href"],), "링크가")):
            if not key[0]:
                continue
            if key in seen:
                issues.append(("경고", P["dir"], f"{label} 다른 폴더와 같습니다: {seen[key]}. 같은 공고라면 폴더 하나만 남깁니다"))
            else:
                seen[key] = P["dir"]
    order_ = {lv: i for i, lv in enumerate(LEVELS)}
    issues.sort(key=lambda x: (order_[x[0]], x[1]))
    return make_board(posts, title), make_results(posts, now.date(), title), issues


# ---------- 실행 ----------

def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="회사 폴더의 공고 메타로 보드 데이터를 만든다")
    ap.add_argument("root", nargs="?", help="작업 폴더(예: 채용)")
    ap.add_argument("-o", "--out", help="board_data.json 경로(기본: <작업 폴더>/_보드/board_data.json)")
    ap.add_argument("--results", help="결과 대시보드 데이터(results.json)도 이 경로에 쓴다")
    ap.add_argument("--title", help="보드와 결과 대시보드 제목")
    ap.add_argument("--check", action="store_true", help="파일을 만들지 않고 문제만 알린다")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest ok")
        return 0
    if not a.root:
        ap.error("작업 폴더가 필요합니다")
    try:
        board, results, issues = sync(a.root, title=a.title)
    except (OSError, ValueError) as err:
        print("작업 폴더를 읽지 못했습니다:", err, file=sys.stderr)
        return 2
    count = {lv: sum(1 for x in issues if x[0] == lv) for lv in LEVELS}
    shown = issues if a.check else [x for x in issues if x[0] == "오류"]
    for lv, where, msg in shown:
        print(f"{lv} {where}: {msg}")
    if a.check:
        n = len(board["todo"]) + len(board["pending"]) + len(board["failed"])
        print(f"공고 {n}건 · 오류 {count['오류']} · 경고 {count['경고']} · 참고 {count['참고']}")
        return 1 if count["오류"] or count["경고"] else 0
    out = Path(a.out) if a.out else Path(a.root) / "_보드" / "board_data.json"
    write_json(out, board)
    print(f"ok {out} · 써야 할 공고 {len(board['todo'])} · 결과 대기 {len(board['pending'])} · 끝난 지원 {len(board['failed'])}")
    if a.results:
        write_json(a.results, results)
        print(f"ok {a.results} · 지원 {len(results['apps'])} · 채용 연계 대회 {len(results['contests'])}")
    if count["경고"] or count["참고"]:
        print(f"경고 {count['경고']}건, 참고 {count['참고']}건은 --check로 봅니다")
    return 1 if count["오류"] else 0


# ---------- 시험 ----------

def selftest():
    import contextlib
    import io
    import shutil
    import tempfile

    assert parse_due("2026-12-20 17:00")[0] == "2026-12-20 17:00"
    assert parse_due("2026.12.5 9:00")[0] == "2026-12-05 09:00"
    assert parse_due("2026-12-20 24:00")[2] == (24, 0)
    assert parse_due("상시") == ("상시", None, None)
    assert parse_due("2026-12-20 24:30") is None and parse_due("12월 말") is None and parse_due("2026-02-30") is None
    assert read_meta("본문만 있다")[0] is None
    meta, probs = read_meta("---\n회사: 가나전자  # 주석\n링크: https://example.com/a#b\n# 줄 주석\n마 감: x\n---\n본문")
    assert meta == {"회사": "가나전자", "링크": "https://example.com/a#b"}, meta
    assert len(probs) == 1 and "마 감" in probs[0][1]
    assert read_meta("---\n회사: 가나\n")[1][0][0] == "오류"
    assert parse_steps("서류|done, 인적성 | NOW ,면접")[0] == [("서류", "done"), ("인적성", "now"), ("면접", "todo")]
    assert folder_title("3_영업 관리_1101(탈락)") == "영업 관리" and folder_title("1_서비스기획_1115") == "서비스기획"

    def meta_md(**kw):
        body = "".join(f"{k.replace('_', ' ')}: {v}\n" for k, v in kw.items())
        return f"---\n{body}---\n(공고 원문)\n"

    tmp = Path(tempfile.mkdtemp(prefix="board_sync_"))
    try:
        root = tmp / "채용"
        files = {
            "_공통/profile.json": "{}",
            "_보드/board_data.json": "{}",
            ".git/00_공고원문.md": meta_md(상태="준비"),
            "가나전자/00_회사_공통.md": "회사 공통 자료",
            "가나전자/1_상품기획_1220/00_공고원문.md": meta_md(
                회사="가나전자", 공고="상품기획 신입", 링크="https://example.com/1#apply", 지원="https://example.com/apply/1",
                마감="2026-12-20 17:00  # 공고 기준", 트랙="대기업", 고용형태="정규직", 상태="준비", 준비="초안",
                자격="확인 필요 (사이트 표시는 경력, 본문은 신입)"),
            "가나전자/2_마케팅_1031/00_공고원문.md": meta_md(
                회사="가나전자", 공고="마케팅", 링크="https://example.com/2", 마감="2026-10-31", 트랙="대기업",
                고용형태="정규직", 상태="끝", 제출일="2026-10-30", 결과="탈락", 끝난_단계="서류"),
            "가나전자/3_영업관리_1101(탈락)/00_공고.md": "메타 없는 옛 공고\n",
            "가나전자/면접준비/메모.md": "x",
            "다라소프트/00_공고원문.md": meta_md(
                회사="다라소프트", 공고="서비스기획", 마감="2026-10-15", 트랙="IT·AI", 고용형태="정규직",
                상태="끝", 제출일="2026-10-12", 단계="서류|done, 1차 면접|out", 결과="불참", 끝난_단계="1차 면접"),
            "마바테크/1_IT기획_1110/00_공고원문.md": meta_md(
                회사="마바테크", 공고="IT 기획", 링크="https://example.com/3", 마감="2026-11-10", 트랙="중견",
                고용형태="정규직", 상태="진행", 제출일="2026-11-08", 단계="서류|done, 1차 면접|now, 최종 면접|todo",
                다음="1차 면접 12.11 14:00"),
            "마바테크/2_데이터_1130/00_공고원문.md": meta_md(
                회사="마바테크", 공고="데이터 분석", 마감="2026-11-30", 상태="준비", 준비="시작 전", 지원="careers/apply"),
            "마바테크/3_기획_1201/00_공고원문.md": meta_md(회사="마바테크", 공고="기획", 상태="대기"),
            "마바테크/4_운영_1203/00_공고원문.md": meta_md(
                회사="마바테크", 공고="운영", 마감="2026-12-03", 상태="끝", 결과="포기", 끝난_단계="제출 전"),
            "마바테크/10_오늘마감_1205/00_공고원문.md": meta_md(
                회사="마바테크", 공고="오늘 마감", 마감="2026-12-05 24:00", 상태="준비", 준비="서류 완성"),
            "사아은행/1_디지털_1128/00_공고원문.md": meta_md(
                회사="사아은행", 공고="디지털 기획", 마감="2026-11-28", 트랙="대기업", 고용형태="정규직",
                상태="제출", 제출일="2026-11-27", 지원="https://example.com/apply/9"),
            "사아은행/2_AI_1015/00_공고원문.md": meta_md(
                회사="사아은행", 공고="AI 기획", 마감="2026-10-15", 트랙="IT·AI", 고용형태="채용연계형 인턴",
                상태="끝", 제출일="2026-10-14", 단계="서류|done, 1차 면접|done", 결과="미통보", 끝난_단계="1차 면접"),
            "사아은행/3_해커톤_0920/00_공고원문.md": meta_md(
                회사="사아은행", 공고="AI 해커톤", 마감="2026-09-20", 트랙="IT·AI", 고용형태="체험형·계약직",
                상태="끝", 제출일="2026-09-18", 결과="탈락", 끝난_단계="1차 예선"),
            "사아은행/4_정규_1001/00_공고원문.md": meta_md(
                회사="사아은행", 공고="정규직 공채", 마감="2026-10-01", 상태="끝", 제출일="2026-09-30",
                단계="서류|done, 1차 면접|done, 최종 면접|now", 결과="합격", 트랙="대기업", 고용형태="정규직"),
            "사아은행/5_서류포기_1002/00_공고원문.md": meta_md(
                회사="사아은행", 공고="서류 포기", 마감="2026-10-02", 상태="끝", 제출일="2026-10-01", 결과="포기·불참",
                트랙="대기업", 고용형태="정규직"),
            "카타물산/00_공고원문.md": meta_md(
                회사="카타물산", 공고="경영기획", 마감="상시", 상태="준비", 준비="반쯤"),
            "카타물산/1_영업_1220/00_공고원문.md": meta_md(회사="카타물산", 공고="영업", 상태="준비"),
            "자차플랫폼/메모.md": "공고 폴더가 없다",
        }
        for rel, text in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        now = dt.datetime(2026, 12, 5, 12, 0)
        board, results, issues = sync(root, now, "시험 보드")

        def has(level, where, piece):
            return any(lv == level and w == where and piece in m for lv, w, m in issues)

        todo = [(r["co"], r["title"], r["due"], r["prep"]) for r in board["todo"]]
        assert todo == [("마바테크", "데이터 분석", "2026-11-30", "시작 전"),
                        ("마바테크", "오늘 마감", "2026-12-05 24:00", "서류 완성"),
                        ("가나전자", "상품기획 신입", "2026-12-20 17:00", "초안"),
                        ("카타물산", "경영기획", "상시", "반쯤")], todo
        assert board["todo"][2]["href"] == "https://example.com/1#apply"
        assert board["todo"][2]["apply"] == "https://example.com/apply/1"
        assert board["todo"][2]["qual"] == "확인 필요 (사이트 표시는 경력, 본문은 신입)"
        assert "apply" not in board["todo"][1] and "qual" not in board["todo"][1]
        assert board["pending"][0]["apply"] == "https://example.com/apply/9"
        assert board["todo"][2]["dir"] == "가나전자/1_상품기획_1220"
        pend = {r["co"] + " " + r["title"]: r for r in board["pending"]}
        assert set(pend) == {"마바테크 IT 기획", "사아은행 디지털 기획", "사아은행 정규직 공채"}
        assert pend["마바테크 IT 기획"]["flow"] == "서류|done,1차 면접|now,최종 면접|todo"
        assert pend["마바테크 IT 기획"]["sent"] == "11.08" and pend["마바테크 IT 기획"]["next"] == "1차 면접 12.11 14:00"
        assert pend["사아은행 디지털 기획"]["flow"] == "서류|now"
        assert pend["사아은행 정규직 공채"]["flow"] == "서류|done,1차 면접|done,최종 면접|done"
        assert [r["co"] for r in board["pending"]] == ["사아은행", "마바테크", "사아은행"]   # 최근 제출 순
        fail = {r["co"] + " " + r["title"]: r["stage"] for r in board["failed"]}
        assert fail == {"가나전자 마케팅": "서류", "가나전자 영업관리": "서류", "다라소프트 서비스기획": "1차 면접 불참",
                        "사아은행 AI 기획": "1차 면접 결과 미통보", "사아은행 AI 해커톤": "1차 예선",
                        "사아은행 서류 포기": "서류 단계 포기"}, fail
        assert "마바테크 운영" not in fail and "마바테크 기획" not in fail

        assert has("오류", "마바테크/3_기획_1201", "「대기」")
        assert has("경고", "마바테크/2_데이터_1130", "마감(2026-11-30)이 지났")
        assert not any(w == "마바테크/10_오늘마감_1205" and "지났" in m for _, w, m in issues)   # 24:00이라 아직
        assert has("경고", "가나전자/3_영업관리_1101(탈락)", "(탈락)을 보고")
        assert has("참고", "가나전자/면접준비", "공고 파일")
        assert has("참고", "자차플랫폼", "공고 폴더가 없는")
        assert has("경고", "카타물산", "하위 공고 폴더 1개")
        assert has("경고", "카타물산", "「반쯤」")
        assert has("경고", "마바테크/2_데이터_1130", "지원 주소가 http로 시작하는")
        assert not any(w == "가나전자/1_상품기획_1220" for _, w, _ in issues)   # 메타를 다 채운 공고
        assert not any(w.startswith(("_", ".")) for _, w, _ in issues)
        assert issues[0][0] == "오류"

        apps = {r["co"] + " " + r["title"]: r for r in results["apps"]}
        assert set(apps) == {"가나전자 마케팅", "다라소프트 서비스기획", "마바테크 IT 기획", "사아은행 디지털 기획",
                             "사아은행 AI 기획", "사아은행 정규직 공채"}, set(apps)
        a = apps["마바테크 IT 기획"]
        assert (a["res"], a["doc"], a["iv"], a["stage"]) == ("진행 중", "합격", True, "1차 면접 진행 중")
        a = apps["사아은행 디지털 기획"]
        assert (a["res"], a["doc"], a["iv"]) == ("미통보", "대기", False)
        a = apps["사아은행 AI 기획"]
        assert (a["res"], a["doc"], a["iv"], a["kind"]) == ("미통보", "합격", True, "채용연계형 인턴")
        a = apps["다라소프트 서비스기획"]
        assert (a["res"], a["doc"], a["iv"], a["stage"]) == ("포기·불참", "합격", True, "1차 면접 불참")
        a = apps["가나전자 마케팅"]
        assert (a["res"], a["doc"], a["stage"], a["sent"]) == ("탈락", "탈락", "서류", "10.30") and "est" not in a
        assert apps["사아은행 정규직 공채"]["res"] == "최종 합격" and apps["사아은행 정규직 공채"]["iv"] is True
        assert results["contests"] == [{"co": "사아은행", "title": "AI 해커톤", "stage": "1차 예선 탈락"}]
        assert any("그만둔 지원 1건" in n for n in results["notes"])
        assert any("제출일과 마감이 모두 없는 지원 1건" in n for n in results["notes"])   # 메타 없는 (탈락) 폴더
        assert results["subtitle"] == "9월부터 11월까지 낸" and results["asof"] == "12.05"
        assert [r["sent"] for r in results["apps"]] == sorted((r["sent"] for r in results["apps"]), reverse=True)

        # 같은 폴더의 board_build와 results_build가 그대로 읽는다
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import board_build
        import results_build
        page, counts = board_build.render(board_build.normalize(board)[0], now.date(), "")
        assert counts == (4, 3, 6) and "1차 면접 불참" in page and "시험 보드" in page
        checked, _ = results_build.check(json.loads(json.dumps(results)))
        assert len(checked["apps"]) == 6
        assert "<!doctype html>" in results_build.render(checked, "")

        # 명령줄
        out = tmp / "out" / "board.json"
        res = tmp / "out" / "results.json"
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            assert main([str(root), "--check"]) == 1
            assert not (root / "_보드" / "board_data.json").read_text(encoding="utf-8").strip("{}\n")
            assert main([str(root), "-o", str(out), "--results", str(res)]) == 1    # 오류 1건이 있다
        assert "오류 마바테크/3_기획_1201" in buf.getvalue()
        assert json.loads(out.read_text(encoding="utf-8"))["todo"] and json.loads(res.read_text(encoding="utf-8"))["apps"]
        clean = tmp / "clean"
        (clean / "가나전자" / "1_상품기획_1220").mkdir(parents=True)
        (clean / "가나전자" / "1_상품기획_1220" / "00_공고원문.md").write_text(meta_md(
            회사="가나전자", 공고="상품기획", 링크="https://example.com/1", 마감="2099-12-20", 트랙="대기업",
            고용형태="정규직", 상태="준비", 준비="초안"), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            assert main([str(clean), "--check"]) == 0
            assert main([str(clean)]) == 0
        assert (clean / "_보드" / "board_data.json").is_file()
        with contextlib.redirect_stderr(io.StringIO()):
            assert main([str(tmp / "없는 폴더")]) == 2
        empty = tmp / "empty"
        empty.mkdir()
        b, r, i = sync(empty, now)
        assert b["todo"] == b["pending"] == b["failed"] == [] and r["apps"] == [] and i == []
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
