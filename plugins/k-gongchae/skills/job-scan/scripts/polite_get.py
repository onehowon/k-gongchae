#!/usr/bin/env python3
"""채용 사이트에 예의 있게 요청 하나를 보낸다. 스캔의 모든 요청은 이 스크립트로만 보낸다.

지키는 것
- 호스트마다 robots.txt를 처음 한 번 받아 판정하고, 막힌 경로는 요청하지 않는다.
  robots.txt 응답 코드별 처리는 robots_check.py의 표(ROBOTS_TABLE)를 그대로 따른다.
- 요청은 한 번에 하나다. 상태 폴더에 잠금을 걸어 동시에 두 개가 나가지 않게 한다.
- 요청 사이에 최소 1.1초를 두고, robots.txt의 Crawl-delay가 더 길면 그것을 따른다.
- curl 기본 설정 그대로 보낸다. 헤더, 쿠키, 사용자 에이전트를 바꾸지 않고 리다이렉트도 따라가지 않는다.
  예외는 하나다. robots.txt가 같은 호스트의 robots.txt로 리다이렉트하면 한 번만 따라간다.
- --data를 주면 그 글을 form 본문으로 보낸다(POST). curl -d와 같고, 헤더는 curl이 붙이는 기본값 그대로다.
  @로 시작해도 파일로 읽지 않도록 --data-raw로 넘긴다. robots.txt 판정은 GET과 같다.
- 403, 429, Cloudflare 확인 페이지가 오면 그 호스트를 이번 스캔에서 멈춘다. 재시도하거나 우회하지 않는다.
- 보낸 요청과 건너뛴 요청을 모두 주소와 함께 requests.tsv에 남긴다.

사용
  python3 polite_get.py <URL> -o <저장 파일> [--state <상태 폴더>] [--data '<form 본문>']
  python3 polite_get.py --stats [--state <상태 폴더>]      호스트별, 결과별 요청 수
  python3 polite_get.py --selftest
종료 코드: 0 받음 · 2 robots.txt가 막음 · 3 호스트가 막힘(이번 스캔에서 중단) · 4 그 밖의 실패
상태 폴더(기본 .scan_state)에는 robots.txt 사본, 호스트별 판정(hosts.json), 요청 기록(requests.tsv)이 남는다.
requests.tsv 한 줄: 시각, 종류(ROBOTS, GET, POST, SKIP), 코드(SKIP이면 robots, host, bad_url), 주소, 메모
"""
import argparse
import collections
import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from robots_check import check, redirect_ok, robots_action  # noqa: E402

MIN_GAP = 1.1
CF_MARKS = ("cf-chl", "challenge-platform", "Just a moment...", "Attention Required! | Cloudflare")
REQUEST_KINDS = ("ROBOTS", "GET", "POST")


def curl(url, out, data=None):
    cmd = ["curl", "-s", "-m", "30", "-o", str(out), "-w", "%{http_code}\t%{redirect_url}"]
    if data is not None:
        cmd += ["--data-raw", data]
    r = subprocess.run(cmd + [url], capture_output=True, text=True)
    code, _, redirect = r.stdout.partition("\t")
    return code or "000", redirect


def _clean(s):
    return str(s).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def fetch(url, out, state=".scan_state", data=None):
    """요청 하나를 규칙대로 보낸다. (종료 코드, 화면에 찍을 줄)을 돌려준다."""
    kind = "GET" if data is None else "POST"
    st = Path(state)
    st.mkdir(parents=True, exist_ok=True)
    meta_f, log_f = st / "hosts.json", st / "requests.tsv"

    def log(k, code, target, note=""):
        with open(log_f, "a") as f:
            f.write(f"{time.strftime('%F %T')}\t{k}\t{code}\t{_clean(target)}\t{_clean(note)}\n")

    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        log("SKIP", "bad_url", url)
        return 4, f"BAD_URL {url}"
    host = u.netloc.lower()  # 포트까지 포함해야 robots.txt를 같은 서버에서 받는다
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    Path(out).parent.mkdir(parents=True, exist_ok=True)  # 저장 폴더가 없으면 curl이 200을 받고도 아무것도 남기지 않는다

    with open(st / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        meta = json.loads(meta_f.read_text()) if meta_f.exists() else {"last": 0, "hosts": {}}
        h = meta["hosts"].setdefault(host, {})

        def wait(delay=0.0):
            gap = max(MIN_GAP, delay) - (time.time() - meta["last"])
            if gap > 0:
                time.sleep(gap)
            meta["last"] = time.time()

        def save():
            meta_f.write_text(json.dumps(meta, ensure_ascii=False, indent=1))

        def skip_host(reason):
            h["blocked"] = reason
            save()
            log("SKIP", "host", url, reason)
            return 3, f"SKIP_HOST {host} {reason}"

        if h.get("blocked"):
            log("SKIP", "host", url, h["blocked"])
            return 3, f"SKIP_HOST {host} {h['blocked']}"

        if "robots" not in h:
            rob = st / (host.replace(":", "_") + ".robots.txt")
            r_url = f"{u.scheme}://{host}/robots.txt"
            rob.unlink(missing_ok=True)
            wait()
            code, redirect = curl(r_url, rob)
            log("ROBOTS", code, r_url, f"redirect {redirect}" if redirect else "")
            act = robots_action(code)
            if act == "redirect":
                if not redirect_ok(r_url, redirect):
                    h["robots_code"] = code
                    where = redirect or "주소 없음"
                    return skip_host(f"robots.txt {code}, 따라가지 않는 리다이렉트({where})")
                rob.unlink(missing_ok=True)
                wait()
                code2, redirect2 = curl(redirect, rob)
                log("ROBOTS", code2, redirect, f"redirect {redirect2}" if redirect2 else f"{code}에서 따라옴")
                code = f"{code}>{code2}"
                act = "parse" if robots_action(code2) == "parse" else "skip"
            h["robots_code"] = code
            if act == "skip":
                return skip_host(f"robots.txt {code}")
            h["robots"] = rob.read_text(errors="ignore") if act == "parse" and rob.exists() else ""

        ok, why, delay = check(h["robots"], path)
        if not ok:
            log("SKIP", "robots", url, why)
            save()
            return 2, f"BLOCKED_BY_ROBOTS {why} {path}"

        wait(delay)
        code, redirect = curl(url, out, data)
        body = Path(out).read_text(errors="ignore")[:20000] if Path(out).exists() else ""
        notes = [f"data {data}"] if data is not None else []
        if code in ("403", "429") or (code == "503" and any(m in body for m in CF_MARKS)) or any(m in body for m in CF_MARKS[:2]):
            h["blocked"] = f"{code} on {path}"
            log(kind, code, url, "; ".join(notes + ["host stopped"]))
            save()
            return 3, f"STOP_HOST {host} {code}"
        log(kind, code, url, "; ".join(notes + ([f"redirect {redirect}"] if redirect else [])))
        save()
        return (0 if code.startswith("2") else 4), f"{code} {redirect}"


def stats(state):
    """requests.tsv를 읽어 호스트별, 결과별 건수 표를 글로 돌려준다."""
    log_f = Path(state) / "requests.tsv"
    if not log_f.exists():
        return f"요청 기록이 없습니다: {log_f}"
    per_host = collections.defaultdict(collections.Counter)
    outcome = collections.Counter()
    for line in log_f.read_text(errors="replace").splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        kind, code, target = parts[1], parts[2], parts[3]
        host = urlsplit(target).netloc.lower() if "://" in target else target.lower()  # 예전 SKIP 줄은 호스트만 있다
        c = per_host[host]
        if kind in REQUEST_KINDS:
            c["요청"] += 1
            c["robots.txt" if kind == "ROBOTS" else "본문"] += 1
        elif kind == "SKIP":
            c["건너뜀"] += 1
        outcome[f"{kind} {code}"] += 1
    rows = ["호스트\t요청\trobots.txt\t본문\t건너뜀"]
    for host in sorted(per_host, key=lambda x: (-per_host[x]["요청"], x)):
        c = per_host[host]
        rows.append(f"{host}\t{c['요청']}\t{c['robots.txt']}\t{c['본문']}\t{c['건너뜀']}")
    rows += ["", "결과\t건수"] + [f"{k}\t{n}" for k, n in sorted(outcome.items())]
    req = sum(c["요청"] for c in per_host.values())
    skip = sum(c["건너뜀"] for c in per_host.values())
    rows += ["", f"합계\t요청 {req}\t건너뜀 {skip}\t호스트 {len(per_host)}"]
    return "\n".join(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="robots.txt를 지키며 요청 하나를 보낸다")
    ap.add_argument("url", nargs="?")
    ap.add_argument("-o", "--out")
    ap.add_argument("--state", default=".scan_state")
    ap.add_argument("--data", help="form 본문(POST). 예: 'pageSize=100&currentPage=1'")
    ap.add_argument("--stats", action="store_true", help="요청 기록을 호스트별, 결과별로 센다")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        _selftest()
        print("selftest ok")
        return 0
    if a.stats:
        print(stats(a.state))
        return 0
    if not a.url or not a.out:
        ap.error("URL과 -o 저장 파일이 필요합니다")
    url = a.url.strip().replace(" ", "%20")  # 공백 든 주소는 curl이 그대로 보내지 못한다
    rc, line = fetch(url, a.out, a.state, a.data)
    print(line)
    return rc


# ---------- 시험 ----------

def _selftest():
    """127.0.0.1에 시험 서버를 띄워 robots.txt 표, POST, 기록, 집계를 확인한다. 바깥으로는 요청하지 않는다."""
    import http.server
    import tempfile
    import threading

    global MIN_GAP
    MIN_GAP = 0.0
    hits = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body=b"", location=None):
            self.send_response(code)
            if location:
                self.send_header("Location", location)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            hits.append((self.server.mode, "GET", self.path))
            mode, p = self.server.mode, self.path
            if p == "/robots.txt":
                if mode == "ok":
                    return self.reply(200, b"User-agent: *\nDisallow: /private\n\nUser-agent: ClaudeBot\nDisallow: /ai\n")
                if mode in ("redir", "redir404"):
                    return self.reply(302, location=f"http://127.0.0.1:{self.server.server_port}/real/robots.txt")
                if mode == "redir_other":
                    return self.reply(302, location=f"http://localhost:{self.server.server_port}/robots.txt")
                if mode == "redir_login":
                    return self.reply(302, location="/login")
                return self.reply({"r401": 401, "r404": 404, "r503": 503}[mode])
            if p == "/real/robots.txt":
                return self.reply(200, b"User-agent: *\nDisallow: /x\n") if mode == "redir" else self.reply(404)
            if p == "/list.json":
                return self.reply(405, b"Request method 'GET' is not supported")
            if p == "/forbidden":
                return self.reply(403)
            return self.reply(200, b"<html>ok</html>")

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            form = self.rfile.read(n).decode()
            hits.append((self.server.mode, "POST", self.path, form, self.headers.get("Content-Type")))
            return self.reply(200, json.dumps({"form": form}).encode())

    servers = {}
    for mode in ("ok", "redir", "redir404", "redir_other", "redir_login", "r401", "r404", "r503"):
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        s.mode = mode
        threading.Thread(target=s.serve_forever, daemon=True).start()
        servers[mode] = s

    def url(mode, p):
        return f"http://127.0.0.1:{servers[mode].server_port}{p}"

    with tempfile.TemporaryDirectory() as tmp:
        st, out = Path(tmp) / "state", Path(tmp) / "raw" / "x"
        # robots.txt 200: 허용 경로, *가 막은 경로, AI 그룹이 막은 경로
        assert fetch(url("ok", "/page"), out, st)[0] == 0
        rc, line = fetch(url("ok", "/private/1"), out, st)
        assert rc == 2 and line.startswith("BLOCKED_BY_ROBOTS"), line
        assert fetch(url("ok", "/ai/1"), out, st)[0] == 2
        # POST: GET은 405, --data는 form 본문으로 간다. 헤더는 curl 기본값(form 형식)
        assert fetch(url("ok", "/list.json"), out, st)[0] == 4
        rc, line = fetch(url("ok", "/list.json"), out, st, data="pageSize=100&currentPage=1")
        assert rc == 0 and json.loads(out.read_text())["form"] == "pageSize=100&currentPage=1", line
        post = [x for x in hits if x[1] == "POST"]
        assert post == [("ok", "POST", "/list.json", "pageSize=100&currentPage=1", "application/x-www-form-urlencoded")]
        assert fetch(url("ok", "/private/2"), out, st, data="a=1")[0] == 2      # POST도 robots.txt를 본다
        assert fetch(url("ok", "/x"), out, st, data="@/etc/hosts")[0] == 0         # @를 파일로 읽지 않는다
        assert json.loads(out.read_text())["form"] == "@/etc/hosts"
        # 403이면 호스트를 멈추고, 그 뒤 요청은 보내지 않고 건너뛴다
        assert fetch(url("ok", "/forbidden"), out, st)[0] == 3
        before = len(hits)
        rc, line = fetch(url("ok", "/page2"), out, st)
        assert rc == 3 and line.startswith("SKIP_HOST") and len(hits) == before
        # 3xx: 같은 호스트의 robots.txt면 한 번 따라가 읽는다
        assert fetch(url("redir", "/a"), out, st)[0] == 0
        assert fetch(url("redir", "/x/1"), out, st)[0] == 2
        # 따라간 곳이 404면, 다른 호스트나 robots.txt가 아닌 곳으로 가면 건너뛴다
        for mode in ("redir404", "redir_other", "redir_login"):
            rc, line = fetch(url(mode, "/a"), out, st)
            assert rc == 3 and line.startswith("SKIP_HOST"), (mode, line)
        assert not any(x[0] == "redir_other" and x[2] != "/robots.txt" for x in hits)
        assert ("redir_login", "GET", "/login") not in hits
        # 401과 503은 건너뛰고, 404는 robots.txt가 없는 것으로 본다
        assert fetch(url("r401", "/a"), out, st)[0] == 3
        assert fetch(url("r503", "/a"), out, st)[0] == 3
        assert fetch(url("r404", "/a"), out, st)[0] == 0
        assert not any(x[0] in ("r401", "r503") and x[2] != "/robots.txt" for x in hits)
        rc, line = fetch("ftp://example.com/x", out, st)
        assert rc == 4 and line.startswith("BAD_URL")

        rows = [r.split("\t") for r in (st / "requests.tsv").read_text().splitlines()]
        assert all(len(r) == 5 for r in rows)
        skips = [r for r in rows if r[1] == "SKIP"]
        assert all("://" in r[3] for r in skips), skips                       # 건너뛴 줄에도 주소 전체
        assert any(r[2] == "robots" and r[3].endswith("/private/1") for r in skips)
        assert any(r[2] == "host" and r[3] == url("r401", "/a") for r in skips)
        assert any(r[1] == "POST" and "data pageSize=100" in r[4] for r in rows)
        hosts = json.loads((st / "hosts.json").read_text())["hosts"]
        assert hosts[f"127.0.0.1:{servers['redir'].server_port}"]["robots_code"] == "302>200"
        # 예전 기록 줄(SKIP에 호스트만)도 센다
        with open(st / "requests.tsv", "a") as f:
            f.write("2026-01-01 00:00:00\tSKIP\trobots\told.example.com\t*: Disallow /\n")
        text = stats(st)
        ok_host = f"127.0.0.1:{servers['ok'].server_port}"
        line = next(r for r in text.splitlines() if r.startswith(ok_host + "\t"))
        assert line.split("\t")[1:] == ["6", "1", "5", "4"], line
        assert "old.example.com\t0\t0\t0\t1" in text and "POST 200\t2" in text and "SKIP host\t" in text
        sent = len(hits)
        assert f"합계\t요청 {sent}\t" in text, (sent, text.splitlines()[-1])
    for s in servers.values():
        s.shutdown()


if __name__ == "__main__":
    sys.exit(main())
