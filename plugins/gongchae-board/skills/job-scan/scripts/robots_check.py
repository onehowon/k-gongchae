#!/usr/bin/env python3
"""robots.txt 판정기 (RFC 9309). 요청은 보내지 않는다.

`User-agent: *` 그룹과 AI 에이전트 그룹(ClaudeBot 등)을 모두 본다.
어느 한쪽이라도 막은 경로는 막힌 것으로 판정한다. 사이트가 AI 에이전트를 따로 막아 두었다면 그 뜻을 따르기 위해서다.
와일드카드(* · $)를 지원하고, 가장 긴 규칙이 이기며, 길이가 같으면 Allow가 이긴다.

사용:
  python3 robots_check.py <robots.txt 파일> <경로> [<경로> ...]
  python3 robots_check.py --selftest
"""
import re
import sys

AI_AGENTS = ("claudebot", "claude-user", "claude-searchbot", "anthropic-ai")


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


def _selftest():
    ats = "User-Agent: *\nUser-Agent: Googlebot\nAllow: /\nDisallow: /*/attachFile\nDisallow: /app*\n"
    assert not check(ats, "/app/jobnotice/list.json")[0] and check(ats, "/ko/home")[0]
    star_root = "User-agent: *\nDisallow: /\nAllow: /appsite/\nUser-agent: Googlebot\nAllow: /\n"
    assert not check(star_root, "/x")[0] and check(star_root, "/appsite/x")[0]
    ai_block = "User-agent: ClaudeBot\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    ok, why, _ = check(ai_block, "/Search/?q=a")
    assert not ok and why.startswith("claudebot"), why
    mixed = "User-agent: *\nAllow: /User/Qstn/Index\nDisallow: /User/\n"
    assert check(mixed, "/Search")[0] and not check(mixed, "/User/x")[0] and check(mixed, "/User/Qstn/Index")[0]
    assert not check("User-agent: *\nDisallow: /a$\n", "/a")[0] and check("User-agent: *\nDisallow: /a$\n", "/ab")[0]
    assert check("User-agent: *\nCrawl-delay: 5\nDisallow:\n", "/x") == (True, None, 5.0)
    assert check("", "/anything")[0]
    print("selftest ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        _selftest()
        sys.exit(0)
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    body = open(sys.argv[1], errors="ignore").read()
    for p in sys.argv[2:]:
        ok, why, delay = check(body, p)
        print("ALLOW" if ok else f"BLOCK({why})", p, f"crawl-delay={delay:g}" if delay else "")
