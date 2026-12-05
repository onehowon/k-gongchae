#!/usr/bin/env python3
"""지원 보드 생성기. board_data.json 하나로 HTML 한 장을 만든다.

사용
  python3 -I board_build.py <board_data.json> <출력.html>
  python3 -I board_build.py --selftest

board_data.json은 board_sync.py가 회사 폴더의 공고 메타로 만든다. 손으로 고치지 않는다.
- title:   보드 제목(없으면 「공채 보드」)
- todo:    써야 할 공고. co · title · due("YYYY-MM-DD HH:MM", "YYYY-MM-DD", "상시") · prep(준비 상태) · href · t(트랙)
           · apply(지원하는 곳 주소, 선택) · qual(「확인 필요 (이유)」, 선택. 공고 이름 아래에 보인다)
- pending: 제출한 공고. co · title · sent("MM.DD") · next(짧은 메모) · href · apply · t · flow("단계|done/now/todo/out,...")
- failed:  끝난 공고. co · title · stage(어디서 끝났는지) · when("MM.DD", 선택)
  stage에 「불참」, 「포기」, 「미통보」가 들어가면 「에서 탈락」을 붙이지 않는다.
  stage에 「예선」이 들어가면 서류 전형이 없는 대회로 보고 서류 통계에서 뺀다.
  「서류 단계 포기」, 「서류 결과 미통보」처럼 서류 결과 없이 끝난 지원도 서류 통계에서 뺀다.
  「1차 면접 불참」처럼 서류 다음 단계에서 끝났으면 서류 합격으로 센다.

빠진 칸
  co가 없거나 todo에 due가 없으면 오류로 멈춘다(어느 줄인지 알린다).
  prep은 「시작 전」, flow는 「서류|now」, stage는 「서류」를 넣고 무엇을 넣었는지 알린다.

종료 코드: 0 만듦 · 1 입력 오류
"""
import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path

e = html.escape
WD = "월화수목금토일"
STEP_STATES = ("done", "now", "todo", "out")
QUIT = re.compile(r"\s*(?:결과\s*)?(?:미통보|포기·불참|포기|불참)$")
DEFAULTS = {"todo": {"prep": "시작 전"}, "pending": {"flow": "서류|now"}, "failed": {"stage": "서류"}}
REQUIRED = {"todo": ("co", "due"), "pending": ("co",), "failed": ("co",)}


def load_css():
    return (Path(__file__).resolve().parent / "board_style.css").read_text(encoding="utf-8")


def parse_due(due):
    """(날짜, 시각 글). 「상시」면 (None, ""). 읽지 못하면 ValueError."""
    if due == "상시":
        return None, ""
    day, _, tm = due.partition(" ")
    try:
        return dt.date.fromisoformat(day), tm
    except ValueError:
        raise ValueError(f"due를 읽지 못했습니다: {due!r}. 「YYYY-MM-DD HH:MM」, 「YYYY-MM-DD」, 「상시」 가운데 하나로 고칩니다")


def clean_flow(flow):
    """단계마다 「이름|상태」 꼴로 맞춘다. 상태가 없거나 모르는 값이면 todo로 둔다."""
    out = []
    for seg in str(flow).split(","):
        name, _, st = seg.partition("|")
        name, st = name.strip(), st.strip().lower()
        if name:
            out.append(f"{name}|{st if st in STEP_STATES else 'todo'}")
    return ",".join(out) or DEFAULTS["pending"]["flow"]


def normalize(D):
    """(정리한 보드, 알림 목록). 빠진 칸은 기본값으로 채운다. 채울 수 없는 칸이 빠졌으면 ValueError."""
    if not isinstance(D, dict):
        raise ValueError("board_data.json의 맨 바깥이 객체({...})가 아닙니다")
    out = {"title": D.get("title") or "공채 보드"}
    notes, errors = [], []
    for key in ("todo", "pending", "failed"):
        rows = D.get(key) or []
        if not isinstance(rows, list):
            errors.append(f"{key} 칸이 목록([...])이 아닙니다")
            continue
        fixed = []
        for i, r in enumerate(rows):
            if not isinstance(r, dict):
                errors.append(f"{key} {i + 1}번째 줄이 객체({{...}})가 아닙니다")
                continue
            r = {k: ("" if v is None else v) for k, v in r.items()}
            label = " ".join(str(r[k]) for k in ("co", "title") if r.get(k))
            name = f"{key} {i + 1}번째 줄" + (f"({label})" if label else "")
            for k in REQUIRED[key]:
                if not str(r.get(k, "")).strip():
                    errors.append(f"{name}: {k} 칸이 없습니다")
            r.setdefault("title", "")
            for k, v in DEFAULTS[key].items():
                if not str(r.get(k, "")).strip():
                    notes.append(f"{name}: {k} 칸이 없어 기본값을 넣었습니다: 「{v}」")
                    r[k] = v
            if key == "todo" and str(r.get("due", "")).strip():
                try:
                    parse_due(str(r["due"]).strip())
                except ValueError as err:
                    errors.append(f"{name}: {err}")
            if key == "pending":
                r["flow"] = clean_flow(r["flow"])
                r.setdefault("sent", "")
            fixed.append(r)
        out[key] = fixed
    if errors:
        raise ValueError("\n".join(errors))
    return out, notes


def fmt(d, tm=""):
    return f"{d.month:02d}.{d.day:02d} {WD[d.weekday()]}" + (f" {tm}" if tm else "")


def prep_html(p):
    cls = "done" if ("완료" in p or "완성" in p) else ("now" if "초안" in p else "")
    return f'<span class="st {cls}">{e(p)}</span>'


def go(href, label="공고 ↗"):
    return f'<a class="go" href="{e(href)}" target="_blank" rel="noopener">{label}</a>' if href else ""


def links(r):
    """원문 공고와 지원하는 곳. 지원 주소가 없으면 공고 하나만."""
    return go(r.get("href", "")) + go(r.get("apply", ""), "지원 ↗")


def segs(r):
    return [seg.split("|") for seg in r["flow"].split(",")]


def now_label(r):
    s = segs(r)
    if all(st == "done" for _, st in s):
        return "최종 합격", "done"
    cur = next((n for n, st in s if st == "now"), None)
    if cur:
        return f"{cur} 진행 중", "now"
    nxt_step = next((n for n, st in s if st == "todo"), None)
    return (f"{nxt_step} 대기", "") if nxt_step else ("진행 멈춤", "")


def fail_kind(stage):
    """contest(채용 연계 대회), none(서류 결과 없이 끝남), doc(서류 탈락), after(서류 다음 단계에서 끝남)"""
    if "예선" in stage:
        return "contest"
    head = QUIT.sub("", stage).strip()
    if head != stage and (not head or head.startswith("서류")):
        return "none"
    return "doc" if stage.startswith("서류") else "after"


def fail_label(stage):
    return stage if QUIT.search(stage) or "불참" in stage or "포기" in stage else f"{stage}에서 탈락"


def render(D, today, css):
    """(HTML, (써야 할 공고, 결과 대기, 끝난 지원) 건수). D는 normalize를 거친 보드다."""
    title = D["title"]
    todo = sorted(D["todo"], key=lambda r: (parse_due(r["due"])[0] or dt.date(2099, 1, 1)))
    pend, fail = D["pending"], D["failed"]
    tracks = list(dict.fromkeys(r["t"] for r in todo + pend if r.get("t")))

    # 스탯
    week = [r for r in todo if parse_due(r["due"])[0] and 0 <= (parse_due(r["due"])[0] - today).days <= 7]
    passing = [r for r in pend if "|done" in r["flow"]]
    stats = [("", len(todo), "써야 할 공고"), ("hot", len(week), "7일 안 마감"), ("", len(pend), "결과 대기"),
             ("ok", len(passing), "서류 통과 · 다음 전형"), ("out", len(fail), "끝난 지원")]
    stats_html = "".join(f'<div class="stat {c}"><div class="v">{v}</div><div class="l">{l}</div></div>' for c, v, l in stats)

    # 다음 마감 3건
    nxt = [r for r in todo if parse_due(r["due"])[0] and parse_due(r["due"])[0] >= today][:3]
    goals = ""
    for i, r in enumerate(nxt, 1):
        d, tm = parse_due(r["due"])
        goals += (f'<div class="goal"><div class="rank">{i:02d}{" · 다음" if i == 1 else ""}</div>'
                  f'<div class="nm">{e(r["co"])}</div><div class="jb">{e(r["title"])}</div>'
                  f'<div class="mt"><i>{fmt(d, tm)}</i> · {e(r["prep"])}</div></div>')

    # 앞으로 3주
    tl, by = "", {}
    for r in todo:
        d, tm = parse_due(r["due"])
        if d and 0 <= (d - today).days <= 21:
            by.setdefault(d, []).append((r, tm))
    for d in sorted(by):
        n = (d - today).days
        cls = " now" if n <= 1 else (" soon" if n <= 7 else "")
        items = " · ".join(f'<b>{e(r["co"])}</b> {e(r["title"])}' + (f' <span class="sm">{e(tm)}</span>' if tm else "") for r, tm in by[d])
        tl += f'<div class="tl-row{cls}"><div class="tl-d">{fmt(d)}</div><div class="tl-c">{items}</div></div>'

    # 표
    rows = ""
    for r in todo:
        d, tm = parse_due(r["due"])
        date = f"<b>{fmt(d, tm)}</b>" if d else '<b>상시</b><br><span class="sm">채용 시 마감</span>'
        qual = f'<span class="flag">자격 {e(r["qual"])}</span>' if r.get("qual") else ""
        rows += (f'<tr data-d="{d.isoformat() if d else ""}" data-t="{e(r.get("t", ""))}"><td class="date">{date}</td><td class="dd"></td>'
                 f'<td class="co">{e(r["co"])}</td><td class="title">{e(r["title"])}{qual}<div class="flow">{prep_html(r["prep"])}</div></td>'
                 f'<td class="track">{e(r.get("t", ""))}</td><td class="links">{links(r)}</td></tr>')
    prow = ""
    for r in pend:
        nx = f'<span class="sm"> · {e(r["next"])}</span>' if r.get("next") else ""
        prow += (f'<tr data-t="{e(r.get("t", ""))}" data-flow="{e(r["flow"])}"><td class="date"><b>{e(r["sent"])}</b><br><span class="sm">제출</span></td>'
                 f'<td class="co">{e(r["co"])}</td><td class="title">{e(r["title"])}{nx}</td><td class="track">{e(r.get("t", ""))}</td>'
                 f'<td class="links">{links(r)}</td></tr>')
    frow = "".join(f'<p><b>{e(r["co"])}</b> {e(r["title"])} <span class="sm">· {e(r["stage"])}</span></p>' for r in fail)

    # 지원 통계: 결과 대기 중 첫 단계가 done인 것과 서류 다음 단계에서 끝난 것을 서류 합격으로 센다.
    p_pass = [r for r in pend if segs(r)[0][1] == "done"]
    kinds = [(r, fail_kind(r["stage"])) for r in fail]
    f_after = [r for r, k in kinds if k == "after"]
    f_doc = [r for r, k in kinds if k == "doc"]
    n_contest = sum(1 for _, k in kinds if k == "contest")
    n_none = sum(1 for _, k in kinds if k == "none")
    no_doc = n_contest + n_none
    doc_pass = len(p_pass) + len(f_after)
    doc_done = doc_pass + len(f_doc)
    doc_wait = len(pend) - len(p_pass)
    interview = [r for r in p_pass if any(("면접" in n or "인터뷰" in n) and st in ("done", "now") for n, st in segs(r))]
    interview += [r for r in f_after if "면접" in r["stage"]]
    final = [r for r in pend if now_label(r)[0] == "최종 합격"]
    total = len(pend) + len(fail)
    rate = f"{doc_pass / doc_done * 100:.1f}%" if doc_done else "-"
    if doc_done + doc_wait + no_doc != total:   # 위 분류가 지원을 빠짐없이 한 번씩 셌는지
        raise RuntimeError("지원 통계 분류가 맞지 않습니다")
    sstats = [("", total, "총 지원"), ("acc", doc_pass, "서류 합격"), ("acc", rate, "서류 합격률"),
              ("", doc_wait, "서류 결과 대기"), ("ok", len(final), "최종 합격")]
    sstats_html = "".join(f'<div class="stat {c}"><div class="v">{v}</div><div class="l">{l}</div></div>' for c, v, l in sstats)
    steps = [("지원", total, ""), ("서류 결과", doc_done, ""), ("서류 합격", doc_pass, " key"),
             ("면접 진출", len(interview), ""), ("최종 합격", len(final), "")]
    funnel = "".join(f'<div class="fn{k}"><span class="lb">{l}</span>'
                     f'<div class="tr"><div class="br" style="width:{v / total * 100 if total else 0:.1f}%"></div></div>'
                     f'<span class="vl">{v}</span></div>' for l, v, k in steps)
    srow = ""
    for r in p_pass:
        lab, cls = now_label(r)
        srow += (f'<tr><td class="co">{e(r["co"])}</td><td class="title">{e(r["title"])}</td>'
                 f'<td><div class="flow"><span class="st {cls}">{e(lab)}</span></div></td></tr>')
    for r in f_after:
        srow += (f'<tr><td class="co">{e(r["co"])}</td><td class="title">{e(r["title"])}</td>'
                 f'<td><div class="flow"><span class="st out">{e(fail_label(r["stage"]))}</span></div></td></tr>')
    parts = ([f"서류 전형이 없는 대회 {n_contest}건"] if n_contest else []) + \
            ([f"서류 결과 없이 끝난 지원 {n_none}건"] if n_none else [])
    note = f'<p class="sm">{"과 ".join(parts)}은 서류 통계에서 뺐습니다.</p>' if parts else ""
    chips = "".join(f'<button class="chip" data-f="{e(t)}" aria-pressed="false">{e(t)}</button>' for t in tracks)

    page = f"""<!doctype html>
<meta charset="utf-8">
<title>{e(title)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Gowun+Batang:wght@400;700&family=IBM+Plex+Sans+KR:wght@300;400;500;600&family=IBM+Plex+Mono:wght@400;500;600&display=swap">
<style>
{css}
.wrap{{padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}}
.sm{{color:var(--ink-3);font-size:12px}}
.tblp table{{min-width:600px}}
details.log .body{{columns:2 260px;column-gap:28px}}
details.log .body p{{break-inside:avoid}}
</style>
<div class="wrap">
<header class="mast">
  <div class="stamp">{today.month:02d}.{today.day:02d} 기준</div>
  <h1>{e(title)}</h1>
  <p class="sub">써야 할 공고는 마감 빠른 순, 제출한 공고는 전형 단계와 함께 봅니다.</p>
</header>
<div class="dash">
  <div class="stats">{stats_html}</div>
  <div><div class="dhead"><h3>다음 마감</h3><span class="cnt">{len(nxt)}건</span></div><div class="goals">{goals}</div></div>
  <div><div class="dhead"><h3>앞으로 3주</h3><span class="cnt">{sum(len(v) for v in by.values())}건</span></div><div class="tl">{tl}</div></div>
</div>
<div class="filters">
  <span class="lab">트랙</span>
  <button class="chip" data-f="all" aria-pressed="true">전체</button>{chips}
</div>
<section>
  <h2>써야 할 공고 <span class="n">{len(todo)}건 · 마감 빠른 순</span></h2>
  <div class="scroll"><table class="stack"><thead><tr><th>마감</th><th>남은 날</th><th>회사</th><th>공고 · 준비</th><th>트랙</th><th>링크</th></tr></thead>
  <tbody id="rows">{rows}</tbody></table></div>
</section>
<section>
  <h2>결과 대기 <span class="n">{len(pend)}건 · 최근 제출 순</span></h2>
  <div class="scroll tblp"><table class="stack"><thead><tr><th>제출</th><th>회사</th><th>공고 · 전형</th><th>트랙</th><th>링크</th></tr></thead>
  <tbody id="prows">{prow}</tbody></table></div>
</section>
<details class="log"><summary>끝난 지원 {len(fail)}건</summary><div class="body">{frow}</div></details>
<section>
  <h2>지원 통계 <span class="n">진행 중 {len(pend)} + 끝난 지원 {len(fail)}</span></h2>
  <div class="stats">{sstats_html}</div>
  <div class="funnel" role="img" aria-label="지원 {total}건 중 서류 합격 {doc_pass}건, 면접 진출 {len(interview)}건, 최종 합격 {len(final)}건">{funnel}</div>{note}
  <div class="scroll stbl"><table><thead><tr><th>회사</th><th>서류 합격한 공고</th><th>지금</th></tr></thead>
  <tbody>{srow}</tbody></table></div>
</section>
</div>
<script>
(function(){{
  var today=new Date(); today.setHours(0,0,0,0);
  document.querySelectorAll('#rows tr').forEach(function(tr){{
    var td=tr.children[1];
    if(!tr.dataset.d){{td.innerHTML='<span class="dday">상시</span>';return;}}
    var p=tr.dataset.d.split('-'), d=new Date(+p[0],+p[1]-1,+p[2]);
    var n=Math.round((d-today)/86400000);
    var cls=n<=1?'now':n<=7?'soon':'';
    td.innerHTML='<span class="dday '+cls+'">'+(n<0?'마감':n===0?'D-DAY':'D-'+n)+'</span>';
  }});
  document.querySelectorAll('tr[data-flow]').forEach(function(tr){{
    var cell=tr.querySelector('.title'); var wrap=document.createElement('div'); wrap.className='flow';
    tr.getAttribute('data-flow').split(',').forEach(function(seg,i){{
      var b=seg.split('|');
      if(i){{var a=document.createElement('span');a.className='ar';a.textContent='\\u203A';wrap.appendChild(a);}}
      var s=document.createElement('span');s.className='st '+(b[1]||'todo');s.textContent=b[0];wrap.appendChild(s);
    }});
    cell.appendChild(wrap);
  }});
  var chips=document.querySelectorAll('.chip');
  chips.forEach(function(c){{c.addEventListener('click',function(){{
    chips.forEach(function(x){{x.setAttribute('aria-pressed',x===c);}});
    var f=c.dataset.f;
    document.querySelectorAll('#rows tr, #prows tr').forEach(function(tr){{tr.classList.toggle('hide',f!=='all'&&tr.dataset.t!==f);}});
  }});}});
}})();
</script>
"""
    return page, (len(todo), len(pend), len(fail))


def main(argv=None):
    ap = argparse.ArgumentParser(description="board_data.json으로 지원 보드 HTML을 만든다")
    ap.add_argument("board", nargs="?", help="board_data.json")
    ap.add_argument("out", nargs="?", help="출력 .html")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest ok")
        return 0
    if not a.board or not a.out:
        ap.error("board_data.json과 출력 .html 경로가 필요합니다")
    try:
        D, notes = normalize(json.loads(Path(a.board).read_text(encoding="utf-8")))
    except OSError as err:
        print("보드를 읽지 못했습니다:", err, file=sys.stderr)
        return 1
    except ValueError as err:   # JSON 문법 오류와 빠진 칸
        print(f"보드를 만들지 못했습니다. {a.board}에서 고칠 것:\n{err}", file=sys.stderr)
        return 1
    for n in notes:
        print("알림:", n)
    page, (nt, np_, nf) = render(D, dt.date.today(), load_css())
    Path(a.out).write_text(page, encoding="utf-8")
    print("ok", a.out, nt, np_, nf)
    return 0


def selftest():
    import contextlib
    import io
    import tempfile

    css = load_css()
    T = dt.date(2026, 10, 15)
    example = Path(__file__).resolve().parent.parent / "assets" / "board_data.example.json"
    D, notes = normalize(json.loads(example.read_text(encoding="utf-8")))
    assert notes == [], notes
    page, counts = render(D, T, css)
    assert counts == (3, 2, 4) and page.startswith("<!doctype html>") and "2026 하반기 공채 보드" in page
    assert "서류 전형이 없는 대회 1건은 서류 통계에서 뺐습니다." in page
    assert "면접 불참</span>" in page and "1차 면접에서 탈락" in page

    # 지원 주소와 자격 표시
    D, _ = normalize({"todo": [{"co": "가나전자", "title": "상품기획", "due": "2026-10-20", "href": "https://example.com/p",
                                "apply": "https://example.com/apply?a=1&b=2", "qual": "확인 필요 (경력 <1년> 조건)"},
                               {"co": "마바테크", "title": "IT 기획", "due": "상시"}],
                      "pending": [{"co": "사아은행", "title": "디지털", "apply": "https://example.com/apply/9"}]})
    page, _ = render(D, T, css)
    assert page.count("지원 ↗") == 2 and 'href="https://example.com/apply?a=1&amp;b=2"' in page
    assert '<span class="flag">자격 확인 필요 (경력 &lt;1년&gt; 조건)</span>' in page and page.count('class="flag"') == 1
    assert page.count('<table class="stack">') == 2 and page.count('<td class="dd"></td>') == 2

    # 빠진 칸은 기본값을 넣고 알린다(KeyError로 멈추지 않는다)
    D, notes = normalize({"todo": [{"co": "가나전자", "due": "2026-10-20"}],
                          "pending": [{"co": "사아은행", "title": "디지털 기획"}, {"co": "자차플랫폼", "flow": "서류|done,면접"}],
                          "failed": [{"co": "카타물산", "title": "경영기획"}]})
    assert D["todo"][0]["prep"] == "시작 전" and D["pending"][0]["flow"] == "서류|now"
    assert D["pending"][1]["flow"] == "서류|done,면접|todo" and D["failed"][0]["stage"] == "서류"
    assert len(notes) == 3 and all("기본값" in n for n in notes), notes
    assert "todo 1번째 줄(가나전자): prep 칸이 없어 기본값을 넣었습니다: 「시작 전」" in notes
    page, counts = render(D, T, css)
    assert counts == (1, 2, 1)

    # 채울 수 없는 칸은 어느 줄인지 알리고 멈춘다
    for bad, piece in (({"todo": [{"co": "가나전자"}]}, "todo 1번째 줄(가나전자): due 칸이 없습니다"),
                       ({"todo": [{"co": "가나전자", "due": "10월 말"}]}, "due를 읽지 못했습니다"),
                       ({"failed": [{"title": "경영기획"}]}, "failed 1번째 줄(경영기획): co 칸이 없습니다"),
                       ({"failed": [{}]}, "failed 1번째 줄: co 칸이 없습니다"),
                       ({"pending": "x"}, "pending 칸이 목록"), ([], "맨 바깥")):
        try:
            normalize(bad)
        except ValueError as err:
            assert piece in str(err), (piece, str(err))
        else:
            raise AssertionError(f"오류가 나야 합니다: {bad}")

    # 끝난 단계 나누기
    assert [fail_kind(s) for s in ("서류", "1차 면접", "면접 불참", "1차 예선", "서류 단계 포기", "서류 결과 미통보",
                                   "1차 면접 결과 미통보", "불참", "포기·불참")] == \
        ["doc", "after", "after", "contest", "none", "none", "after", "none", "none"]
    assert fail_label("인적성") == "인적성에서 탈락" and fail_label("1차 면접 결과 미통보") == "1차 면접 결과 미통보"
    D, _ = normalize({"pending": [{"co": "A", "flow": "서류|done,1차 면접|now"}, {"co": "B", "flow": "서류|now"}],
                      "failed": [{"co": "C", "stage": "서류"}, {"co": "D", "stage": "서류 결과 미통보"},
                                 {"co": "E", "stage": "1차 면접 불참"}, {"co": "F", "stage": "1차 예선"}]})
    page, _ = render(D, T, css)
    assert "서류 전형이 없는 대회 1건과 서류 결과 없이 끝난 지원 1건은 서류 통계에서 뺐습니다." in page
    assert 'aria-label="지원 6건 중 서류 합격 2건, 면접 진출 2건, 최종 합격 0건"' in page
    assert '<div class="v">66.7%</div>' in page    # 서류 합격 2 / 서류 결과 3

    # 명령줄
    import shutil
    d = Path(tempfile.mkdtemp(prefix="board_build_"))
    try:
        good, bad, out = d / "good.json", d / "bad.json", d / "out.html"
        good.write_text(json.dumps({"todo": [{"co": "가나전자", "title": "상품기획", "due": "상시"}]}, ensure_ascii=False),
                        encoding="utf-8")
        bad.write_text('{"todo": [{"co": "가나전자"}]}', encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()) as so, contextlib.redirect_stderr(io.StringIO()) as se:
            assert main([str(good), str(out)]) == 0
            assert main([str(bad), str(out)]) == 1
            assert main([str(d / "없음.json"), str(out)]) == 1
        assert "prep 칸이 없어" in so.getvalue() and "due 칸이 없습니다" in se.getvalue()
        assert "상품기획" in out.read_text(encoding="utf-8")
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
