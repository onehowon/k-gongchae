#!/usr/bin/env python3
"""문체 검사. 읽는 사람이 문장을 다시 읽게 만드는 패턴을 찾는다.

규칙 (오류)
  화살표    →, ->, ⇒, => 로 문장을 잇는다. 「그래서」, 「~해서」로 풀어 쓴다.
  등호      문장 속 「=」. 「~은 ~이다」로 풀어 쓴다.
  번역투    ~를 통해, ~에 대해, ~하는 것이 필요하다, ~되어지다, ~에 의해.
  메모체    문장을 「~함」, 「~임」, 「~됨」, 「~있음」으로 끝낸다. 자기소개서는 「~했습니다」처럼 끝까지 쓴다.
규칙 (경고)
  명사쌓기  조사 없이 붙은 명사가 4개 넘게 이어진다(어림 판단). 「의」, 「을」로 풀거나 문장을 나눈다.
  AI상투어  혁신적인, 시너지, 극대화, 원활한 같은 말. 무엇을 했는지 구체적으로 바꾼다.
  번역투    ~가지고 있다, ~에 있어서. 「책을 가지고 있다」, 「집에 있어서」처럼 바른 문장도 걸려서 경고로만 센다.

읽는 파일: .md .txt(그대로), .html .htm(태그를 지우고). 마크다운의 코드 블록(```)과 `인라인 코드`,
제목 줄(#)과 표 줄(|)은 보지 않는다. 자기소개서 파일의 제목 줄은 회사가 쓴 문항이기 때문이다.
답 코드 블록: 자기소개서 답 본문을 코드 블록에 넣는 형식이 있어서, 파일 이름에 「자소서」가 들어 있거나
--fenced를 주면 이름 없는 코드 블록(```)과 ```text, ```plain 블록 안의 글도 검사한다.
```python처럼 언어 이름이 붙은 코드 블록은 이때도 보지 않는다.

출력: 파일:줄:규칙:발췌. 끝에 건수를 적는다.

사용
  python3 -I style_lint.py <파일...> [--strict] [--skip 번역투,메모체] [--noun-run 4] [--fenced]
  python3 -I style_lint.py --selftest

종료 코드: 0 깨끗함, 1 오류 발견(경고는 --strict일 때만 1), 2 입력 오류.
"""
import argparse
import html
import os
import re
import sys

ERROR_RULES = ("화살표", "등호", "번역투", "메모체")
FENCE_RE = re.compile(r"\s*(`{3,}|~{3,})(.*)$")
ANSWER_TAGS = ("", "text", "plain", "plaintext", "txt")   # 답 본문으로 보는 코드 블록 이름
ANSWER_FILE = "자소서"                                     # 파일 이름에 이 말이 있으면 답 코드 블록을 검사한다
WARN_RULES = ("명사쌓기", "AI상투어")

ARROW_RE = re.compile(r"→|⟶|➔|➜|➡|⇒|->|=>")
EQ_RE = re.compile(r"(?<![=!<>])[=＝](?![=>])")
URL_RE = re.compile(r"(?:https?://|www\.)[^\s)>\]」]+")
# (정규식, 고치는 방향, 경고로만 셀지)
TRANSLATIONESE = [
    (re.compile(r"에\s*있어서?(?=[\s,.]|$)"), "「~에서」나 「~할 때」로", True),
    (re.compile(r"[을를]\s*통(?:해|하여|한)"), "「~로」나 「~해서」로", False),
    (re.compile(r"에\s*대(?:해|하여)"), "「~을」로 바꾸거나 뺀다", False),
    (re.compile(r"(?:하|되)는\s*것이\s*(?:필요|중요)(?:하|합|했|하였)"), "「~해야 한다」로", False),
    (re.compile(r"(?:되어|보여|쓰여)(?:지|져|진|짐|졌)"), "「되다」, 「보이다」로(이중 피동)", False),
    (re.compile(r"(?:가지고|갖고)\s*있"), "「~이 있다」로", True),
    (re.compile(r"에\s*의(?:해|하여|한)"), "「누가 ~했다」처럼 능동문으로", False),
]
FILLERS = ["혁신적", "시너지", "극대화", "원활한", "원활하게", "원활히", "획기적", "패러다임", "새로운 지평",
           "초석", "발판을 마련", "밑거름", "선도하", "한 단계 도약", "도약하", "가치를 창출", "가치 창출",
           "끊임없이", "끊임없는", "무한한", "열정과 끈기", "최선을 다하겠", "이바지하겠", "중요성을 깨달",
           "소중함을 깨달", "값진 경험", "소중한 경험", "큰 자산", "인사이트", "임팩트", "다각도로"]
FILLER_RES = [(re.compile(r"\s*".join(re.escape(p) for p in f.split())), f) for f in FILLERS]

MEMO_END = ("함", "임", "됨", "있음", "없음", "했음", "였음", "않음", "같음", "됐음")
MEMO_NOUNS = {"포함", "성함", "보관함", "수신함", "발신함", "편지함", "사서함", "투표함", "모금함", "우체함",
              "모임", "책임", "담임", "주임", "소임", "신임", "일임", "사임", "해임", "연임", "재임", "취임",
              "퇴임", "부임", "후임", "전임", "선임", "가임", "피임", "직함", "함", "임", "됨"}
MEMO_RE = re.compile(r"(?<![가-힣])([가-힣]+)(?=\s*(?:[.!?,;:)\]」』]|$))")

# 명사쌓기 어림 판단에 쓰는 끝말.
# 둘 이상 글자로 된 끝말로 끝나면 조사나 어미가 붙은 말로 본다.
LONG_ENDINGS = ("에서", "에게", "으로", "까지", "부터", "보다", "처럼", "마다", "조차", "밖에", "이나", "이라",
                "하고", "하며", "하여", "해서", "하는", "하던", "했다", "한다", "된다", "되는", "되어", "됐다",
                "있는", "없는", "있다", "없다", "이다", "이며", "이고", "였다", "같은", "같다", "적인", "적으로",
                "어서", "아서", "워서", "려서", "져서", "쳐서", "내서", "라서", "여서", "와서", "돼서", "하지",
                "되지", "않는", "않고", "니다", "습니", "었다", "았다", "했고", "였고", "하게", "되게")
# 한 글자 끝말 가운데 조사나 어미로만 쓰이는 것.
HARD_ENDINGS = set("는를에께며던될된히야죠네까씩록듯랑엔엘겠줘봐써꿔둬져쳐켜혀겨돼워놔춰뤄눠렸였았었했됐왔갔셨")
# 조사나 어미의 끝 글자이면서 명사의 끝 글자이기도 한 것. 이 글자로 끝나는 낱말은 COMMON_NOUNS에 있을 때만 명사로 본다.
# 「작은」, 「주고」, 「하면」, 「보여」, 「칸과」 같은 말을 명사로 잘못 세지 않기 위해서다.
SOFT_ENDINGS = set("은을이가의와과도만로다요고면게니나기한할인운진린른난간여해내어아려지준본단온춘든긴친둔쓴큰")
COMMON_NOUNS = set("""
차이 길이 높이 나이 놀이 넓이 깊이 크기 마을 바다 가게
단가 평가 원가 대가 주가 국가 작가 휴가 증가 추가 정가 물가 부가 고가 저가 전문가 사업가
회의 문의 정의 동의 합의 논의 강의 건의 의의 협의 질의 결의 제의 주의
효과 결과 성과 학과 통과 초과 부과 경과 일과
속도 정도 제도 지도 빈도 태도 강도 각도 온도 의도 용도 시도 진도 한도 밀도 농도
정확도 만족도 완성도 인지도 신뢰도 중요도 숙련도 난이도 복잡도 선호도 이해도 집중도 활용도 참여도 기여도
불만 미만 경로 통로 진로 회로 판로 활로
수요 필요 주요 개요 중요 광고 재고 보고 참고 최고 창고 원고 경고 신고
측면 화면 장면 전면 이면 표면 국면 대면 비대면
대기 동기 시기 주기 경기 기기 용기 인기 일기 전기 초기 후기 공기 분기 위기 계기 연기
기한 권한 제한 무제한 역할
확인 승인 원인 요인 개인 법인 타인 본인 지인 직장인 외국인 일반인
행운 기운 추진 승진 경영진 연구진 개발진 의료진 실무진 운영진 임원진 제작진
재난 비난 고난 시간 공간 기간 중간 순간 연간 주간 민간 인간 월간 야간 구간 장기간 단기간
참여 기여 부여 대여 급여 잔여 이해 피해 손해 방해 견해 재해 침해 오해 저해
안내 국내 사내 이내 연내 시내 실내 교내 원내
단어 언어 영어 국어 용어 자아 유아 배려 고려 우려 염려 장려 격려
유지 의지 지지 인지 부지 잡지 표지 용지 토지 금지 방지 공지 통지 고지 숙지 감지 취지 요지
페이지 홈페이지 메시지 이미지 마일리지
기준 수준 표준 기본 자본 견본 원본 사본 일본 판단 수단 집단 계단 결단 진단 중단 차단 기온
""".split())
NOT_NOUNS = {"없이", "같이", "다시", "모두", "직접", "매일", "매주", "매달", "매번", "먼저", "바로", "이미",
             "계속", "함께", "따로", "아직", "가장", "서로", "더욱", "특히", "또한", "그리고", "그래서", "하지만",
             "그러나", "또는", "이후", "이전", "당시", "처음", "우선", "실제로", "오히려", "결국", "이번", "지난",
             "다음", "어느", "모든", "여러", "새로", "새로운", "약간", "조금", "많이", "자주", "항상", "이렇게",
             "그렇게", "어떻게", "왜냐하면", "그런데", "아니라", "때문에", "가운데", "대신", "아래", "하나",
             "정도", "사이", "이상", "이하", "미만", "동안", "지금", "이제", "오늘", "내일", "어제", "각각",
             "전부", "일부", "대부분", "누구", "무엇", "어디", "언제", "얼마"}
CASE_PARTICLES = ("에서", "으로", "을", "를", "은", "는", "의", "에", "와", "과", "이", "가", "로", "도")
BREAK_CHARS = re.compile(r"[·,/()「」『』\[\]{}:;|—–\"'“”‘’<>~]")


def is_bare_noun(w):
    if not re.fullmatch(r"[가-힣]{2,}", w) or w in NOT_NOUNS:
        return False
    if w in COMMON_NOUNS or w.endswith(("주의", "페이지")):
        return True
    if w.endswith(LONG_ENDINGS):
        return False
    last = w[-1]
    return last not in HARD_ENDINGS and last not in SOFT_ENDINGS


def noun_plus_particle(w):
    """「분류를」처럼 명사에 조사가 붙은 말이면 True. 덩어리의 마지막 명사로 센다."""
    if not re.fullmatch(r"[가-힣]{3,}", w):
        return False
    for p in CASE_PARTICLES:
        if w.endswith(p):
            stem = w[:-len(p)]
            return len(stem) >= 2 and not stem.endswith(("하", "되", "있", "없", "했", "됐", "였", "같", "않")) \
                and is_bare_noun(stem)
    return False


def noun_runs(line, min_run):
    """[(시작 낱말 위치 근사, 덩어리 글)]"""
    tokens = BREAK_CHARS.sub(" | ", line).split()
    out, run = [], []

    def flush(extra=None):
        n = len(run) + (1 if extra else 0)
        if n >= min_run:
            out.append(" ".join(run + ([extra] if extra else [])))

    for t in tokens + ["|"]:
        end_break = bool(re.search(r"[.!?。]$", t))
        w = t.strip(".!?。")
        if w == "|" or not w:
            flush()
            run = []
            continue
        if is_bare_noun(w):
            run.append(w)
            if end_break:
                flush()
                run = []
            continue
        flush(w if run and noun_plus_particle(w) else None)
        run = []
    return out


def fence_open(line):
    """코드 블록을 여는 줄이면 (표시, 이름), 아니면 None. 이름은 ```text의 text처럼 소문자로."""
    m = FENCE_RE.match(line)
    if not m or (m.group(1)[0] == "`" and "`" in m.group(2)):
        return None
    info = m.group(2).split()
    return m.group(1), (info[0].lower() if info else "")


def fence_close(line, mark):
    s = line.strip()
    return len(s) >= len(mark) and set(s) == {mark[0]}


def visible_lines(path, raw, fenced=False):
    """검사할 줄 목록 [(줄 번호, 글)]. 코드와 제목, 표는 뺀다. fenced면 답 코드 블록 안은 본다."""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    blank = lambda m: re.sub(r"[^\n]", " ", m.group(0))
    low = path.lower()
    if low.endswith((".html", ".htm")):
        raw = re.sub(r"<!--.*?-->", blank, raw, flags=re.S)
        raw = re.sub(r"<(script|style|pre|code)\b[^>]*>.*?</\1\s*>", blank, raw, flags=re.S | re.I)
        raw = re.sub(r"<[^>]*>", blank, raw)
        return [(i, html.unescape(l)) for i, l in enumerate(raw.split("\n"), 1)]
    raw = re.sub(r"<!--.*?-->", blank, raw, flags=re.S)
    out, fence, answer = [], None, False
    for i, line in enumerate(raw.split("\n"), 1):
        if fence:
            if fence_close(line, fence):
                fence = None
            elif answer:
                out.append((i, line))     # 붙여 넣을 답 그대로. 「`」도 글자로 본다
            continue
        opened = fence_open(line)
        if opened:
            fence, answer = opened[0], fenced and opened[1] in ANSWER_TAGS
            continue
        s = line.strip()
        if s.startswith("#") or s.startswith("|"):
            continue
        out.append((i, re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), line)))
    return out


def excerpt(line, s, e, pad=14):
    a, b = max(0, s - pad), min(len(line), e + pad)
    return ("…" if a else "") + line[a:b].strip() + ("…" if b < len(line) else "")


def check_line(line, min_run=4):
    """[(규칙, 발췌, 경고인지)]"""
    if not re.search(r"[가-힣]", line):
        return []
    out = []
    for m in ARROW_RE.finditer(line):
        out.append(("화살표", excerpt(line, m.start(), m.end()), False))
    urls = [u.span() for u in URL_RE.finditer(line)]  # 주소 속 「=」(쿼리 문자열)은 문장이 아니다
    for m in EQ_RE.finditer(line):
        if any(a <= m.start() < b for a, b in urls):
            continue
        out.append(("등호", excerpt(line, m.start(), m.end()), False))
    for rx, fix, weak in TRANSLATIONESE:
        for m in rx.finditer(line):
            out.append(("번역투", "「%s」, %s: %s" % (m.group(0), fix, excerpt(line, m.start(), m.end())), weak))
    for m in MEMO_RE.finditer(line):
        w = m.group(1)
        if w in MEMO_NOUNS or not w.endswith(MEMO_END) or len(w) < 2:
            continue
        out.append(("메모체", excerpt(line, m.start(), m.end()), False))
    for run in noun_runs(line, min_run):
        out.append(("명사쌓기", run, True))
    for rx, word in FILLER_RES:
        for m in rx.finditer(line):
            out.append(("AI상투어", "「%s」: %s" % (word, excerpt(line, m.start(), m.end())), True))
    return out


def lint_file(path, min_run=4, skip=(), fenced=False):
    """fenced가 아니어도 파일 이름에 「자소서」가 있으면 답 코드 블록을 검사한다."""
    with open(path, "rb") as f:
        data = f.read()
    try:
        raw = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raw = data.decode("cp949")
    fenced = fenced or ANSWER_FILE in os.path.basename(path)
    found = []
    for n, line in visible_lines(path, raw, fenced):
        for rule, ex, warn in check_line(line, min_run):
            if rule not in skip:
                found.append((n, rule, ex, warn))
    return found


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="자기소개서와 문서의 읽기 어려운 문체를 찾는다.")
    ap.add_argument("files", nargs="*", help=".md .txt .html 파일")
    ap.add_argument("--strict", action="store_true", help="경고(명사쌓기, AI상투어)도 실패로 센다")
    ap.add_argument("--skip", default="", help="끌 규칙 이름, 쉼표로 구분(예: 번역투,메모체)")
    ap.add_argument("--noun-run", type=int, default=4, help="명사쌓기로 볼 최소 개수(기본 4)")
    ap.add_argument("--fenced", action="store_true",
                    help="이름 없는 코드 블록과 ```text, ```plain 안의 글도 검사한다(파일 이름에 「자소서」가 있으면 저절로)")
    ap.add_argument("--selftest", action="store_true", help="내장 시험을 돌린다")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
        print("selftest 통과")
        return 0
    if not a.files:
        ap.error("검사할 파일을 주세요")
    skip = {s.strip() for s in a.skip.split(",") if s.strip()}
    unknown = skip - set(ERROR_RULES + WARN_RULES)
    if unknown:
        ap.error("모르는 규칙: %s (쓸 수 있는 이름: %s)" % (", ".join(sorted(unknown)), ", ".join(ERROR_RULES + WARN_RULES)))
    n_err = n_warn = 0
    for path in a.files:
        try:
            found = lint_file(path, a.noun_run, skip, a.fenced)
        except (OSError, UnicodeDecodeError) as e:
            print("%s: 읽지 못했습니다 (%s)" % (path, e), file=sys.stderr)
            return 2
        for n, rule, ex, warn in found:
            if warn:
                n_warn += 1
                print("%s:%d:%s(경고):%s" % (path, n, rule, ex))
            else:
                n_err += 1
                print("%s:%d:%s:%s" % (path, n, rule, ex))
    if n_err or n_warn:
        print("오류 %d건, 경고 %d건. 코드나 인용처럼 일부러 쓴 곳이면 그대로 둡니다" % (n_err, n_warn))
    else:
        print("깨끗합니다")
    return 1 if (n_err or (a.strict and n_warn)) else 0


def selftest():
    def rules(line, min_run=4):
        return [r for r, _, _ in check_line(line, min_run)]

    def levels(line):
        return [(r, "경고" if w else "오류") for r, _, w in check_line(line)]

    # 화살표, 등호
    assert rules("반론을 듣고 → 받아들였다") == ["화살표"]
    assert rules("문의가 줄었다 -> 좋았다") == ["화살표"]
    assert rules("가설 ⇒ 검증") == ["화살표"]
    assert rules("결과 = 성공이었다") == ["등호"]
    assert rules("공고 주소는 https://example.com/jobs?id=3&page=1 입니다") == []
    assert rules("조건은 a == b 입니다") == []
    assert rules("x >= 3 일 때 멈춥니다") == []
    assert rules("no korean -> here") == []
    # 번역투
    assert rules("업무에 있어서 중요한 점을 배웠습니다") == ["번역투"]
    assert rules("설문을 통해 확인했습니다") == ["번역투"]
    assert rules("고객 불편에 대해 정리했습니다") == ["번역투"]
    assert rules("먼저 확인하는 것이 필요합니다") == ["번역투"]
    assert rules("결과가 공유되어졌습니다") == ["번역투"]
    assert rules("변화가 보여졌습니다") == ["번역투"]
    assert rules("꼼꼼함을 가지고 있습니다") == ["번역투"]
    assert rules("팀장에 의해 결정됐습니다") == ["번역투"]
    # 「가지고 있다」, 「에 있어서」는 바른 문장도 걸려서 경고로만 센다
    assert levels("꼼꼼함을 가지고 있습니다") == [("번역투", "경고")]
    assert levels("업무에 있어서 중요한 점") == [("번역투", "경고")]
    assert levels("설문을 통해 확인했습니다") == [("번역투", "오류")]
    assert rules("규정에 의하면 그렇습니다") == []
    assert rules("두 시트를 통합했습니다") == []
    # 메모체
    assert rules("집계 시트를 만듦. 결과를 공유함.") == ["메모체"]
    assert rules("- 지점 실적을 한곳에 모음, 매주 확인함") == ["메모체"]
    assert rules("운영 중임") == ["메모체"]
    assert rules("변경 사항이 반영됨") == ["메모체"]
    assert rules("문제가 없음.") == ["메모체"]
    assert rules("세금은 포함.") == []
    assert rules("동아리 모임") == []
    assert rules("제가 맡은 책임") == []
    assert rules("함께 만들었습니다.") == []
    assert rules("팀장님께 보고했습니다.") == []
    # 명사쌓기
    assert rules("고객 문의 유형 분류 자동화를 맡았습니다") == ["명사쌓기"]
    assert rules("주간 실적 보고서 양식을 바꿨습니다") == ["명사쌓기"]   # 셋 + 조사 붙은 넷째
    assert rules("주간 실적 보고서를 바꿨습니다") == []
    assert rules("고객이 남긴 문의를 유형별로 나눴습니다") == []
    assert rules("회의 결과 속도 광고") == ["명사쌓기"]   # 두 글자 명사는 끝 글자가 조사 같아도 명사로 본다
    assert rules("고객의 문의를, 유형과 분류로 나눴다") == []
    assert rules("고객 문의 유형 분류", min_run=5) == []
    assert "명사쌓기" not in rules("매일 아침 먼저 직접 확인했습니다")
    assert rules("요금 단가 관리 기획을 맡았습니다") == ["명사쌓기"]
    assert rules("신규 고객 만족도 조사 결과를 정리했습니다") == ["명사쌓기"]
    for ok in ("결과를 작은 표로 보여 주고 사용자가 바꿀 수 있게 한다",
               "문단마다 쓸 은행 칸과 장부 항목을 적는다",
               "글자를 쥐어짜지 말고 예시나 문장 하나를 덜어 낸다",
               "접수 완료 화면, 메일, 마이페이지 상태 가운데 하나로 확인했다",
               "실패 같지 않은 실패를 고른다",
               "지금 갖춘 것을 경험 하나로 보여 준다"):
        assert "명사쌓기" not in rules(ok), ok
    # AI 상투어
    assert rules("혁신적인 시너지를 극대화하겠습니다") == ["AI상투어", "AI상투어", "AI상투어"]
    assert rules("일정을 원활하게 맞췄습니다") == ["AI상투어"]
    assert rules("값진  경험이었습니다") == ["AI상투어"]
    # 파일: 코드 블록, 인라인 코드, 제목, 표, HTML
    import os
    import tempfile
    d = tempfile.mkdtemp(prefix="style_lint_")
    p = os.path.join(d, "a.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write("# 문항: 고객 문의 유형 분류 자동화 경험\n"
                "| 항목 | 값 = 3 |\n"
                "```\nA -> B\n결과 = 좋음\n```\n"
                "`a -> b` 는 코드라 넘어갑니다.\n"
                "설문을 통해 확인했습니다.\n"
                "<!-- 메모 -> 지울 것 -->\n")
    got = lint_file(p)
    assert got == [(8, "번역투", got[0][2], False)], got
    assert lint_file(p, skip={"번역투"}) == []
    # 답 코드 블록: 파일 이름에 「자소서」가 있거나 --fenced면 본다. 언어 이름이 붙은 블록은 늘 건너뛴다
    essay = ("## 1. 지원 동기\n> 제한 700자\n\n```\n설문을 통해 확인했습니다.\n```\n\n"
             "```text\n결과 = 성공이었다\n```\n~~~plain\n가설 ⇒ 검증\n```\n~~~\n"
             "```python\nx = a -> b  # 설문을 통해\n```\n그 뒤 문단은 `코드 -> 글`로 둡니다.\n")
    p4, p5 = os.path.join(d, "03_자소서.md"), os.path.join(d, "notes.md")
    for path in (p4, p5):
        with open(path, "w", encoding="utf-8") as f:
            f.write(essay)
    want = [(5, "번역투"), (9, "등호"), (12, "화살표")]
    assert [(n, r) for n, r, _, _ in lint_file(p4)] == want, lint_file(p4)
    assert lint_file(p5) == []
    assert [(n, r) for n, r, _, _ in lint_file(p5, fenced=True)] == want
    assert fence_open("```Text 메모") == ("```", "text") and fence_open("```a```") is None
    assert fence_close("````", "```") and not fence_close("``", "```")
    p2 = os.path.join(d, "b.html")
    with open(p2, "w", encoding="utf-8") as f:
        f.write("<html><head><style>a{b:c}</style><script>if(a=>b){}</script></head>\n"
                "<body><p class=\"x\">문의가 줄었다 &rarr; 좋았다</p>\n<pre>x = 1</pre></body></html>\n")
    got = lint_file(p2)
    assert [(n, r) for n, r, _, _ in got] == [(2, "화살표")], got
    import contextlib
    import io
    p3 = os.path.join(d, "c.txt")
    with open(p3, "w", encoding="utf-8") as f:
        f.write("시너지를 냈습니다.\n그 역량을 가지고 있습니다.\n")   # 경고만 있으면 0
    with contextlib.redirect_stdout(io.StringIO()):
        assert main([p]) == 1
        assert main([p3]) == 0
        assert main([p3, "--strict"]) == 1
        assert main([p, "--skip", "번역투"]) == 0
        assert main([p5]) == 0 and main([p5, "--fenced"]) == 1 and main([p4]) == 1
    with contextlib.redirect_stderr(io.StringIO()):
        assert main([os.path.join(d, "없음.md")]) == 2


if __name__ == "__main__":
    sys.exit(main())
