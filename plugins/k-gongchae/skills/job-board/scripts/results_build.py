#!/usr/bin/env python3
"""시즌 결과 대시보드 생성기. 지원한 공고마다 결과를 남기고, 조건을 눌러 다시 집계하는 HTML 한 장을 만든다.

사용
  python3 -I results_build.py <results.json> <출력.html>
  python3 -I results_build.py --selftest

results.json은 board_sync.py --results가 회사 폴더의 공고 메타로 만든다.
- title, asof("MM.DD"), subtitle: 머리말
- apps: 지원 하나에 한 줄
  co · title · t(트랙) · kind(고용형태) · sent("MM.DD", est=true면 제출일 대신 마감일)
  · res(최종 합격 | 진행 중 | 미통보 | 포기·불참 | 탈락) · stage(표에 보일 단계)
  · doc(서류 결과: 합격 | 탈락 | 대기) · iv(면접 단계까지 갔는지)
  서류 결과가 대기면 res는 미통보여야 한다. 면접 뒤 연락이 없는 지원은 doc 합격, res 미통보로 둔다.
- contests: 집계에서 뺀 채용 연계 대회(co · title · stage)
- notes: 페이지 아래에 붙일 집계 기준 설명(문장 목록)

빠진 칸: co, title, sent, res, doc가 없거나 값이 틀리면 줄마다 알리고 멈춘다. 탈락이면 stage도 있어야 한다.
t, kind는 「미정」, stage는 res, iv와 est는 false를 넣는다.

종료 코드: 0 만듦 · 1 입력 오류
"""
import argparse
import html
import json
import re
import sys
from pathlib import Path

e = html.escape
RES = ("최종 합격", "진행 중", "미통보", "포기·불참", "탈락")
DOC = ("합격", "탈락", "대기")


def load_css():
    return (Path(__file__).resolve().parent / "board_style.css").read_text(encoding="utf-8")


def check(D):
    """(정리한 데이터, 알림 목록). 고칠 것이 있으면 ValueError에 줄마다 담는다."""
    if not isinstance(D, dict) or not isinstance(D.get("apps"), list):
        raise ValueError("apps 목록이 없습니다. board_sync.py --results로 만든 파일인지 봅니다")
    errs, notes, apps = [], [], []
    for i, r in enumerate(D["apps"]):
        if not isinstance(r, dict):
            errs.append(f"apps {i + 1}번째 줄이 객체({{...}})가 아닙니다")
            continue
        label = " ".join(str(r[k]) for k in ("co", "title") if r.get(k))
        where = f"apps {i + 1}번째 줄" + (f"({label})" if label else "")
        r = dict(r)
        for k in ("co", "title", "sent", "res", "doc"):
            if not str(r.get(k) or "").strip():
                errs.append(f"{where}: {k} 칸이 없습니다")
        res, doc, sent = r.get("res"), r.get("doc"), str(r.get("sent") or "")
        if res and res not in RES:
            errs.append(f"{where}: res 값이 틀렸습니다: 「{res}」. {', '.join(RES)} 가운데 하나를 씁니다")
        if doc and doc not in DOC:
            errs.append(f"{where}: doc 값이 틀렸습니다: 「{doc}」. 합격, 탈락, 대기 가운데 하나를 씁니다")
        if doc == "대기" and res in RES and res != "미통보":
            errs.append(f"{where}: 서류 결과가 대기(doc 대기)인데 res가 「{res}」입니다. 서류 결과를 모르면 res는 미통보입니다")
        if sent and not re.fullmatch(r"\d{2}\.\d{2}", sent):
            errs.append(f"{where}: sent는 「MM.DD」로 씁니다: 「{sent}」")
        if res == "탈락" and not str(r.get("stage") or "").strip():
            errs.append(f"{where}: 탈락인데 stage 칸이 없습니다. 떨어진 단계(서류, 인적성, 1차 면접)를 씁니다")
        for k in ("t", "kind"):
            if not str(r.get(k) or "").strip():
                notes.append(f"{where}: {k} 칸이 없어 기본값을 넣었습니다: 「미정」")
                r[k] = "미정"
        r["stage"] = str(r.get("stage") or "").strip() or str(res or "")
        r["iv"], r["est"] = bool(r.get("iv")), bool(r.get("est"))
        apps.append(r)
    contests = D.get("contests") or []
    if not isinstance(contests, list) or not all(isinstance(c, dict) for c in contests):
        errs.append("contests는 {co, title, stage} 객체의 목록이어야 합니다")
        contests = []
    notes_in = D.get("notes") or []
    if not isinstance(notes_in, list):
        errs.append("notes는 문장 목록이어야 합니다")
        notes_in = []
    if errs:
        raise ValueError("\n".join(errs))
    out = dict(D, apps=apps, notes=[str(n) for n in notes_in],
               contests=[{k: str(c.get(k) or "") for k in ("co", "title", "stage")} for c in contests])
    return out, notes


def render(D, css):
    """D는 check를 거친 데이터다."""
    apps = sorted(D["apps"], key=lambda r: r["sent"], reverse=True)
    live = [r for r in apps if r["res"] == "진행 중"]
    live_html = "".join(f'<li><b>{e(r["co"])}</b> {e(r["title"])} · {e(r["stage"])}</li>' for r in live)
    contests = D["contests"]
    notes = [e(n) for n in D["notes"]]
    if any(r.get("est") for r in apps):
        notes.append("<b>*</b> 표시는 제출일 기록이 없어 마감일로 넣은 날짜입니다.")
    if contests:
        notes.append("채용 연계 대회 %d건은 집계에서 뺐습니다. " % len(contests)
                     + ", ".join(f'{e(c["co"])} {e(c["title"])}({e(c["stage"])})' for c in contests))
    notes_html = "".join(f"<p>{n}</p>" for n in notes)
    data = json.dumps(dict(D, apps=apps), ensure_ascii=False).replace("</", "<\\/")

    page = """<!doctype html>
<meta charset="utf-8">
<title>%%TITLE%%</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Gowun+Batang:wght@400;700&family=IBM+Plex+Sans+KR:wght@300;400;500;600&family=IBM+Plex+Mono:wght@400;500;600&display=swap">
<style>
%%CSS%%
.wrap{padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px));gap:36px}
.sm{color:var(--ink-3);font-size:12px}
.fset{display:flex;flex-direction:column;gap:10px}
.fset .filters .lab{min-width:72px}
.panels{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:12px}
.panel{background:var(--surface);border:1px solid var(--line);border-radius:3px;padding:16px;display:flex;flex-direction:column;gap:11px;min-width:0}
.panel h3{font-family:"Gowun Batang",serif;font-size:15px;font-weight:700;margin:0 0 2px;letter-spacing:-.01em}
.row{display:grid;grid-template-columns:88px minmax(0,1fr) 92px;align-items:center;gap:10px;font-size:13px}
.row .lb{color:var(--ink-2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.row .tr{height:12px;background:var(--surface-2);display:flex;gap:2px}
.row .seg{height:100%;background:var(--line-2)}
.row .seg.p{background:var(--accent)}
.row .seg:last-child{border-radius:0 4px 4px 0}
.row .vl{font-family:"IBM Plex Mono",monospace;font-variant-numeric:tabular-nums;text-align:right;color:var(--ink);font-size:12.5px;white-space:nowrap}
.row .vl small{color:var(--ink-3);font-size:11px}
.row.zero .lb,.row.zero .vl{color:var(--ink-3)}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:12px;color:var(--ink-2)}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px;background:var(--line-2)}
.legend i.p{background:var(--accent)}
.flow .st.acc{color:var(--accent);background:var(--accent-soft);border-color:color-mix(in srgb,var(--accent) 34%,transparent)}
.res .flow{margin-top:0}
td.kind{font-size:12px;color:var(--ink-3);white-space:nowrap}
.date sup{color:var(--soon);font-size:10px;margin-left:1px}
tr.empty td{text-align:center;color:var(--ink-3);padding:28px 16px}
.box ul{padding-left:18px}
</style>
<div class="wrap">
<header class="mast">
  <div class="stamp">%%ASOF%% 기준 · 최종 집계</div>
  <h1>%%TITLE%%</h1>
  <p class="sub">%%SUB%% 지원서 <b>%%N%%건</b>의 결과입니다. 아래 조건을 누르면 모든 숫자가 그 조건으로 다시 집계됩니다.</p>
</header>
%%LIVE%%
<div class="fset" id="filters">
  <div class="filters" data-g="t"><span class="lab">트랙</span></div>
  <div class="filters" data-g="kind"><span class="lab">고용형태</span></div>
  <div class="filters" data-g="m"><span class="lab">지원 월</span></div>
  <div class="filters" data-g="doc"><span class="lab">서류 결과</span></div>
</div>
<section>
  <div class="stats" id="stats"></div>
  <div class="funnel" id="funnel" role="img"></div>
</section>
<section>
  <h2>나눠 보기 <span class="n" id="bn"></span></h2>
  <div class="legend"><span><i class="p"></i>서류 합격</span><span><i></i>그 밖의 지원</span><span class="sm">오른쪽 숫자는 서류 합격 / 지원, 그리고 서류 합격률</span></div>
  <div class="panels">
    <div class="panel"><h3>트랙별</h3><div id="p-t"></div></div>
    <div class="panel"><h3>고용형태별</h3><div id="p-kind"></div></div>
    <div class="panel"><h3>지원 월별</h3><div id="p-m"></div></div>
    <div class="panel"><h3>어디서 끝났나</h3><div id="p-end"></div></div>
  </div>
</section>
<section>
  <h2>공고별 결과 <span class="n" id="tn"></span></h2>
  <div class="scroll"><table><thead><tr><th>지원</th><th>회사</th><th>공고</th><th>트랙 · 형태</th><th>결과</th></tr></thead>
  <tbody id="rows"></tbody></table></div>
</section>
<div class="note">
  <p>서류 합격률은 결과가 나온 지원만 분모로 셉니다. 결과를 받지 못한 지원은 빠집니다.</p>
  <p>면접 진출에는 면접 초대를 받은 건을 모두 넣었습니다.</p>
  %%NOTES%%
</div>
</div>
<script type="application/json" id="data">%%DATA%%</script>
<script>
(function(){
  var D=JSON.parse(document.getElementById('data').textContent), A=D.apps;
  function byCount(g){var c={};A.forEach(function(r){c[r[g]]=(c[r[g]]||0)+1;});return Object.keys(c).sort(function(a,b){return c[b]-c[a];});}
  var MS=A.map(function(r){return r.sent.slice(0,2);}).filter(function(v,i,s){return s.indexOf(v)===i;}).sort();
  var ORDER={t:byCount('t'),kind:byCount('kind'),m:MS,doc:['합격','탈락','대기']};
  var NAME={m:{},doc:{'대기':'미통보'}}; MS.forEach(function(m){NAME.m[m]=(+m)+'월';});
  var ENDS=['서류 탈락','검사·과제 탈락','면접 탈락','포기·불참','미통보','진행 중','최종 합격'];
  var F={t:'all',kind:'all',m:'all',doc:'all'};
  function nm(g,v){return (NAME[g]&&NAME[g][v])||v;}
  function key(r,g){return g==='m'?r.sent.slice(0,2):r[g];}
  function esc(s){return String(s).replace(/[&<>"]/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  function pct(a,b){return b?(a/b*100).toFixed(1)+'%':'-';}
  function end(r){
    if(r.res!=='탈락')return r.res;
    if(r.stage.indexOf('서류')===0)return '서류 탈락';
    return r.stage.indexOf('면접')>=0?'면접 탈락':'검사·과제 탈락';
  }
  function sum(L){
    var s={n:L.length,pass:0,done:0,iv:0,fin:0};
    L.forEach(function(r){if(r.doc==='합격')s.pass++;if(r.doc!=='대기')s.done++;if(r.iv)s.iv++;if(r.res==='최종 합격')s.fin++;});
    return s;
  }
  // 조건 칩
  document.querySelectorAll('#filters .filters').forEach(function(box){
    var g=box.dataset.g;
    ['all'].concat(ORDER[g]).forEach(function(v){
      var b=document.createElement('button');b.className='chip';b.type='button';b.dataset.v=v;
      b.textContent=v==='all'?'전체':nm(g,v);b.setAttribute('aria-pressed',v==='all');
      b.addEventListener('click',function(){F[g]=v;box.querySelectorAll('.chip').forEach(function(x){x.setAttribute('aria-pressed',x===b);});render();});
      box.appendChild(b);
    });
  });
  // 표 행은 한 번만 만든다
  var tb=document.getElementById('rows');
  A.forEach(function(r,i){
    var cls=r.res==='최종 합격'?'done':r.res==='진행 중'?'now':r.doc==='합격'?'acc':'';
    var lab=r.res==='탈락'?r.stage+'에서 탈락':r.stage;
    var tr=document.createElement('tr');tr.dataset.i=i;
    tr.innerHTML='<td class="date"><b>'+esc(r.sent)+'</b>'+(r.est?'<sup title="제출일 기록이 없어 마감일로 넣었습니다">*</sup>':'')+'</td>'+
      '<td class="co">'+esc(r.co)+'</td><td class="title">'+esc(r.title)+'</td>'+
      '<td class="kind">'+esc(nm('t',r.t))+'<br>'+esc(r.kind)+'</td>'+
      '<td class="res"><div class="flow"><span class="st '+cls+'">'+esc(lab)+'</span></div></td>';
    tb.appendChild(tr);
  });
  var empty=document.createElement('tr');empty.className='empty';empty.innerHTML='<td colspan="5">이 조건에 맞는 지원이 없습니다.</td>';tb.appendChild(empty);

  function bars(el,rows,max){
    el.innerHTML=rows.map(function(x){
      var w=max?x.n/max*100:0, pw=x.n?x.pass/x.n*w:0;
      var segs=(x.pass?'<div class="seg p" style="width:'+pw.toFixed(2)+'%"></div>':'')+(x.n-x.pass?'<div class="seg" style="width:'+(x.pass?'calc('+(w-pw).toFixed(2)+'% - 2px)':(w-pw).toFixed(2)+'%')+'"></div>':'');
      return '<div class="row'+(x.n?'':' zero')+'" title="'+esc(x.lb)+': 지원 '+x.n+'건, 서류 합격 '+x.pass+'건, 서류 합격률 '+pct(x.pass,x.done)+'">'+
        '<span class="lb">'+esc(x.lb)+'</span><div class="tr">'+segs+'</div>'+
        '<span class="vl">'+x.pass+'<small>/'+x.n+' · '+pct(x.pass,x.done)+'</small></span></div>';
    }).join('');
  }
  function render(){
    var L=A.filter(function(r){for(var g in F){if(F[g]!=='all'&&key(r,g)!==F[g])return false;}return true;});
    var s=sum(L);
    document.getElementById('stats').innerHTML=[['',s.n,'총 지원'],['acc',s.pass,'서류 합격'],['acc',pct(s.pass,s.done),'서류 합격률'],['',s.iv,'면접 진출'],['ok',s.fin,'최종 합격']]
      .map(function(x){return '<div class="stat '+x[0]+'"><div class="v">'+x[1]+'</div><div class="l">'+x[2]+'</div></div>';}).join('');
    var fn=document.getElementById('funnel');
    fn.setAttribute('aria-label','지원 '+s.n+'건 중 서류 합격 '+s.pass+'건, 면접 진출 '+s.iv+'건, 최종 합격 '+s.fin+'건');
    fn.innerHTML=[['지원',s.n,''],['서류 합격',s.pass,' key'],['면접 진출',s.iv,''],['최종 합격',s.fin,'']].map(function(x){
      return '<div class="fn'+x[2]+'"><span class="lb">'+x[0]+'</span><div class="tr"><div class="br" style="width:'+(s.n?x[1]/s.n*100:0).toFixed(1)+'%"></div></div><span class="vl">'+x[1]+'</span></div>';
    }).join('');
    ['t','kind','m'].forEach(function(g){
      var rows=ORDER[g].map(function(v){var c=sum(L.filter(function(r){return key(r,g)===v;}));c.lb=nm(g,v);return c;});
      bars(document.getElementById('p-'+g),rows,Math.max.apply(null,rows.map(function(x){return x.n;})));
    });
    var ends=ENDS.map(function(v){var c=L.filter(function(r){return end(r)===v;}),k=sum(c);k.lb=v;return k;});
    var em=Math.max.apply(null,ends.map(function(x){return x.n;}));
    document.getElementById('p-end').innerHTML=ends.map(function(x){
      return '<div class="row'+(x.n?'':' zero')+'" title="'+esc(x.lb)+' '+x.n+'건"><span class="lb">'+esc(x.lb)+'</span><div class="tr">'+
        (x.n?'<div class="seg'+(x.lb==='최종 합격'?' p':'')+'" style="width:'+(x.n/em*100).toFixed(2)+'%"></div>':'')+'</div><span class="vl">'+x.n+'<small>건</small></span></div>';
    }).join('');
    var on={};L.forEach(function(r){on[A.indexOf(r)]=1;});
    tb.querySelectorAll('tr[data-i]').forEach(function(tr){tr.classList.toggle('hide',!on[tr.dataset.i]);});
    empty.classList.toggle('hide',L.length>0);
    document.getElementById('tn').textContent=L.length+'건 · 최근 지원 순';
    document.getElementById('bn').textContent=L.length+'건 기준';
  }
  render();
})();
</script>
"""
    return (page.replace("%%CSS%%", css).replace("%%TITLE%%", e(D.get("title") or "지원 결과"))
            .replace("%%ASOF%%", e(D.get("asof") or "")).replace("%%SUB%%", e(D.get("subtitle") or ""))
            .replace("%%N%%", str(len(apps)))
            .replace("%%LIVE%%", f'<div class="box info"><h4>아직 진행 중</h4><ul>{live_html}</ul></div>' if live else "")
            .replace("%%NOTES%%", notes_html).replace("%%DATA%%", data))


def main(argv=None):
    ap = argparse.ArgumentParser(description="results.json으로 시즌 결과 대시보드 HTML을 만든다")
    ap.add_argument("results", nargs="?", help="results.json")
    ap.add_argument("out", nargs="?", help="출력 .html")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest ok")
        return 0
    if not a.results or not a.out:
        ap.error("results.json과 출력 .html 경로가 필요합니다")
    try:
        D, notes = check(json.loads(Path(a.results).read_text(encoding="utf-8")))
    except OSError as err:
        print("결과 파일을 읽지 못했습니다:", err, file=sys.stderr)
        return 1
    except ValueError as err:   # JSON 문법 오류와 빠지거나 틀린 칸
        print(f"결과 대시보드를 만들지 못했습니다. {a.results}에서 고칠 것:\n{err}", file=sys.stderr)
        return 1
    for n in notes:
        print("알림:", n)
    Path(a.out).write_text(render(D, load_css()), encoding="utf-8")
    live = sum(1 for r in D["apps"] if r["res"] == "진행 중")
    print("ok", a.out, len(D["apps"]), "apps,", live, "live")
    return 0


def selftest():
    import contextlib
    import io
    import tempfile

    css = load_css()
    example = Path(__file__).resolve().parent.parent / "assets" / "results.example.json"
    D, notes = check(json.loads(example.read_text(encoding="utf-8")))
    assert notes == [] and len(D["apps"]) == 8
    page = render(D, css)
    assert "<b>8건</b>" in page and "아직 진행 중" in page and "채용 연계 대회 1건" in page and "<b>*</b>" in page
    assert '"co": "사아은행"' in page

    # 면접 뒤 연락이 없는 지원(doc 합격, res 미통보)은 받는다
    ok = {"apps": [{"co": "가나전자", "title": "상품기획", "sent": "11.02", "res": "미통보", "doc": "합격", "iv": True}]}
    D, notes = check(ok)
    assert D["apps"][0]["stage"] == "미통보" and D["apps"][0]["t"] == "미정" and len(notes) == 2

    # 틀린 입력은 줄마다 알린다(assert로 멈추지 않는다)
    bad = {"apps": [{"co": "가나전자", "title": "상품기획", "sent": "11.02", "res": "합격", "doc": "합격"},
                    {"co": "다라소프트", "title": "서비스기획", "sent": "2026-11-02", "res": "탈락", "doc": "탈락"},
                    {"co": "마바테크", "title": "IT 기획", "sent": "10.01", "res": "진행 중", "doc": "대기"},
                    {"title": "빈 회사", "res": "미통보", "doc": "대기"},
                    "줄"]}
    try:
        check(bad)
    except ValueError as err:
        msg = str(err)
    else:
        raise AssertionError("오류가 나야 합니다")
    for piece in ("apps 1번째 줄(가나전자 상품기획): res 값이 틀렸습니다: 「합격」",
                  "apps 2번째 줄(다라소프트 서비스기획): sent는 「MM.DD」로 씁니다",
                  "apps 2번째 줄(다라소프트 서비스기획): 탈락인데 stage 칸이 없습니다",
                  "apps 3번째 줄(마바테크 IT 기획): 서류 결과가 대기(doc 대기)인데 res가 「진행 중」입니다",
                  "apps 4번째 줄(빈 회사): co 칸이 없습니다", "apps 4번째 줄(빈 회사): sent 칸이 없습니다",
                  "apps 5번째 줄이 객체"):
        assert piece in msg, (piece, msg)
    for bad in ({}, {"apps": "x"}, {"apps": [], "contests": "x"}):
        try:
            check(bad)
        except ValueError:
            continue
        raise AssertionError(f"오류가 나야 합니다: {bad}")

    import shutil
    d = Path(tempfile.mkdtemp(prefix="results_build_"))
    try:
        good, broken, out = d / "good.json", d / "bad.json", d / "out.html"
        good.write_text(json.dumps(ok, ensure_ascii=False), encoding="utf-8")
        broken.write_text(json.dumps({"apps": [{"co": "가나전자"}]}, ensure_ascii=False), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as se:
            assert main([str(good), str(out)]) == 0
            assert main([str(broken), str(out)]) == 1
            (d / "syntax.json").write_text("{", encoding="utf-8")
            assert main([str(d / "syntax.json"), str(out)]) == 1
        assert "고칠 것" in se.getvalue() and "상품기획" in out.read_text(encoding="utf-8")
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
