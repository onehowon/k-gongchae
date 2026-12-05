#!/usr/bin/env python3
"""지원 보드 생성기. board_data.json 하나로 HTML 한 장을 만든다.

사용: python3 board_build.py <board_data.json> <출력.html>

board_data.json
- title:   보드 제목(없으면 「공채 보드」)
- todo:    써야 할 공고. co · title · due("YYYY-MM-DD HH:MM", "YYYY-MM-DD", "상시") · prep(준비 상태) · href · t(트랙)
- pending: 제출한 공고. co · title · sent("MM.DD") · next(짧은 메모) · href · t · flow("단계|done/now/todo/out,...")
- failed:  끝난 공고. co · title · stage(어디서 끝났는지) · when("MM.DD")
  stage에 「불참」이 들어가면 「에서 탈락」을 붙이지 않는다(서류 합격 뒤 면접에 가지 않은 경우).
  stage에 「예선」이 들어가면 서류 전형이 없는 대회로 보고 서류 통계에서 뺀다.
"""
import datetime as dt
import html
import json
import sys
from pathlib import Path

if len(sys.argv) != 3:
    sys.exit(__doc__)
D = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
OUT = Path(sys.argv[2])
CSS = (Path(__file__).resolve().parent / "board_style.css").read_text(encoding="utf-8")
e = html.escape
WD = "월화수목금토일"
TODAY = dt.date.today()
TITLE = D.get("title", "공채 보드")


def parse_due(due):
    if due == "상시":
        return None, ""
    day, _, tm = due.partition(" ")
    try:
        return dt.date.fromisoformat(day), tm
    except ValueError:
        sys.exit(f"due를 읽지 못했습니다: {due!r}. 「YYYY-MM-DD HH:MM」, 「YYYY-MM-DD」, 「상시」 가운데 하나로 고쳐 주세요")


def fmt(d, tm=""):
    return f"{d.month:02d}.{d.day:02d} {WD[d.weekday()]}" + (f" {tm}" if tm else "")


def prep_html(p):
    cls = "done" if ("완료" in p or "완성" in p) else ("now" if "초안" in p else "")
    return f'<span class="st {cls}">{e(p)}</span>'


def go(href, label="공고 ↗"):
    return f'<a class="go" href="{e(href)}" target="_blank" rel="noopener">{label}</a>' if href else ""


todo = sorted(D.get("todo", []), key=lambda r: (parse_due(r["due"])[0] or dt.date(2099, 1, 1)))
pend = D.get("pending", [])
fail = D.get("failed", [])
tracks = list(dict.fromkeys(r["t"] for r in todo + pend if r.get("t")))

# 스탯
week = [r for r in todo if parse_due(r["due"])[0] and 0 <= (parse_due(r["due"])[0] - TODAY).days <= 7]
passing = [r for r in pend if "|done" in r["flow"]]
stats = [("", len(todo), "써야 할 공고"), ("hot", len(week), "7일 안 마감"), ("", len(pend), "결과 대기"),
         ("ok", len(passing), "서류 통과 · 다음 전형"), ("out", len(fail), "끝난 지원")]
stats_html = "".join(f'<div class="stat {c}"><div class="v">{v}</div><div class="l">{l}</div></div>' for c, v, l in stats)

# 다음 마감 3건
nxt = [r for r in todo if parse_due(r["due"])[0] and parse_due(r["due"])[0] >= TODAY][:3]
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
    if d and 0 <= (d - TODAY).days <= 21:
        by.setdefault(d, []).append((r, tm))
for d in sorted(by):
    n = (d - TODAY).days
    cls = " now" if n <= 1 else (" soon" if n <= 7 else "")
    items = " · ".join(f'<b>{e(r["co"])}</b> {e(r["title"])}' + (f' <span class="sm">{e(tm)}</span>' if tm else "") for r, tm in by[d])
    tl += f'<div class="tl-row{cls}"><div class="tl-d">{fmt(d)}</div><div class="tl-c">{items}</div></div>'

# 표
rows = ""
for r in todo:
    d, tm = parse_due(r["due"])
    date = f"<b>{fmt(d, tm)}</b>" if d else '<b>상시</b><br><span class="sm">채용 시 마감</span>'
    rows += (f'<tr data-d="{d.isoformat() if d else ""}" data-t="{e(r.get("t", ""))}"><td class="date">{date}</td><td></td>'
             f'<td class="co">{e(r["co"])}</td><td class="title">{e(r["title"])}<div class="flow">{prep_html(r["prep"])}</div></td>'
             f'<td class="track">{e(r.get("t", ""))}</td><td>{go(r.get("href", ""))}</td></tr>')
prow = ""
for r in pend:
    nx = f'<span class="sm"> · {e(r["next"])}</span>' if r.get("next") else ""
    prow += (f'<tr data-t="{e(r.get("t", ""))}" data-flow="{e(r["flow"])}"><td class="date"><b>{e(r["sent"])}</b><br><span class="sm">제출</span></td>'
             f'<td class="co">{e(r["co"])}</td><td class="title">{e(r["title"])}{nx}</td><td class="track">{e(r.get("t", ""))}</td><td>{go(r.get("href", ""))}</td></tr>')
frow = "".join(f'<p><b>{e(r["co"])}</b> {e(r["title"])} <span class="sm">· {e(r["stage"])}</span></p>' for r in fail)


# 지원 통계: 결과 대기 중 첫 단계가 done인 것과 서류 다음 단계에서 끝난 것을 서류 합격으로 센다.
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


def fail_label(r):
    return r["stage"] if "불참" in r["stage"] else f'{r["stage"]}에서 탈락'


p_pass = [r for r in pend if segs(r)[0][1] == "done"]
f_after = [r for r in fail if not r["stage"].startswith("서류") and "예선" not in r["stage"]]
f_doc = [r for r in fail if r["stage"].startswith("서류")]
no_doc = len(fail) - len(f_after) - len(f_doc)
doc_pass = len(p_pass) + len(f_after)
doc_done = doc_pass + len(f_doc)
doc_wait = len(pend) - len(p_pass)
interview = [r for r in p_pass if any(("면접" in n or "인터뷰" in n) and st in ("done", "now") for n, st in segs(r))]
interview += [r for r in fail if "면접" in r["stage"]]
final = [r for r in pend if now_label(r)[0] == "최종 합격"]
total = len(pend) + len(fail)
rate = f"{doc_pass / doc_done * 100:.1f}%" if doc_done else "-"
assert doc_done + doc_wait + no_doc == total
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
             f'<td><div class="flow"><span class="st out">{e(fail_label(r))}</span></div></td></tr>')
note = f'<p class="sm">서류 전형이 없는 대회 {no_doc}건은 서류 통계에서 뺐습니다.</p>' if no_doc else ""
chips = "".join(f'<button class="chip" data-f="{e(t)}" aria-pressed="false">{e(t)}</button>' for t in tracks)

page = f"""<!doctype html>
<meta charset="utf-8">
<title>{e(TITLE)}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Gowun+Batang:wght@400;700&family=IBM+Plex+Sans+KR:wght@300;400;500;600&family=IBM+Plex+Mono:wght@400;500;600&display=swap">
<style>
{CSS}
.wrap{{padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}}
.sm{{color:var(--ink-3);font-size:12px}}
.tblp table{{min-width:600px}}
details.log .body{{columns:2 260px;column-gap:28px}}
details.log .body p{{break-inside:avoid}}
</style>
<div class="wrap">
<header class="mast">
  <div class="stamp">{TODAY.month:02d}.{TODAY.day:02d} 기준</div>
  <h1>{e(TITLE)}</h1>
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
  <div class="scroll"><table><thead><tr><th>마감</th><th>남은 날</th><th>회사</th><th>공고 · 준비</th><th>트랙</th><th>지원</th></tr></thead>
  <tbody id="rows">{rows}</tbody></table></div>
</section>
<section>
  <h2>결과 대기 <span class="n">{len(pend)}건 · 최근 제출 순</span></h2>
  <div class="scroll tblp"><table><thead><tr><th>제출</th><th>회사</th><th>공고 · 전형</th><th>트랙</th><th>공고</th></tr></thead>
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
OUT.write_text(page, encoding="utf-8")
print("ok", OUT, len(todo), len(pend), len(fail))
