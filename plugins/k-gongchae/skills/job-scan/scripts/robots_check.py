#!/usr/bin/env python3
"""robots.txt 판정기 (RFC 9309). 요청은 보내지 않는다.

두 가지를 정한다. polite_get.py는 이 파일의 판정을 그대로 쓴다.
1. robots.txt 요청의 응답 코드에 따라 할 일 (ROBOTS_TABLE, robots_action)
2. 받은 robots.txt에서 경로 하나가 허용되는지 (check)

경로 판정
- `User-agent: *` 그룹과 AI 에이전트 그룹(ClaudeBot 등)을 모두 본다.
  어느 한쪽이라도 막은 경로는 막힌 것으로 판정한다. 사이트가 AI 에이전트를 따로 막아 두었다면 그 뜻을 따르기 위해서다.
- 와일드카드(* · $)를 지원하고, 가장 긴 규칙이 이기며, 길이가 같으면 Allow가 이긴다.

사용:
  python3 robots_check.py <robots.txt 파일> <경로> [<경로> ...]
  python3 robots_check.py --code <응답 코드>      그 코드에서 할 일을 찍는다
  python3 robots_check.py --table                 응답 코드 표를 찍는다
  python3 robots_check.py --selftest
"""
import re
import sys
from urllib.parse import urlsplit

AI_AGENTS = ("claudebot", "claude-user", "claude-searchbot", "claude-web", "anthropic-ai")

# robots.txt 응답 코드별 처리. references/sources.md의 표와 같아야 한다.
# (코드, 할 일, 까닭)
ROBOTS_TABLE = (
    ("2xx", "parse", "내용을 읽어 경로마다 판정한다"),
    ("3xx", "redirect", "같은 호스트의 robots.txt로 가는 리다이렉트만 한 번 따라간다. 그 응답이 2xx면 읽고, "
                        "다른 호스트, robots.txt가 아닌 주소, 두 번째 리다이렉트, 2xx가 아닌 응답이면 호스트를 건너뛴다"),
    ("401, 403", "skip", "접근을 막았다. 호스트를 건너뛴다"),
    ("404, 410", "allow_all", "robots.txt가 없다. 모든 경로를 허용한다"),
    ("429, 5xx, 000", "skip", "서버가 바쁘거나 응답이 없다(000은 연결 실패나 시간 초과). 호스트를 건너뛴다"),
    ("그 밖의 코드", "skip", "뜻이 분명하지 않다. 호스트를 건너뛴다"),
)


def robots_action(code):
    """robots.txt 응답 코드에서 할 일: 'parse', 'redirect', 'allow_all', 'skip'."""
    c = str(code).strip()
    if len(c) != 3 or not c.isdigit():
        return "skip"
    if c[0] == "2":
        return "parse"
    if c[0] == "3":
        return "redirect"
    if c in ("404", "410"):
        return "allow_all"
    return "skip"


def redirect_ok(src, target):
    """robots.txt 리다이렉트를 따라가도 되는가. 같은 호스트(이름과 포트)의 robots.txt 주소일 때만이다.

    로그인 화면이나 첫 화면으로 보내는 리다이렉트를 따라가 읽으면 규칙이 하나도 없는 파일로 보여
    모든 경로가 허용된 것처럼 판정된다. 그래서 주소가 robots.txt로 끝날 때만 따라간다."""
    if not target:
        return False
    a, b = urlsplit(src), urlsplit(target)
    try:
        same_port = a.port == b.port
    except ValueError:
        return False
    return (b.scheme in ("http", "https") and bool(b.hostname) and a.hostname == b.hostname and same_port
            and b.path.endswith("/robots.txt"))


def parse(text):
    """그룹 목록을 돌려준다. 그룹마다 {'ua': [...], 'rules': [(allow, pattern)], 'delay': str|None}."""
    groups, cur, last_was_rule = [], None, True
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip().lower(), v.strip()
        if k == "user-agent":
            if last_was_rule:
                cur = {"ua": [], "rules": [], "delay": None}
                groups.append(cur)
            cur["ua"].append(v.lower())
            last_was_rule = False
        elif k in ("allow", "disallow") and cur is not None:
            if v:
                cur["rules"].append((k == "allow", v))
            last_was_rule = True
        elif k == "crawl-delay" and cur is not None:
            cur["delay"] = v
            last_was_rule = True
    return groups


def _rules_for(groups, token):
    rules, delay, found = [], None, False
    for g in groups:
        if token in g["ua"]:
            found = True
            rules += g["rules"]
            delay = g["delay"] or delay
    return found, rules, delay


def _to_re(p):
    end = p.endswith("$")
    p = p[:-1] if end else p
    return re.compile(re.escape(p).replace(r"\*", ".*") + ("$" if end else ""))


def _allowed(rules, path):
    best = None  # (길이, allow 여부, 규칙)
    for allow, pat in rules:
        if _to_re(pat).match(path):
            cand = (len(pat), allow, pat)
            if best is None or cand[:2] > best[:2]:
                best = cand
    return (True, None) if best is None or best[1] else (False, best[2])


def check(text, path):
    """(허용 여부, 막은 그룹과 규칙 또는 None, crawl-delay 초)를 돌려준다."""
    groups = parse(text)
    delays = []
    for token in ("*",) + AI_AGENTS:
        found, rules, delay = _rules_for(groups, token)
        if not found:
            continue
        if delay:
            try:
                delays.append(float(delay))
            except ValueError:
                pass
        ok, rule = _allowed(rules, path)
        if not ok:
            return False, f"{token}: Disallow {rule}", max(delays, default=0.0)
    return True, None, max(delays, default=0.0)


def table_text():
    return "\n".join(f"{c}\t{act}\t{why}" for c, act, why in ROBOTS_TABLE)


def _selftest():
    ats = "User-Agent: *\nUser-Agent: Googlebot\nAllow: /\nDisallow: /*/attachFile\nDisallow: /app*\n"
    assert not check(ats, "/app/jobnotice/list.json")[0] and check(ats, "/ko/home")[0]
    star_root = "User-agent: *\nDisallow: /\nAllow: /appsite/\nUser-agent: Googlebot\nAllow: /\n"
    assert not check(star_root, "/x")[0] and check(star_root, "/appsite/x")[0]
    ai_block = "User-agent: ClaudeBot\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    ok, why, _ = check(ai_block, "/Search/?q=a")
    assert not ok and why.startswith("claudebot"), why
    old_name = "User-agent: Claude-Web\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    assert not check(old_name, "/x")[0]
    mixed = "User-agent: *\nAllow: /User/Qstn/Index\nDisallow: /User/\n"
    assert check(mixed, "/Search")[0] and not check(mixed, "/User/x")[0] and check(mixed, "/User/Qstn/Index")[0]
    assert not check("User-agent: *\nDisallow: /a$\n", "/a")[0] and check("User-agent: *\nDisallow: /a$\n", "/ab")[0]
    assert check("User-agent: *\nCrawl-delay: 5\nDisallow:\n", "/x") == (True, None, 5.0)
    assert check("", "/anything")[0]

    # 응답 코드 표
    want = {"200": "parse", "204": "parse", "301": "redirect", "302": "redirect", "308": "redirect",
            "401": "skip", "403": "skip", "404": "allow_all", "410": "allow_all", "400": "skip", "451": "skip",
            "429": "skip", "500": "skip", "503": "skip", "000": "skip", "": "skip", "999": "skip", "abc": "skip"}
    for code, act in want.items():
        assert robots_action(code) == act, (code, robots_action(code), act)
    assert robots_action(200) == "parse"
    assert {act for _, act, _ in ROBOTS_TABLE} == {"parse", "redirect", "skip", "allow_all"}
    src = "https://jobs.example.com/robots.txt"
    assert redirect_ok(src, "https://jobs.example.com/ko/robots.txt")
    assert redirect_ok("http://jobs.example.com/robots.txt", "https://jobs.example.com/robots.txt")
    assert not redirect_ok(src, "https://www.example.com/robots.txt")        # 다른 호스트
    assert not redirect_ok(src, "https://jobs.example.com/login?next=/robots.txt")   # robots.txt가 아님
    assert not redirect_ok(src, "https://jobs.example.com:8443/robots.txt")  # 다른 포트
    assert not redirect_ok(src, "") and not redirect_ok(src, "ftp://jobs.example.com/robots.txt")
    assert redirect_ok("http://127.0.0.1:8000/robots.txt", "http://127.0.0.1:8000/real/robots.txt")
    assert not redirect_ok("http://127.0.0.1:8000/robots.txt", "http://localhost:8000/robots.txt")
    print("selftest ok")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--selftest"]:
        _selftest()
        sys.exit(0)
    if args == ["--table"]:
        print(table_text())
        sys.exit(0)
    if len(args) == 2 and args[0] == "--code":
        print(robots_action(args[1]))
        sys.exit(0)
    if len(args) < 2:
        print(__doc__)
        sys.exit(1)
    body = open(args[0], errors="ignore").read()
    for p in args[1:]:
        ok, why, delay = check(body, p)
        print("ALLOW" if ok else f"BLOCK({why})", p, f"crawl-delay={delay:g}" if delay else "")
