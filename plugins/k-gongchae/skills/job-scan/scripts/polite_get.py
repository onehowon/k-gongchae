#!/usr/bin/env python3
"""채용 사이트에 예의 있게 요청 하나를 보낸다. 스캔의 모든 요청은 이 스크립트로만 보낸다.

지키는 것
- 호스트마다 robots.txt를 처음 한 번 받아 판정하고, 막힌 경로는 요청하지 않는다(robots_check.py).
- 요청은 한 번에 하나다. 상태 폴더에 잠금을 걸어 동시에 두 개가 나가지 않게 한다.
- 요청 사이에 최소 1.1초를 두고, robots.txt의 Crawl-delay가 더 길면 그것을 따른다.
- curl 기본 설정 그대로 보낸다. 헤더를 바꾸거나 쿠키를 쓰지 않고, 리다이렉트도 따라가지 않는다.
- 403, 429, Cloudflare 확인 페이지가 오면 그 호스트를 이번 스캔에서 멈춘다. 재시도하거나 우회하지 않는다.
- robots.txt 요청이 403, 429, 5xx로 끝나도 그 호스트는 건너뛴다. 그 밖의 4xx는 robots.txt가 없는 것으로 본다(RFC 9309).

사용
  python3 polite_get.py <URL> -o <저장 파일> [--state <상태 폴더>]
종료 코드: 0 받음 · 2 robots.txt가 막음 · 3 호스트가 막힘(이번 스캔에서 중단) · 4 그 밖의 실패
상태 폴더(기본 .scan_state)에는 robots.txt 사본, 막힌 호스트 목록, 요청 기록(requests.tsv)이 남는다.
"""
import argparse
import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from robots_check import check  # noqa: E402

MIN_GAP = 1.1
CF_MARKS = ("cf-chl", "challenge-platform", "Just a moment...", "Attention Required! | Cloudflare")


def curl(url, out):
    r = subprocess.run(["curl", "-s", "-m", "30", "-o", str(out), "-w", "%{http_code}\t%{redirect_url}", url],
                       capture_output=True, text=True)
    code, _, redirect = r.stdout.partition("\t")
    return code or "000", redirect


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--state", default=".scan_state")
    a = ap.parse_args()

    u = urlsplit(a.url)
    if u.scheme not in ("http", "https") or not u.hostname:
        print("BAD_URL", a.url)
        return 4
    host = u.netloc.lower()  # 포트까지 포함해야 robots.txt를 같은 서버에서 받는다
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    st = Path(a.state)
    st.mkdir(parents=True, exist_ok=True)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)  # 저장 폴더가 없으면 curl이 200을 받고도 아무것도 남기지 않는다
    meta_f, log_f = st / "hosts.json", st / "requests.tsv"

    with open(st / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        meta = json.loads(meta_f.read_text()) if meta_f.exists() else {"last": 0, "hosts": {}}
        h = meta["hosts"].setdefault(host, {})

        def wait(delay=0.0):
            gap = max(MIN_GAP, delay) - (time.time() - meta["last"])
            if gap > 0:
                time.sleep(gap)
            meta["last"] = time.time()

        def log(kind, code, note=""):
            with open(log_f, "a") as f:
                f.write(f"{time.strftime('%F %T')}\t{kind}\t{code}\t{a.url if kind == 'GET' else host}\t{note}\n")

        def save():
            meta_f.write_text(json.dumps(meta, ensure_ascii=False, indent=1))

        if h.get("blocked"):
            print("SKIP_HOST", host, h["blocked"])
            return 3
        if "robots" not in h:
            rob = st / (host.replace(":", "_") + ".robots.txt")
            wait()
            code, _ = curl(f"{u.scheme}://{host}/robots.txt", rob)
            log("ROBOTS", code)
            if code in ("403", "429") or code.startswith("5") or code == "000":
                h["blocked"] = f"robots.txt {code}"
                save()
                print("SKIP_HOST", host, h["blocked"])
                return 3
            h["robots"] = rob.read_text(errors="ignore") if code == "200" and rob.exists() else ""
            h["robots_code"] = code
        ok, why, delay = check(h["robots"], path)
        if not ok:
            log("SKIP", "robots", why)
            save()
            print("BLOCKED_BY_ROBOTS", why, path)
            return 2

        wait(delay)
        code, redirect = curl(a.url, a.out)
        body = Path(a.out).read_text(errors="ignore")[:20000] if Path(a.out).exists() else ""
        if code in ("403", "429") or (code == "503" and any(m in body for m in CF_MARKS)) or any(m in body for m in CF_MARKS[:2]):
            h["blocked"] = f"{code} on {path}"
            log("GET", code, "host stopped")
            save()
            print("STOP_HOST", host, code)
            return 3
        log("GET", code, f"redirect {redirect}" if redirect else "")
        save()
        print(code, redirect)
        return 0 if code.startswith("2") else 4


if __name__ == "__main__":
    sys.exit(main())
