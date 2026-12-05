#!/usr/bin/env python3
"""출처 하나에서 시작점 뒤에 올라온 공고만 골라낸다. 출처 유형은 references/sources.md를 따른다.

두 가지로 쓴다.
- 한 번에 받는 유형(greenhouse, lever, recruiter, sitemap): polite_get.py로 받아 둔 파일을 주면 새 공고만 고른다.
  이때는 요청을 보내지 않는다.
- 쪽을 넘기는 유형(json, list, seq): 이 스크립트가 polite_get.py를 한 번에 하나씩 불러 다음 쪽이나 다음 번호를
  받고, 멈춤 규칙에 닿으면 멈춘다. 요청 규칙(robots.txt, 간격, 차단 시 중단)은 모두 polite_get.py가 지킨다.

결과는 JSON 하나로 찍는다.
  new       시작점 뒤의 새 공고
  unsure    처음 게시 시각도 번호도 비교할 수 없어 판단하지 못한 공고
  next      다음 수집 시작점. scan_state.json에 그대로 옮긴다
  stopped   멈춘 까닭. gap이 있으면 시작점까지 닿지 못해 못 본 번호 범위다
  files     받은 파일

사용
  greenhouse <jobs.json> [--since 시각] [--max-id N] [--where 칸~정규식 ...]
  lever <postings.json> [--since 시각] [--where ...]
  recruiter <list.json> --host <호스트> [--last-id N]
  sitemap <sitemap.xml> [--since 시각] [--last-id N --id-regex 정규식] [--match 정규식]
  json --url <주소> [--url ...] --items <칸> --id <칸> [--time <칸>] [--title <칸>] [--where ...]
       [--since 시각] [--last-id N] [--prev <지난 저장본> ...] [--newest-first] [--first-page 1] [--max-pages 10]
       --raw <저장 폴더> --state <상태 폴더>
  list --url <주소> --id-regex <정규식> [--last-id N] [--old-limit 1] [--first-page 1] [--max-pages 10]
       --raw <저장 폴더> --state <상태 폴더>
  seq --url <주소> --last-id N [--miss-limit 10] [--max-new 200] [--job-regex 정규식]
       --raw <저장 폴더> --state <상태 폴더>
  --selftest

- 주소의 {page}는 쪽 번호, {id}는 공고 번호 자리다. --raw는 출처마다 다른 폴더를 준다.
- 칸은 「location.name」처럼 점으로 잇는다. 중간에 목록이 있으면 원소마다 들어간다.
- --where 「칸~정규식」은 그 칸의 값에 정규식이 걸리는 공고만 남긴다(대소문자 무시). 여러 개면 모두 맞아야 한다.
- 시각은 「2026-12-05T17:20+09:00」 같은 ISO 8601이나 밀리초 숫자다. 시간대가 없으면 한국 시각으로 본다.
  비교는 모두 시간대를 맞춘 뒤에 한다.
- 시작점(--since, --last-id, --max-id, --prev)이 하나도 없으면 첫 수집이다. 시각 비교는 최근 7일을 쓴다.
종료 코드: 0 끝까지 봄 · 1 입력 파일을 읽지 못함 · 2 인자 오류 · 3 호스트가 막혀 중간에 멈춤
"""
import argparse
import datetime as dt
import html
import json
import re
import subprocess
import sys
from pathlib import Path

KST = dt.timezone(dt.timedelta(hours=9))
FIRST_SCAN_DAYS = 7
POLITE = Path(__file__).resolve().parent / "polite_get.py"
DATE_RE = re.compile(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})\.?(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?")


# ---------- 값 읽기 ----------

def to_time(v):
    """시각 값을 시간대가 붙은 datetime으로 바꾼다. 읽지 못하면 None."""
    if v is None or isinstance(v, bool) or v == "":
        return None
    if isinstance(v, dict):                       # recruiter.co.kr의 {"time": 밀리초, ...}
        return to_time(v.get("time"))
    if isinstance(v, (int, float)):
        sec = v / 1000 if abs(v) > 1e11 else v
        return dt.datetime.fromtimestamp(sec, KST)
    s = str(v).strip()
    if re.fullmatch(r"\d{10,13}", s):
        return to_time(int(s))
    s = re.sub(r"[Zz]$", "+00:00", s)
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    s = re.sub(r"(\d{2}:\d{2}:\d{2})(\.\d{1,6})\d*", lambda m: m.group(1) + m.group(2).ljust(7, "0"), s)
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        m = DATE_RE.fullmatch(s)
        if not m:
            return None
        try:
            t = dt.datetime(*(int(g) for g in m.groups(default="0")))
        except ValueError:
            return None
    return t if t.tzinfo else t.replace(tzinfo=KST)


def to_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    s = str(v).strip() if v is not None else ""
    return int(s) if re.fullmatch(r"\d+", s) else None


def _leaves(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from _leaves(v)
    elif isinstance(x, list):
        for v in x:
            yield from _leaves(v)
    elif x is not None:
        yield x


def field_values(item, path):
    """점 경로의 값을 모두 모은다. 중간에 목록이 있으면 원소마다 들어가고, 끝의 사전과 목록은 풀어서 낱값으로 준다."""
    cur = [item]
    for key in path.split("."):
        nxt = []
        for c in cur:
            for x in (c if isinstance(c, list) else [c]):
                if isinstance(x, dict) and key in x:
                    nxt.append(x[key])
        cur = nxt
    return [v for c in cur for v in _leaves(c)]


def first_value(item, path):
    if not path:
        return None
    vals = field_values(item, path)
    return vals[0] if vals else None


def items_at(data, path):
    """공고 목록이 든 칸을 꺼낸다. 칸을 비우면 응답 전체가 목록이어야 한다."""
    cur = data
    for key in (path.split(".") if path else []):
        cur = cur.get(key) if isinstance(cur, dict) else None
    return cur if isinstance(cur, list) else []


def parse_where(specs):
    out = []
    for s in specs or ():
        path, sep, rx = s.partition("~")
        if not sep or not path.strip():
            raise ValueError(f"--where는 「칸~정규식」 꼴입니다: {s}")
        out.append((path.strip(), re.compile(rx, re.I)))
    return out


def matches(item, where):
    return all(any(rx.search(str(v)) for v in field_values(item, path)) for path, rx in where)


def first_scan_since(now=None):
    return (now or dt.datetime.now(KST)) - dt.timedelta(days=FIRST_SCAN_DAYS)


def iso(t):
    """한국 시각으로 맞춘 ISO 8601 글. 상태 파일과 보고서를 같은 시간대로 읽게 한다."""
    return t.astimezone(KST).isoformat(timespec="seconds") if t else None


def kst_text(t):
    return t.astimezone(KST).strftime("%Y-%m-%d %H:%M") if t else None


# ---------- 한 번에 받는 유형 ----------

def pick_greenhouse(jobs, since=None, max_id=None, where=()):
    """처음 게시 시각(first_published)이 시작점 뒤면 새 공고다. 그 값이 없으면 id를 지난 최대 id와 비교한다.
    updated_at은 보지 않는다. 예전 공고를 조금만 고쳐도 바뀌어 다시 걸리기 때문이다."""
    since_t = to_time(since)
    res = {"new": [], "unsure": []}
    fps, ids = [], []
    for j in jobs:
        jid, fp = to_int(j.get("id")), to_time(j.get("first_published"))
        if jid is not None:
            ids.append(jid)
        if fp:
            fps.append(fp)
        if not matches(j, where):
            continue
        row = {"id": jid, "title": (j.get("title") or "").strip(), "first_published": iso(fp),
               "location": " | ".join(str(v) for v in field_values(j, "location.name")), "link": j.get("absolute_url")}
        if fp and since_t:
            is_new = fp > since_t
        elif jid is not None and max_id is not None:
            is_new = jid > int(max_id)
        else:
            res["unsure"].append(row)
            continue
        if is_new:
            res["new"].append(row)
    top = max(fps + ([since_t] if since_t else []), default=None)
    res["next"] = {"last_time": iso(top), "max_id": max(ids + ([int(max_id)] if max_id is not None else []), default=None)}
    return res


def pick_lever(posts, since=None, where=()):
    """createdAt(밀리초)이 시작점 뒤면 새 공고다."""
    since_t = to_time(since)
    res = {"new": [], "unsure": []}
    times = []
    for p in posts:
        t = to_time(p.get("createdAt"))
        if t:
            times.append(t)
        if not matches(p, where):
            continue
        row = {"id": p.get("id"), "title": (p.get("text") or "").strip(), "created": iso(t),
               "location": " | ".join(str(v) for v in field_values(p, "categories.location")), "link": p.get("hostedUrl")}
        if t and since_t:
            if t > since_t:
                res["new"].append(row)
        else:
            res["unsure"].append(row)
    top = max(times + ([since_t] if since_t else []), default=None)
    res["next"] = {"last_time": iso(top)}
    return res


def pick_recruiter(data, host, last_id=None, now=None):
    """recruiter.co.kr 목록(list.json)에서 jobnoticeSn이 지난 최대 번호보다 큰 공고. 첫 수집은 접수 시작이 최근 7일인 공고."""
    rows = data.get("list") or [] if isinstance(data, dict) else []
    cut = first_scan_since(now)
    res = {"new": [], "unsure": []}
    sns = []
    for x in rows:
        sn = to_int(x.get("jobnoticeSn"))
        if sn is None:
            continue
        sns.append(sn)
        start, end = to_time(x.get("applyStartDate")), to_time(x.get("applyEndDate"))
        row = {"id": sn, "title": (x.get("jobnoticeName") or "").strip(), "class": x.get("recruitClassName"),
               "state": x.get("receiptState"), "start": kst_text(start), "end": kst_text(end),
               "link": f"https://{host}/app/jobnotice/view?systemKindCode={x.get('systemKindCode') or 'MRS2'}&jobnoticeSn={sn}"}
        if last_id is not None:
            if sn > int(last_id):
                res["new"].append(row)
        elif start is None:
            res["unsure"].append(row)
        elif start >= cut:
            res["new"].append(row)
    # 목록은 접수 상태(접수중, 접수전, 접수마감) 순서이고 그 안에서 번호가 큰 순서다. 번호 순서가 아니므로
    # 「시작점 이하 번호가 나왔다」로 멈출 수 없다. 이 쪽에 마감 공고가 하나라도 있으면 열린 공고는 모두 이 쪽에 있다.
    pu = data.get("pageUtil") or {} if isinstance(data, dict) else {}
    more = (to_int(pu.get("lastPage")) or 1) > (to_int(pu.get("currentPage")) or 1)
    closed = any("마감" in str(x.get("receiptState") or "") for x in rows)
    res["next"] = {"last_id": max(sns + ([int(last_id)] if last_id is not None else []), default=None)}
    if more and not closed:
        why = "이 쪽이 모두 열린 공고다. --data의 currentPage를 하나 올려 다음 쪽도 받는다"
    else:
        why = "마감 공고가 나와 열린 공고는 이 쪽에 다 있다" if more else "목록 끝까지 봄"
    res["stopped"] = [{"why": why}]
    return res


def pick_sitemap(text, since=None, last_id=None, id_regex=None, match=None):
    """lastmod가 있으면 시각으로, 없으면 주소 속 번호(id_regex)를 지난 최대 번호와 비교한다."""
    since_t = to_time(since)
    id_rx = re.compile(id_regex) if id_regex else None
    res = {"new": [], "unsure": []}
    ids, mods = [], []
    for block in re.findall(r"<url>(.*?)</url>", text, re.S | re.I):
        m = re.search(r"<loc>\s*(.*?)\s*</loc>", block, re.S | re.I)
        if not m:
            continue
        loc = html.unescape(m.group(1))
        if match and not re.search(match, loc):
            continue
        lm = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block, re.S | re.I)
        t = to_time(lm.group(1)) if lm else None
        im = id_rx.search(loc) if id_rx else None
        num = to_int(im.group(1)) if im else None
        if t:
            mods.append(t)
        if num is not None:
            ids.append(num)
        row = {"id": num, "lastmod": iso(t), "link": loc}
        if t and since_t:
            is_new = t > since_t
        elif num is not None and last_id is not None:
            is_new = num > int(last_id)
        else:
            res["unsure"].append(row)
            continue
        if is_new:
            res["new"].append(row)
    res["next"] = {"last_time": iso(max(mods + ([since_t] if since_t else []), default=None)),
                   "last_id": max(ids + ([int(last_id)] if last_id is not None else []), default=None)}
    return res


# ---------- 쪽을 넘기는 유형 ----------

def make_fetch(raw, state):
    """polite_get.py를 한 번 부른다. (종료 코드, 저장 파일)을 돌려준다."""
    raw = Path(raw)

    def fetch(url, name):
        out = raw / name
        r = subprocess.run([sys.executable, "-I", str(POLITE), url, "-o", str(out), "--state", str(state)],
                           capture_output=True, text=True)
        return r.returncode, out
    return fetch


def _read(path):
    p = Path(path)
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def walk_json(fetch, urls, items_path, id_field, time_field=None, title_field=None, where=(), since=None,
              last_id=None, prev_ids=None, newest_first=False, first_page=1, max_pages=10):
    """GET JSON API를 쪽마다 받아 거른다. 쪽 번호 자리({page})가 없으면 한 번만 받는다.
    빈 쪽, 쪽 수 한도, (--newest-first일 때) 시작점보다 오래된 공고가 나온 쪽에서 멈춘다."""
    since_t = to_time(since)
    res = {"new": [], "unsure": [], "stopped": [], "files": []}
    got, ids, times, host_stop = set(), [], [], False

    def is_old(iid, t):
        if since_t and t:
            return t <= since_t
        n = to_int(iid)
        if last_id is not None and n is not None:
            return n <= int(last_id)
        if prev_ids is not None and iid is not None:
            return str(iid) in prev_ids
        return False

    for ui, tpl in enumerate(urls, 1):
        paged = "{page}" in tpl
        why, pages = "쪽 수 한도", 0
        for page in range(first_page, first_page + (max_pages if paged else 1)):
            rc, path = fetch(tpl.replace("{page}", str(page)), f"u{ui}_p{page}.json")
            res["files"].append(str(path))
            if rc != 0:
                why = "호스트가 막혀 멈춤" if rc == 3 else ("robots.txt가 막음" if rc == 2 else "받지 못함")
                host_stop = host_stop or rc == 3
                break
            pages += 1
            try:
                items = items_at(json.loads(_read(path)), items_path)
            except ValueError:
                why = "JSON이 아님"
                break
            if not items:
                why = "빈 쪽"
                break
            old_seen = False
            for it in items:
                iid, t = first_value(it, id_field), to_time(first_value(it, time_field))
                if t:
                    times.append(t)
                if to_int(iid) is not None:
                    ids.append(to_int(iid))
                old = is_old(iid, t)
                old_seen = old_seen or old
                key = str(iid) if iid is not None else json.dumps(it, sort_keys=True, ensure_ascii=False)
                if old or key in got or not matches(it, where):
                    continue
                got.add(key)
                row = {"id": iid, "time": iso(t), "title": first_value(it, title_field), "file": str(path)}
                no_start = not since_t and last_id is None and prev_ids is None
                res["unsure" if (no_start and not t) else "new"].append(row)
            if not paged:
                why = "쪽 번호 자리가 없어 한 번만 받음"
                break
            if newest_first and old_seen:
                why = "시작점보다 오래된 공고가 나옴"
                break
        res["stopped"].append({"url": tpl, "why": why, "pages": pages})
    res["next"] = {"last_time": iso(max(times + ([since_t] if since_t else []), default=None)),
                   "last_id": max(ids + ([int(last_id)] if last_id is not None else []), default=None)}
    return res, host_stop


def walk_list(fetch, url, id_regex, last_id=None, old_limit=1, first_page=1, max_pages=10):
    """최신 글이 위에 오는 목록 화면을 쪽마다 받는다. 한 쪽에서 시작점 이하 번호가 old_limit개 이상 나오면
    그 쪽까지만 보고 멈춘다. 쪽 수 한도에 먼저 닿으면 못 본 번호 범위를 gap으로 남긴다."""
    rx = re.compile(id_regex)
    res = {"new": [], "unsure": [], "files": []}
    seen, why, pages, host_stop = [], "쪽 수 한도", 0, False
    for page in range(first_page, first_page + max_pages):
        rc, path = fetch(url.replace("{page}", str(page)), f"p{page}.html")
        res["files"].append(str(path))
        if rc != 0:
            why = "호스트가 막혀 멈춤" if rc == 3 else ("robots.txt가 막음" if rc == 2 else "받지 못함")
            host_stop = rc == 3
            break
        pages += 1
        ids = []
        for g in rx.findall(_read(path)):
            n = to_int(g if isinstance(g, str) else g[0])
            if n is not None and n not in ids:
                ids.append(n)
        if not ids:
            why = "빈 쪽(번호를 찾지 못함)"
            break
        old = [n for n in ids if last_id is not None and n <= int(last_id)]
        for n in ids:
            if n not in seen and n not in old:
                res["new" if last_id is not None else "unsure"].append({"id": n, "page": page, "file": str(path)})
            if n not in seen:
                seen.append(n)
        if len(old) >= old_limit:
            why = "시작점보다 오래된 공고가 나옴"
            break
        if "{page}" not in url:
            why = "쪽 번호 자리가 없어 한 번만 받음"
            break
    stopped = {"why": why, "pages": pages}
    newer = [n for n in seen if last_id is None or n > int(last_id)]
    if why == "쪽 수 한도" and last_id is not None and newer and min(newer) > int(last_id) + 1:
        stopped["gap"] = [int(last_id) + 1, min(newer) - 1]
    res["stopped"] = [stopped]
    res["next"] = {"last_id": max(seen + ([int(last_id)] if last_id is not None else []), default=None)}
    return res, host_stop


def walk_seq(fetch, url, last_id, miss_limit=10, max_new=200, job_regex=None):
    """지난 번호 다음부터 하나씩 받는다. 2xx가 아닌 번호(404, 3xx, robots.txt가 막은 번호)를 「없는 번호」로 센다.
    공고가 아닌 글(job_regex에 안 걸리는 글)은 거르기만 하고 멈춤 판단에는 넣지 않는다.
    없는 번호가 miss_limit개 이어지거나 max_new개를 보면 멈춘다."""
    job_rx = re.compile(job_regex) if job_regex else None
    res = {"new": [], "unsure": [], "not_job": [], "missing": [], "files": []}
    n, misses, tried, why, host_stop = int(last_id), 0, 0, "", False
    found = []
    while True:
        if tried >= max_new:
            why = f"max_new {max_new}개 한도"
            break
        n += 1
        tried += 1
        rc, path = fetch(url.replace("{id}", str(n)), f"{n}.html")
        if rc == 3:
            why, host_stop = "호스트가 막혀 멈춤", True
            break
        if rc != 0:
            misses += 1
            res["missing"].append(n)
            if misses >= miss_limit:
                why = f"없는 번호 {miss_limit}개가 이어짐"
                break
            continue
        misses = 0
        found.append(n)
        res["files"].append(str(path))
        if job_rx and not job_rx.search(_read(path)):
            res["not_job"].append(n)
        else:
            res["new"].append({"id": n, "file": str(path)})
    res["stopped"] = [{"why": why, "tried": tried}]
    res["next"] = {"last_id": max(found + [int(last_id)])}
    return res, host_stop


# ---------- 실행 ----------

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig", errors="replace"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="출처 하나에서 새 공고만 골라낸다")
    sub = ap.add_subparsers(dest="type")

    def walker(p):
        p.add_argument("--raw", required=True, help="받은 파일을 둘 폴더(출처마다 따로)")
        p.add_argument("--state", required=True, help="polite_get.py 상태 폴더")
        p.add_argument("--first-page", type=int, default=1)
        p.add_argument("--max-pages", type=int, default=10)

    p = sub.add_parser("greenhouse")
    p.add_argument("file")
    p.add_argument("--since")
    p.add_argument("--max-id", type=int)
    p.add_argument("--where", action="append")
    p = sub.add_parser("lever")
    p.add_argument("file")
    p.add_argument("--since")
    p.add_argument("--where", action="append")
    p = sub.add_parser("recruiter")
    p.add_argument("file")
    p.add_argument("--host", required=True)
    p.add_argument("--last-id", type=int)
    p = sub.add_parser("sitemap")
    p.add_argument("file")
    p.add_argument("--since")
    p.add_argument("--last-id", type=int)
    p.add_argument("--id-regex")
    p.add_argument("--match")
    p = sub.add_parser("json")
    p.add_argument("--url", action="append", required=True)
    p.add_argument("--items", default="")
    p.add_argument("--id", required=True)
    p.add_argument("--time")
    p.add_argument("--title")
    p.add_argument("--where", action="append")
    p.add_argument("--since")
    p.add_argument("--last-id", type=int)
    p.add_argument("--prev", action="append", help="지난 수집 때 받은 쪽 파일. 거기 없던 번호를 새 공고로 본다")
    p.add_argument("--newest-first", action="store_true")
    walker(p)
    p = sub.add_parser("list")
    p.add_argument("--url", required=True)
    p.add_argument("--id-regex", required=True)
    p.add_argument("--last-id", type=int)
    p.add_argument("--old-limit", type=int, default=1)
    walker(p)
    p = sub.add_parser("seq")
    p.add_argument("--url", required=True)
    p.add_argument("--last-id", type=int, required=True)
    p.add_argument("--miss-limit", type=int, default=10)
    p.add_argument("--max-new", type=int, default=200)
    p.add_argument("--job-regex")
    p.add_argument("--raw", required=True)
    p.add_argument("--state", required=True)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest ok")
        return 0
    if not a.type:
        ap.print_help()
        return 2
    try:
        where = parse_where(getattr(a, "where", None))
        since = getattr(a, "since", None)
        if since and not to_time(since):
            raise ValueError(f"--since 시각을 읽지 못했습니다: {since}")
        first = not since and getattr(a, "last_id", None) is None and getattr(a, "max_id", None) is None \
            and not getattr(a, "prev", None)
        if first and a.type in ("greenhouse", "lever", "sitemap", "json"):
            since = iso(first_scan_since())
        host_stop = False
        if a.type == "greenhouse":
            res = pick_greenhouse(load_json(a.file).get("jobs", []), since, a.max_id, where)
        elif a.type == "lever":
            data = load_json(a.file)
            res = pick_lever(data if isinstance(data, list) else [], since, where)
        elif a.type == "recruiter":
            res = pick_recruiter(load_json(a.file), a.host, a.last_id)
        elif a.type == "sitemap":
            res = pick_sitemap(_read(a.file), since, a.last_id, a.id_regex, a.match)
        else:
            fetch = make_fetch(a.raw, a.state)
            if a.type == "json":
                prev = None
                if a.prev:
                    prev = {str(first_value(it, a.id)) for f in a.prev for it in items_at(load_json(f), a.items)}
                res, host_stop = walk_json(fetch, a.url, a.items, a.id, a.time, a.title, where, since, a.last_id,
                                           prev, a.newest_first, a.first_page, a.max_pages)
            elif a.type == "list":
                res, host_stop = walk_list(fetch, a.url, a.id_regex, a.last_id, a.old_limit, a.first_page, a.max_pages)
            else:
                res, host_stop = walk_seq(fetch, a.url, a.last_id, a.miss_limit, a.max_new, a.job_regex)
    except (OSError, ValueError, AttributeError, re.error) as err:
        print(f"읽지 못했습니다: {err}", file=sys.stderr)
        return 1
    if first:
        res["first_scan"] = f"시작점이 없어 첫 수집으로 봤습니다(시각 비교는 최근 {FIRST_SCAN_DAYS}일)"
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 3 if host_stop else 0


# ---------- 시험 ----------

def selftest():
    import tempfile

    # 시각: 시간대를 맞춰 비교한다
    a = to_time("2026-11-03T02:55:11-05:00")
    assert a == to_time("2026-11-03T16:55:11+09:00") == to_time("2026-11-03T07:55:11Z")
    assert to_time("2026-12-05 17:20").utcoffset() == dt.timedelta(hours=9)
    assert to_time("2026.12.05") == dt.datetime(2026, 12, 5, tzinfo=KST)
    assert to_time(1764900000000) == to_time(1764900000) == to_time("1764900000000")
    assert to_time({"time": 1764900000000}) == to_time(1764900000000)
    assert to_time("2026-11-03T02:55:11.123456789-05:00") == a.replace(microsecond=123456)
    assert to_time("2026-11-03T02:55:11+0000") and to_time("다음 주") is None and to_time(True) is None

    # greenhouse: first_published로 판단한다. updated_at만 새로운 예전 공고는 새 공고가 아니다
    since = "2026-12-05T10:00:00+09:00"
    jobs = [
        {"id": 101, "title": "예전 공고", "first_published": "2026-11-10T09:00:00-05:00",
         "updated_at": "2026-12-05T09:00:00-05:00", "location": {"name": "Seoul, South Korea"}},
        # 미국 시각 12/4 21:30은 한국 시각 12/5 11:30이라 시작점 뒤다. 글자로 비교하면 놓친다
        {"id": 102, "title": "새 공고", "first_published": "2026-12-04T21:30:00-05:00",
         "updated_at": "2026-12-04T21:30:00-05:00", "location": {"name": "Seoul, South Korea"}},
        {"id": 103, "title": "해외 근무", "first_published": "2026-12-05T08:00:00-05:00", "location": {"name": "Austin, TX"}},
        {"id": 104, "title": "게시 시각 없음, 큰 id", "location": {"name": "Korea"}},
        {"id": 99, "title": "게시 시각 없음, 작은 id", "location": {"name": "Korea"}},
    ]
    assert "2026-12-04T21:30:00-05:00" < since          # 글자 비교는 틀린 답을 낸다
    r = pick_greenhouse(jobs, since, 100, parse_where(["location.name~korea|seoul"]))
    assert [x["id"] for x in r["new"]] == [102, 104] and r["unsure"] == [], r
    assert r["next"]["max_id"] == 104 and to_time(r["next"]["last_time"]) == to_time("2026-12-05T08:00:00-05:00")
    r = pick_greenhouse(jobs, since, None)
    assert [x["id"] for x in r["new"]] == [102, 103] and [x["id"] for x in r["unsure"]] == [104, 99]
    r = pick_greenhouse(jobs[:1], "2026-12-06T00:00+09:00")
    assert to_time(r["next"]["last_time"]) == to_time("2026-12-06T00:00+09:00")   # 시작점은 뒤로 가지 않는다

    # lever
    posts = [{"id": "a", "text": "기획", "createdAt": int(to_time("2026-12-05T12:00+09:00").timestamp() * 1000),
              "categories": {"location": "Seoul"}},
             {"id": "b", "text": "옛 글", "createdAt": int(to_time("2026-12-01T12:00+09:00").timestamp() * 1000),
              "categories": {"location": "Seoul"}}]
    r = pick_lever(posts, since, parse_where(["categories.location~seoul"]))
    assert [x["id"] for x in r["new"]] == ["a"]

    # recruiter
    ms = int(to_time("2026-12-20T23:59+09:00").timestamp() * 1000)
    # 실제 목록처럼 접수 상태 순서다. 오래된 열린 공고(100010)가 새 접수전 공고(100480)보다 앞에 온다
    lst = {"pageUtil": {"currentPage": 1, "lastPage": 2},
           "list": [{"jobnoticeSn": 100500, "jobnoticeName": "새 공고", "systemKindCode": "MRS2",
                     "applyEndDate": {"time": ms}, "receiptState": "접수중"},
                    {"jobnoticeSn": 100010, "jobnoticeName": "상시 공고", "receiptState": "접수중"},
                    {"jobnoticeSn": 100480, "jobnoticeName": "접수 전 공고", "receiptState": "접수전"},
                    {"jobnoticeSn": 100400, "jobnoticeName": "지난 공고", "receiptState": "접수마감"}]}
    r = pick_recruiter(lst, "example.recruiter.co.kr", 100450)
    assert [x["id"] for x in r["new"]] == [100500, 100480] and r["new"][0]["end"] == "2026-12-20 23:59"
    assert r["new"][0]["link"].endswith("jobnoticeSn=100500") and r["next"]["last_id"] == 100500
    assert r["stopped"][0]["why"].startswith("마감 공고가 나와")
    lst["list"] = lst["list"][:3]
    assert "다음 쪽" in pick_recruiter(lst, "h", 100450)["stopped"][0]["why"]
    lst["pageUtil"]["lastPage"] = 1
    assert pick_recruiter(lst, "h", 100450)["stopped"][0]["why"] == "목록 끝까지 봄"

    # sitemap: lastmod가 없으면 번호로
    xml = ("<urlset><url><loc>https://jobs.example.com/posting/500?a=1&amp;b=2</loc></url>"
           "<url><loc>https://jobs.example.com/posting/400</loc><lastmod>2026-12-05T12:00:00+09:00</lastmod></url>"
           "<url><loc>https://jobs.example.com/about</loc></url></urlset>")
    r = pick_sitemap(xml, since, 450, r"/posting/(\d+)", r"/posting/")
    assert [x["id"] for x in r["new"]] == [500, 400] and r["new"][0]["link"].endswith("a=1&b=2")
    assert r["next"]["last_id"] == 500

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        calls = []

        def fake(pages):
            def fetch(url, name):
                calls.append(url)
                rc, body = pages.get(url, (4, ""))
                p = tmp / name
                p.write_text(body if isinstance(body, str) else json.dumps(body, ensure_ascii=False), encoding="utf-8")
                return rc, p
            return fetch

        # json: 직군 칸으로 거르고, 시각으로 새 공고를 가르고, 빈 쪽에서 멈춘다
        def job(i, group, when):
            return {"jobId": i, "group": {"name": group}, "posted": when, "title": f"공고 {i}"}
        api = "https://api.example.com/jobs?part={part}&page={page}"
        pages = {api.format(part="A", page=1): (0, {"data": {"list": [job(9, "사업기획", "2026-12-05T12:00+09:00"),
                                                                     job(8, "개발", "2026-12-05T11:00+09:00")]}}),
                 api.format(part="A", page=2): (0, {"data": {"list": [job(7, "서비스기획", "2026-12-05T10:30+09:00"),
                                                                     job(6, "서비스기획", "2026-12-04T09:00+09:00")]}}),
                 api.format(part="A", page=3): (0, {"data": {"list": []}}),
                 api.format(part="B", page=1): (0, {"data": {"list": [job(9, "사업기획", "2026-12-05T12:00+09:00")]}})}
        urls = [api.replace("{part}", "A"), api.replace("{part}", "B")]
        calls.clear()
        r, stop = walk_json(fake(pages), urls, "data.list", "jobId", "posted", "title",
                            parse_where(["group.name~기획"]), since, max_pages=5)
        assert [x["id"] for x in r["new"]] == [9, 7] and not stop, r            # 8은 거르고, 6은 시작점 전, B의 9는 중복
        assert r["stopped"][0]["why"] == "빈 쪽" and r["stopped"][1]["why"] == "받지 못함"   # B 2쪽은 404
        assert len(calls) == 3 + 2
        calls.clear()
        r, _ = walk_json(fake(pages), urls[:1], "data.list", "jobId", "posted", None, (), since, newest_first=True)
        assert [x["id"] for x in r["new"]] == [9, 8, 7] and r["stopped"][0]["why"] == "시작점보다 오래된 공고가 나옴"
        assert len(calls) == 2
        r, _ = walk_json(fake(pages), urls[:1], "data.list", "jobId", None, None, (), None, last_id=7, max_pages=2)
        assert [x["id"] for x in r["new"]] == [9, 8] and r["next"]["last_id"] == 9
        r, _ = walk_json(fake(pages), urls[:1], "data.list", "jobId", None, None, (), None, prev_ids={"9", "7"}, max_pages=2)
        assert [x["id"] for x in r["new"]] == [8, 6]
        one = "https://api.example.com/groups"
        r, _ = walk_json(fake({one: (0, [{"id": "g1"}, {"id": "g2"}])}), [one], "", "id", None, None, (), None,
                         prev_ids={"g1"})
        assert [x["id"] for x in r["new"]] == ["g2"] and r["stopped"][0]["why"].startswith("쪽 번호 자리가 없어")

        # list: 최신순 목록. 시작점 이하 번호가 나온 쪽까지만 본다
        lst_url = "https://jobs.example.com/recruit?page={page}"

        def page_html(*ids):
            return "".join(f'<a href="/posting/{i}">공고</a>' for i in ids)
        pages = {lst_url.format(page=1): (0, page_html(130, 129, 128)),
                 lst_url.format(page=2): (0, page_html(127, 126, 125)),
                 lst_url.format(page=3): (0, page_html(124, 123, 122)),
                 lst_url.format(page=4): (0, page_html(121, 120, 119))}
        calls.clear()
        r, _ = walk_list(fake(pages), lst_url, r"/posting/(\d+)", last_id=123)
        assert [x["id"] for x in r["new"]] == [130, 129, 128, 127, 126, 125, 124] and len(calls) == 3
        assert r["stopped"][0]["why"] == "시작점보다 오래된 공고가 나옴" and r["next"]["last_id"] == 130
        r, _ = walk_list(fake(pages), lst_url, r"/posting/(\d+)", last_id=100, max_pages=2)
        assert r["stopped"][0] == {"why": "쪽 수 한도", "pages": 2, "gap": [101, 124]}, r["stopped"]
        pinned = dict(pages)
        pinned[lst_url.format(page=1)] = (0, page_html(5, 130, 129, 128))         # 맨 위에 고정된 예전 글
        r, _ = walk_list(fake(pinned), lst_url, r"/posting/(\d+)", last_id=123)
        assert r["stopped"][0]["pages"] == 1                                      # 기본(1개)이면 첫 쪽에서 멈춘다
        r, _ = walk_list(fake(pinned), lst_url, r"/posting/(\d+)", last_id=123, old_limit=2)
        assert r["stopped"][0]["pages"] == 3 and 124 in [x["id"] for x in r["new"]]
        r, stop = walk_list(fake({lst_url.format(page=1): (3, "")}), lst_url, r"/posting/(\d+)", last_id=1)
        assert stop and r["stopped"][0]["why"] == "호스트가 막혀 멈춤"

        # seq: 공고가 아닌 글은 거르기만 하고, 없는 번호가 K개 이어질 때만 멈춘다
        seq_url = "https://jobs.example.com/activity/{id}"
        body = {201: "채용 공고", 202: "공모전", 203: "대외활동", 204: "공모전", 205: "공모전", 206: "교육",
                207: "공모전", 208: "채용 공고", 210: "채용 공고"}
        pages = {seq_url.format(id=i): (0, t) for i, t in body.items()}            # 209는 지운 글(404)
        calls.clear()
        r, _ = walk_seq(fake(pages), seq_url, 200, miss_limit=3, job_regex="채용")
        assert [x["id"] for x in r["new"]] == [201, 208, 210] and r["not_job"] == [202, 203, 204, 205, 206, 207]
        assert r["missing"] == [209, 211, 212, 213] and r["next"]["last_id"] == 210
        assert r["stopped"][0]["why"] == "없는 번호 3개가 이어짐" and len(calls) == 13
        r, _ = walk_seq(fake(pages), seq_url, 200, miss_limit=1, job_regex="채용")
        assert r["next"]["last_id"] == 208 and r["missing"] == [209]               # K를 바꾸면 그만큼 일찍 멈춘다
        r, _ = walk_seq(fake(pages), seq_url, 200, miss_limit=10, max_new=4)
        assert [x["id"] for x in r["new"]] == [201, 202, 203, 204] and r["stopped"][0]["why"] == "max_new 4개 한도"
        pages[seq_url.format(id=203)] = (3, "")
        r, stop = walk_seq(fake(pages), seq_url, 200)
        assert stop and r["next"]["last_id"] == 202

        # 명령줄: 받아 둔 파일로 거르기
        gh = tmp / "gh.json"
        gh.write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            assert main(["greenhouse", str(gh), "--since", since, "--max-id", "100", "--where", "location.name~Korea"]) == 0
        assert [x["id"] for x in json.loads(buf.getvalue())["new"]] == [102, 104]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            assert main(["greenhouse", str(gh), "--where", "location.name"]) == 1
            assert main(["greenhouse", str(tmp / "없음.json")]) == 1


if __name__ == "__main__":
    sys.exit(main())
