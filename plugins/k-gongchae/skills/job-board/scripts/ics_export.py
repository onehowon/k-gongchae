#!/usr/bin/env python3
"""지원 보드(board_data.json)의 마감과 전형 일정을 달력 파일(.ics)로 내보낸다.

사용
  python3 -I ics_export.py <board_data.json> -o <공채일정.ics> [--year 2026]
  python3 -I ics_export.py --root <작업 폴더> [-o <작업 폴더>/_보드/공채일정.ics] [--year 2026]
  python3 -I ics_export.py --selftest

- board_data.json은 board_sync.py가 만든 파일이다. --root를 주면 board_sync.py로 회사 폴더를 바로 읽는다.
- todo[].due
  "YYYY-MM-DD HH:MM"은 그 시각의 마감 일정, "YYYY-MM-DD"는 그날 종일 일정이 된다. "상시"는 건너뛴다.
  「24:00」 마감은 같은 날 23:59로 넣는다(다음 날 00:00으로 넣으면 달력에 하루 늦게 보인다).
- pending[].next
  「인적성 10.18」, 「1차 면접 11.27 14:00」, 「11.27(금) 14:00~15:00 임원 면접」처럼 적힌 날짜와 시각을 읽는다.
  날짜 앞의 말(없으면 뒤의 말)을 일정 이름으로 쓴다. 시각만 있고 끝 시각이 없으면 1시간짜리로 넣는다.
  연도는 --year를 따른다. 없으면 올해로 보고, 석 달 넘게 지난 날짜는 내년으로 본다.
  날짜를 읽지 못한 메모는 화면에 찍는다.
- 알림: 시각이 있는 일정은 하루 전과 3시간 전, 종일 일정은 전날 09:00과 당일 09:00.
- 같은 공고는 몇 번을 내보내도 같은 UID를 쓴다(회사, 공고 이름, 일정 이름으로 만든다).

종료 코드: 0 만듦 · 1 입력 오류
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

PRODID = "-//k-gongchae//job-board ics_export//KO"

# 시간대는 떠다니는 시각(floating) 대신 TZID=Asia/Seoul과 VTIMEZONE을 쓴다.
# 한국 채용의 마감과 면접 시각은 한국 시각으로 정해진다. floating으로 두면 해외에서 달력을 여는 사람
# (교환학생, 출장 중인 사람)에게 「17:00 마감」이 그 나라 17:00으로 보여, 실제 마감을 놓칠 수 있다.
# 서울은 1988년 뒤로 서머타임이 없어서 VTIMEZONE은 STANDARD 하나로 충분하다.
# 날짜만 있는 종일 일정(VALUE=DATE)은 RFC 5545에서 원래 시간대를 갖지 않으므로 그대로 둔다.
TZID = "Asia/Seoul"
KST = dt.timezone(dt.timedelta(hours=9))
VTIMEZONE = ["BEGIN:VTIMEZONE", f"TZID:{TZID}", "BEGIN:STANDARD", "DTSTART:19700101T000000",
             "TZOFFSETFROM:+0900", "TZOFFSETTO:+0900", "TZNAME:KST", "END:STANDARD", "END:VTIMEZONE"]

TIMED_ALARMS = ["-P1D", "-PT3H"]   # 하루 전, 3시간 전
DAY_ALARMS = ["-PT15H", "PT9H"]    # 종일 일정은 시각을 몰라 「3시간 전」을 셀 수 없다. 전날 09:00과 당일 09:00
STEP_MINUTES = 60                  # 끝 시각이 없는 전형 일정의 길이
ROLL_DAYS = 90                     # 연도 없는 날짜가 이만큼 넘게 지났으면 내년으로 본다

DATE_RE = re.compile(
    r"(?<![A-Za-z\d.])(?:(\d{4})\.\s*)?(\d{1,2})\.(\d{1,2})(?![\d%])\.?"   # (YYYY.)MM.DD
    r"(?:\s*\([^)]{0,6}\))?"                                             # (금) 같은 요일
    r"(?:\s*(\d{1,2}):(\d{2})(?:\s*[~-]\s*(\d{1,2}):(\d{2}))?)?")          # HH:MM, HH:MM~HH:MM
EDGE = r"\s,·/|;:~\-()\[\]"


# ---------- RFC 5545 글자 처리 ----------

def esc(s):
    """TEXT 값 이스케이프(3.3.11). 역슬래시, 세미콜론, 쉼표, 줄바꿈."""
    s = s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return s.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")


def unesc(s):
    return re.sub(r"\\([\\;,nN])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), s)


def fold(line):
    """75옥텟마다 접는다(3.1). 다음 줄은 공백 하나로 시작하고, UTF-8 글자 하나를 두 줄로 가르지 않는다."""
    parts, cur, size = [], "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        if size + n > 75:
            parts.append(cur)
            cur, size = " ", 1
        cur += ch
        size += n
    parts.append(cur)
    return "\r\n".join(parts)


def unfold(text):
    out = []
    for ln in text.split("\r\n"):
        if ln[:1] in (" ", "\t") and out:
            out[-1] += ln[1:]
        else:
            out.append(ln)
    if out and out[-1] == "":
        out.pop()
    return out


# ---------- 보드 읽기 ----------

def clock(h, m):
    """시와 분으로 dt.time을 만든다. 「24:00」은 그날 23:59로 본다. 틀린 시각은 ValueError."""
    h, m = int(h), int(m)
    if (h, m) == (24, 0):
        return dt.time(23, 59)
    return dt.time(h, m)


def clean(s):
    s = re.sub(rf"^[{EDGE}]+|[{EDGE}]+$", "", s)
    return re.sub(r"^(까지|부터|에)\s*", "", s).strip()


def pick_year(mo, d, year, today):
    """연도 없는 MM.DD에 연도를 붙인다. 돌려주는 두 번째 값은 내년으로 넘겼는지."""
    if year:
        return year, False
    try:
        cand = dt.date(today.year, mo, d)
    except ValueError:
        return today.year, False
    if (today - cand).days > ROLL_DAYS:
        return today.year + 1, True
    return today.year, False


def parse_next(text, year, today):
    """next 메모에서 일정을 꺼낸다. (일정 목록, 읽지 못한 조각 목록)을 돌려준다."""
    ms = list(DATE_RE.finditer(text))
    events, bad = [], []
    for i, m in enumerate(ms):
        before = text[(ms[i - 1].end() if i else 0):m.start()]
        after = text[m.end():(ms[i + 1].start() if i + 1 < len(ms) else len(text))]
        mo, d = int(m.group(2)), int(m.group(3))
        if m.group(1):
            y, rolled = int(m.group(1)), False
        else:
            y, rolled = pick_year(mo, d, year, today)
        try:
            date = dt.date(y, mo, d)
            start = clock(m.group(4), m.group(5)) if m.group(4) else None
            end = clock(m.group(6), m.group(7)) if m.group(6) else None
        except ValueError:
            bad.append(m.group(0).strip())
            continue
        if end and end <= start:
            bad.append(m.group(0).strip())
            continue
        events.append({"label": clean(before) or clean(after), "date": date, "start": start,
                       "end": end, "rolled": rolled})
    return events, bad


def now_step(flow):
    for seg in (flow or "").split(","):
        name, _, st = seg.partition("|")
        if st.strip() == "now":
            return name.strip()
    return ""


def make_uid(*parts):
    return hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()[:20] + "@k-gongchae"


def good_url(href):
    return bool(re.fullmatch(r"https?://[^\s\x00-\x1f\x7f]+", href or ""))


def vevent(uid, summary, date, start, end_dt, desc, href, stamp, transparent=False):
    """start가 None이면 종일 일정. end_dt가 None이면 DTEND를 두지 않는다(그 시각에 끝나는 한 점)."""
    L = ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}"]
    if start is None:
        L += [f"DTSTART;VALUE=DATE:{date:%Y%m%d}", f"DTEND;VALUE=DATE:{date + dt.timedelta(days=1):%Y%m%d}"]
    else:
        begin = dt.datetime.combine(date, start)
        L.append(f"DTSTART;TZID={TZID}:{begin:%Y%m%dT%H%M%S}")
        if end_dt:
            L.append(f"DTEND;TZID={TZID}:{end_dt:%Y%m%dT%H%M%S}")
    L.append(f"SUMMARY:{esc(summary)}")
    if desc:
        L.append(f"DESCRIPTION:{esc(desc)}")
    if good_url(href):
        L.append(f"URL:{href}")
    if transparent:
        L.append("TRANSP:TRANSPARENT")
    for trig in (TIMED_ALARMS if start else DAY_ALARMS):
        L += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{esc(summary)}", f"TRIGGER:{trig}", "END:VALARM"]
    L.append("END:VEVENT")
    return L


def build(board, now, today, year=None):
    """(ics 바이트, 보고)를 돌려준다."""
    stamp = now.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    title = board.get("title") or "공채 일정"
    L = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
         f"X-WR-CALNAME:{esc(title)}", f"X-WR-TIMEZONE:{TZID}"] + VTIMEZONE
    rep = {"due": 0, "step": 0, "skip": 0, "unread": [], "rolled": []}

    for r in board.get("todo", []):
        co, ti, href = r.get("co", ""), r.get("title", ""), r.get("href", "")
        name = f"{co} {ti}".strip()
        due = (r.get("due") or "").strip()
        if due == "상시":
            rep["skip"] += 1
            continue
        m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})(?:\s+(\d{1,2}):(\d{2}))?", due)
        try:
            date = dt.date.fromisoformat(m.group(1))
            start = clock(m.group(2), m.group(3)) if m.group(2) else None
        except (AttributeError, ValueError):
            rep["unread"].append((name, due))
            continue
        desc = [f"공고: {href}"] if href else []
        if start is None:
            desc.append("보드에 마감 시각이 없어 종일 일정으로 넣었습니다. 공고에서 시각을 확인하세요.")
        elif (int(m.group(2)), int(m.group(3))) == (24, 0):
            desc.append("공고의 24:00 마감을 같은 날 23:59로 넣었습니다.")
        L += vevent(make_uid("todo", co, ti), f"마감 · {name}", date, start, None, "\n".join(desc), href, stamp,
                    transparent=True)
        rep["due"] += 1

    for r in board.get("pending", []):
        co, ti, href = r.get("co", ""), r.get("title", ""), r.get("href", "")
        name = f"{co} {ti}".strip()
        text = (r.get("next") or "").strip()
        if not text:
            continue
        events, bad = parse_next(text, year, today)
        if bad or not events:
            rep["unread"].append((name, text))
        seen = {}
        for ev in events:
            label = ev["label"] or now_step(r.get("flow")) or "전형 일정"
            seen[label] = seen.get(label, 0) + 1
            uid = make_uid("pending", co, ti, label, str(seen[label]))
            end_dt = None
            if ev["start"]:
                begin = dt.datetime.combine(ev["date"], ev["start"])
                end_dt = (dt.datetime.combine(ev["date"], ev["end"]) if ev["end"]
                          else begin + dt.timedelta(minutes=STEP_MINUTES))
            desc = [f"보드 메모: {text}"] + ([f"공고: {href}"] if href else [])
            if ev["rolled"]:
                desc.append(f"메모에 연도가 없어 {ev['date'].year}년으로 보았습니다.")
                rep["rolled"].append((name, label, ev["date"]))
            L += vevent(uid, f"{label} · {name}", ev["date"], ev["start"], end_dt, "\n".join(desc), href, stamp)
            rep["step"] += 1

    L.append("END:VCALENDAR")
    return ("\r\n".join(fold(x) for x in L) + "\r\n").encode("utf-8"), rep


# ---------- 구조 검사 ----------

PARENT = {"VCALENDAR": None, "VEVENT": "VCALENDAR", "VTIMEZONE": "VCALENDAR", "STANDARD": "VTIMEZONE",
          "DAYLIGHT": "VTIMEZONE", "VALARM": "VEVENT"}
TEXT_PROPS = {"SUMMARY", "DESCRIPTION", "X-WR-CALNAME", "LOCATION", "COMMENT"}
DUR_RE = re.compile(r"[+-]?P(?:\d+W|(?=\d|T\d)(?:\d+D)?(?:T(?=\d)(?:\d+H)?(?:\d+M)?(?:\d+S)?)?)")


def validate(data):
    """RFC 5545 구조를 검사한다. 어긋나면 AssertionError. 일정 수를 돌려준다."""
    assert data.startswith(b"BEGIN:VCALENDAR\r\n"), "BEGIN:VCALENDAR로 시작하지 않습니다"
    assert data.endswith(b"END:VCALENDAR\r\n"), "END:VCALENDAR와 CRLF로 끝나지 않습니다"
    for raw in data.split(b"\r\n")[:-1]:
        assert b"\n" not in raw and b"\r" not in raw, "CRLF가 아닌 줄바꿈이 있습니다"
        assert len(raw) <= 75, f"75옥텟을 넘는 줄: {raw[:40]!r}"
        raw.decode("utf-8")  # 접은 자리에서 글자가 갈렸으면 여기서 깨진다
    stack, uids, tz_def, tz_used, n_events = [], set(), set(), set(), 0
    for ln in unfold(data.decode("utf-8")):
        name, sep, value = ln.partition(":")
        assert sep, f"「:」이 없는 줄: {ln}"
        prop, *params = name.split(";")
        assert re.fullmatch(r"[A-Z][A-Z0-9-]*", prop), f"속성 이름이 이상합니다: {prop}"
        for p in params:
            k, _, v = p.partition("=")
            if k == "TZID":
                tz_used.add(v)
        if prop == "BEGIN":
            assert value in PARENT, f"모르는 구성 요소: {value}"
            assert (stack[-1][0] if stack else None) == PARENT[value], f"{value}가 있을 자리가 아닙니다"
            stack.append((value, {}, []))
            continue
        if prop == "END":
            assert stack and stack[-1][0] == value, f"END:{value}의 짝이 맞지 않습니다"
            comp, props, kids = stack.pop()
            if stack:
                stack[-1][2].append(comp)
            one = lambda k: props.get(k, [])  # noqa: E731
            if comp == "VCALENDAR":
                assert [v for _, v in one("VERSION")] == ["2.0"], "VERSION:2.0이 없습니다"
                assert len(one("PRODID")) == 1, "PRODID가 없습니다"
                assert not stack, "VCALENDAR 밖에 무언가 있습니다"
            elif comp == "VEVENT":
                for k in ("UID", "DTSTAMP", "DTSTART"):
                    assert len(one(k)) == 1, f"VEVENT에 {k}가 하나가 아닙니다"
                uid = one("UID")[0][1]
                assert uid not in uids, f"UID가 겹칩니다: {uid}"
                uids.add(uid)
                assert re.fullmatch(r"\d{8}T\d{6}Z", one("DTSTAMP")[0][1]), "DTSTAMP는 UTC여야 합니다"
                if one("DTEND"):
                    (sp, sv), (ep, ev) = one("DTSTART")[0], one("DTEND")[0]
                    assert sp == ep and len(sv) == len(ev) and ev > sv, "DTEND가 DTSTART보다 늦지 않습니다"
                n_events += 1
            elif comp == "VALARM":
                for k in ("ACTION", "TRIGGER", "DESCRIPTION"):
                    assert len(one(k)) == 1, f"VALARM에 {k}가 하나가 아닙니다"
                assert DUR_RE.fullmatch(one("TRIGGER")[0][1]), "TRIGGER 기간 형식이 틀렸습니다"
            elif comp == "VTIMEZONE":
                assert len(one("TZID")) == 1 and kids, "VTIMEZONE에 TZID나 STANDARD가 없습니다"
                tz_def.add(one("TZID")[0][1])
            elif comp in ("STANDARD", "DAYLIGHT"):
                for k in ("DTSTART", "TZOFFSETFROM", "TZOFFSETTO"):
                    assert one(k), f"{comp}에 {k}가 없습니다"
            continue
        assert stack, f"구성 요소 밖의 속성: {prop}"
        stack[-1][1].setdefault(prop, []).append((params, value))
        if prop in TEXT_PROPS:
            rest = re.sub(r"\\[\\;,nN]", "", value)
            assert not re.search(r"[\\;,]", rest), f"{prop}에 이스케이프하지 않은 글자가 있습니다: {value}"
    assert not stack, "닫히지 않은 구성 요소가 있습니다"
    assert tz_used <= tz_def, f"VTIMEZONE 없이 쓴 TZID: {tz_used - tz_def}"
    return n_events


# ---------- 시험 ----------

def selftest():
    # 이스케이프와 접기
    s = "a,b;c\\d\n줄"
    assert esc(s) == "a\\,b\\;c\\\\d\\n줄" and unesc(esc(s)) == s
    long = "SUMMARY:" + "가나다라마바사, 아자차카" * 8
    parts = fold(long).split("\r\n")
    assert len(parts) > 3 and all(len(p.encode("utf-8")) <= 75 for p in parts)
    assert all(p.startswith(" ") for p in parts[1:]) and unfold(fold(long)) == [long]
    assert fold("A" * 75) == "A" * 75 and fold("A" * 76).count("\r\n") == 1
    assert fold("A" * 74 + "가") == "A" * 74 + "\r\n 가"   # 3옥텟 글자를 가르지 않는다

    # next 메모 읽기
    T = dt.date(2026, 12, 5)

    def one(text, year=None):
        evs, bad = parse_next(text, year, T)
        assert not bad and len(evs) == 1, (text, evs, bad)
        e = evs[0]
        return e["label"], e["date"], e["start"], e["end"], e["rolled"]

    assert one("인적성 10.18") == ("인적성", dt.date(2026, 10, 18), None, None, False)
    assert one("1차 면접 11.27 14:00") == ("1차 면접", dt.date(2026, 11, 27), dt.time(14), None, False)
    assert one("11.27(금) 14:00~15:30 임원 면접") == ("임원 면접", dt.date(2026, 11, 27), dt.time(14),
                                                   dt.time(15, 30), False)
    assert one("2027.01.08 최종 면접")[:2] == ("최종 면접", dt.date(2027, 1, 8))
    assert one("~12.20까지 과제 제출")[0] == "과제 제출"
    assert one("임원 면접 01.08") == ("임원 면접", dt.date(2027, 1, 8), None, None, True)    # 연말이라 내년
    assert one("임원 면접 01.08", 2026)[1:] == (dt.date(2026, 1, 8), None, None, False)    # --year를 따른다
    evs, bad = parse_next("서류 발표 10.10, 인적성 10.18", None, T)
    assert [e["label"] for e in evs] == ["서류 발표", "인적성"] and not bad
    for t in ("다음 주 발표", "인적성 13.40", "면접 11.31", "면접 11.27 25:00", "v1.2 배포", "합격률 3.5%"):
        evs, bad = parse_next(t, None, T)
        assert not evs, (t, evs)
    assert parse_next("면접 11.27 15:00~14:00", None, T)[1]

    # 보드 하나를 내보내고 구조를 검사한다
    board = {"title": "시험, 보드; 제목",
             "todo": [{"co": "가나전자", "title": "상품기획, 신입", "due": "2026-10-20 17:00", "href": "https://example.com/1"},
                      {"co": "다라소프트", "title": "서비스기획", "due": "상시"},
                      {"co": "마바테크", "title": "IT 기획", "due": "2026-10-28", "href": "https://example.com/3"},
                      {"co": "카타물산", "title": "경영기획", "due": "10월 말"}],
             "pending": [{"co": "사아은행", "title": "디지털 기획", "next": "인적성 10.18", "flow": "서류|done,인적성|now"},
                         {"co": "파하모빌리티", "title": "사업개발 " + "아주 긴 공고 이름 " * 6,
                          "next": "1차 면접 11.27 14:00, 임원 면접 01.08", "href": "https://example.com/6?a=1,2"},
                         {"co": "자차플랫폼", "title": "PM 인턴", "next": "12.12", "flow": "서류|done,면접|now"},
                         {"co": "가나게임즈", "title": "사업 인턴", "next": "다음 주 발표"},
                         {"co": "다라반도체", "title": "AI", "next": ""}]}
    now1 = dt.datetime(2026, 12, 5, 1, 2, 3, tzinfo=dt.timezone.utc)
    data, rep = build(board, now1, T)
    assert validate(data) == 6
    assert rep["due"] == 2 and rep["skip"] == 1 and rep["step"] == 4
    assert ("카타물산 경영기획", "10월 말") in rep["unread"] and ("가나게임즈 사업 인턴", "다음 주 발표") in rep["unread"]
    assert len(rep["unread"]) == 2 and len(rep["rolled"]) == 1
    text = data.decode("utf-8")
    lines = unfold(text)
    assert "X-WR-CALNAME:시험\\, 보드\\; 제목" in lines
    assert "DTSTART;TZID=Asia/Seoul:20261020T170000" in lines           # 시각 있는 마감
    assert "DTSTART;VALUE=DATE:20261028" in lines and "DTEND;VALUE=DATE:20261029" in lines
    assert "DTSTART;TZID=Asia/Seoul:20261127T140000" in lines and "DTEND;TZID=Asia/Seoul:20261127T150000" in lines
    assert "DTSTART;VALUE=DATE:20270108" in lines                        # 연말에 본 01.08은 내년
    assert "SUMMARY:면접 · 자차플랫폼 PM 인턴" in lines                     # 날짜만 있으면 flow의 지금 단계
    assert "SUMMARY:마감 · 가나전자 상품기획\\, 신입" in lines
    assert "URL:https://example.com/6?a=1,2" in lines
    assert lines.count("TRIGGER:-P1D") == lines.count("TRIGGER:-PT3H") == 2
    assert lines.count("TRIGGER:-PT15H") == lines.count("TRIGGER:PT9H") == 4
    assert "BEGIN:VTIMEZONE" in lines and "TZID:Asia/Seoul" in lines
    assert all(len(x.encode("utf-8")) <= 75 for x in text.split("\r\n"))

    # UID는 내보낼 때마다 같고, DTSTAMP만 바뀐다
    data2, _ = build(board, now1 + dt.timedelta(days=3), T)
    uid = lambda d: [x for x in unfold(d.decode("utf-8")) if x.startswith("UID:")]  # noqa: E731
    assert uid(data) == uid(data2) and len(set(uid(data))) == 6 and data != data2
    moved = json.loads(json.dumps(board))
    moved["todo"][0]["due"] = "2026-10-21 18:00"                        # 마감이 바뀌어도 같은 일정
    assert uid(build(moved, now1, T)[0]) == uid(data)

    # 검사기가 틀린 파일을 잡는다
    def broken(d):
        try:
            validate(d)
        except AssertionError:
            return True
        return False

    assert broken(data.replace(b"\r\n", b"\n"))
    assert broken(data.replace(b"BEGIN:VALARM", b"BEGIN:VALARM\r\n" + b"X-LONG:" + b"a" * 80, 1))
    assert broken(re.sub(rb"UID:[^\r]+\r\n", b"", data, count=1))
    assert broken(data.replace(b"SUMMARY:\xeb\xa7\x88\xea\xb0\x90 \xc2\xb7", b"SUMMARY:a,b", 1))
    assert broken(data.replace(b"TZID:Asia/Seoul\r\n", b"TZID:Asia/Tokyo\r\n", 1))
    assert broken(data.replace(b"END:VEVENT\r\n", b"", 1))
    assert broken(data.replace(b"TRIGGER:-P1D", b"TRIGGER:-1D", 1))
    assert broken(data[:-2])
    # 빈 보드도 맞는 파일이다
    assert validate(build({}, now1, T)[0]) == 0

    # 「24:00」 마감은 같은 날 23:59
    assert clock("24", "00") == dt.time(23, 59)
    late = {"todo": [{"co": "가나게임즈", "title": "사업PM", "due": "2026-12-15 24:00"},
                     {"co": "다라반도체", "title": "AI", "due": "2026-12-15 24:30"}],
            "pending": [{"co": "마바테크", "title": "IT 기획", "next": "과제 제출 12.20 22:00~24:00"}]}
    data, rep = build(late, now1, T)
    lines = unfold(data.decode("utf-8"))
    assert validate(data) == 2 and rep["unread"] == [("다라반도체 AI", "2026-12-15 24:30")]
    assert "DTSTART;TZID=Asia/Seoul:20261215T235900" in lines
    assert any("24:00 마감을 같은 날 23:59로" in unesc(x) for x in lines if x.startswith("DESCRIPTION:"))
    assert "DTEND;TZID=Asia/Seoul:20261220T235900" in lines

    # --root: board_sync.py로 회사 폴더를 바로 읽는다
    import contextlib
    import io
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="ics_export_"))
    try:
        posts = {"가나게임즈/1_사업PM_1215": "회사: 가나게임즈\n공고: 사업PM\n마감: 2099-12-15 24:00\n상태: 준비\n준비: 초안\n",
                 "마바테크/1_IT기획_1110": "회사: 마바테크\n공고: IT 기획\n마감: 2026-11-10\n상태: 진행\n"
                                         "제출일: 2026-11-08\n단계: 서류|done, 1차 면접|now\n다음: 1차 면접 12.11 14:00\n"}
        for rel, meta in posts.items():
            (tmp / rel).mkdir(parents=True)
            (tmp / rel / "00_공고원문.md").write_text(f"---\n{meta}---\n원문\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            assert main(["--root", str(tmp)]) == 0
        made = tmp / "_보드" / "공채일정.ics"
        assert validate(made.read_bytes()) == 2, buf.getvalue()
        lines = unfold(made.read_bytes().decode("utf-8"))
        assert "DTSTART;TZID=Asia/Seoul:20991215T235900" in lines and "SUMMARY:1차 면접 · 마바테크 IT 기획" in lines
        with contextlib.redirect_stdout(io.StringIO()):
            assert main(["--root", str(tmp / "없는 폴더")]) == 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("selftest ok")


def from_root(root, now):
    """board_sync.py로 작업 폴더를 읽어 (보드, 문제 목록)을 돌려준다."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import board_sync
    board, _, issues = board_sync.sync(Path(root), now, title="공채 일정")
    return board, issues


def main(argv=None):
    ap = argparse.ArgumentParser(description="지원 보드의 마감과 전형 일정을 .ics로 내보낸다")
    ap.add_argument("board", nargs="?", help="board_data.json")
    ap.add_argument("--root", help="작업 폴더(예: 채용). 주면 board_sync.py로 회사 폴더를 바로 읽는다")
    ap.add_argument("-o", "--out", help="출력 .ics(--root면 기본 <작업 폴더>/_보드/공채일정.ics)")
    ap.add_argument("--year", type=int, help="next 메모의 MM.DD에 붙일 연도")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        return 0
    if a.board and a.root:
        ap.error("board_data.json과 --root 가운데 하나만 줍니다")
    if not a.root and (not a.board or not a.out):
        ap.error("board_data.json과 -o 출력 파일, 또는 --root가 필요합니다")
    now_kst = dt.datetime.now(KST)
    issues = []
    try:
        if a.root:
            board, issues = from_root(a.root, now_kst.replace(tzinfo=None))
        else:
            board = json.loads(Path(a.board).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        print("보드를 읽지 못했습니다:", err)
        return 1
    out = Path(a.out) if a.out else Path(a.root) / "_보드" / "공채일정.ics"
    data, rep = build(board, dt.datetime.now(dt.timezone.utc), now_kst.date(), a.year)
    n = validate(data)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"ok {out} 일정 {n}건 (마감 {rep['due']}, 전형 {rep['step']}) · 상시라 건너뜀 {rep['skip']}")
    for name, label, date in rep["rolled"]:
        print(f"내년으로 봄: {name} · {label} {date:%Y.%m.%d}")
    if rep["unread"]:
        print(f"못 읽은 메모 {len(rep['unread'])}건")
        for name, text in rep["unread"]:
            print(f"- {name}: 「{text}」")
    bad = sum(1 for lv, _, _ in issues if lv != "참고")
    if bad:
        print(f"공고 메타에 오류나 경고 {bad}건이 있습니다. board_sync.py --check로 봅니다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
