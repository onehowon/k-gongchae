# 출처 유형별 수집 방법

`_공통/sources.json`의 출처마다 `type`이 있다. 유형마다 새 공고만 받는 방법이 다르다. 어떤 유형이든 요청은 `polite_get.py`로만 보내고, robots.txt가 막으면 그 출처는 건너뛴다.

robots.txt가 허용해도 사이트 이용약관이 자동 수집을 금지할 수 있다. 처음 쓰는 출처는 사용자에게 약관을 확인했는지 묻고 `sources.json`에 `"terms_checked": true`로 남긴다.

## 경로

아래 경로는 모두 작업 폴더 안의 경로다. 명령 예시는 작업 폴더가 `채용/`이고, `채용/`이 들어 있는 폴더에서 명령을 돌린다고 보고 썼다. 작업 폴더를 바꿨으면 `채용/`만 바꿔 쓴다. `<스킬 폴더>`는 job-scan의 SKILL.md가 있는 폴더다.

| 경로 | 내용 |
|---|---|
| `채용/_공통/sources.json` | 출처 목록 |
| `채용/_공통/scan_state.json` | 출처별 다음 수집 시작점 |
| `채용/_수집/신규공고_MMDD.md` | 보고서 |
| `채용/.scan_raw/MMDD/<출처>/` | 받은 파일. 출처마다 폴더를 따로 쓴다 |
| `채용/.scan_state/MMDD/` | polite_get.py의 상태 폴더. robots.txt 사본, 호스트별 판정, 요청 기록(requests.tsv) |
| `채용/.scan_bin/` | 출처별 파싱 스크립트. 다음 수집 때 다시 쓴다 |

점으로 시작하는 폴더는 보드를 만들 때 회사 폴더로 보지 않는다.

## robots.txt 응답 코드

robots.txt를 요청했을 때 온 응답 코드에 따라 아래처럼 한다. `scripts/robots_check.py`의 표와 같고, `polite_get.py`는 이 표대로만 움직인다. `python3 -I <스킬 폴더>/scripts/robots_check.py --table`로 같은 표를 볼 수 있다.

| 응답 코드 | 처리 |
|---|---|
| 2xx | 내용을 읽어 경로마다 판정한다 |
| 3xx | 같은 호스트의 robots.txt 주소로 가는 리다이렉트만 한 번 따라간다. 그 응답이 2xx일 때만 읽는다. 다른 호스트로 가거나, robots.txt가 아닌 주소로 가거나, 다시 리다이렉트하거나, 2xx가 아니면 호스트를 건너뛴다 |
| 401, 403 | 호스트를 건너뛴다 |
| 404, 410 | robots.txt가 없는 것으로 보고 모든 경로를 허용한다 |
| 429, 5xx, 000 | 호스트를 건너뛴다. 000은 연결 실패나 시간 초과다 |
| 그 밖의 코드 | 호스트를 건너뛴다 |

- 3xx를 이렇게 정한 까닭: 리다이렉트가 로그인 화면이나 첫 화면으로 가면 받은 글에 규칙이 하나도 없다. 그 글을 robots.txt로 읽으면 모든 경로가 허용된 것처럼 판정된다. 그래서 같은 호스트의 robots.txt 주소일 때만 따라가고, 나머지는 건너뛴다. 건너뛰면 그 출처를 못 볼 뿐이지만, 잘못 허용하면 사이트가 막은 경로를 보게 된다.
- 401도 403처럼 건너뛴다. 사용자가 그 호스트를 꼭 봐야 한다고 하면, 다른 공개 출처(채용 정보 사이트 등)에서 같은 공고를 찾는다.
- 경로를 판정할 때는 `User-agent: *` 그룹과 AI 에이전트 그룹(ClaudeBot, Claude-User, Claude-SearchBot, Claude-Web, anthropic-ai)을 모두 본다. 어느 한쪽이라도 막은 경로는 막힌 것이다.
- 건너뛴 호스트는 보고서의 「요청 기록」에 응답 코드와 함께 적는다.

## 요청 기록과 집계

`requests.tsv`에는 보낸 요청과 건너뛴 요청이 한 줄씩 남는다. 칸은 시각, 종류, 코드, 주소, 메모다.

- 종류는 `ROBOTS`(robots.txt 요청), `GET`, `POST`, `SKIP`(보내지 않은 요청) 가운데 하나다.
- `SKIP` 줄의 코드는 까닭이다. `robots`는 robots.txt가 막은 경로, `host`는 이번 수집에서 멈춘 호스트, `bad_url`은 주소 오류다. 어느 줄이든 요청하려던 주소 전체가 남는다.
- 보고서의 요청 횟수와 호스트별 결과는 집계 명령으로 센다.

```
python3 -I <스킬 폴더>/scripts/polite_get.py --stats --state 채용/.scan_state/MMDD
```

## 유형 한눈에 보기

| type | 받는 법 | 새 공고 판단 | 멈춤 |
|---|---|---|---|
| greenhouse | 목록 API 한 번 | 처음 게시 시각, 없으면 번호 | 없음 |
| lever | 목록 API 한 번 | 만든 시각 | 없음 |
| recruiter | 목록 form 전송 한 번 | 번호 | 열린 공고가 첫 쪽을 다 채우면 다음 쪽 |
| sitemap | 사이트맵 한 번 | 고친 시각, 없으면 번호 | 없음 |
| rss | 피드 한 번 | 게시 시각 | 없음 |
| list | 목록 화면을 쪽마다 | 번호 | 시작점 이하 번호가 나온 쪽, 쪽 수 한도 |
| sequential | 상세 주소를 번호마다 | 번호 | 없는 번호가 이어짐, 개수 한도 |
| json | JSON API를 쪽마다 | 시각이나 번호, 지난 저장본 | 빈 쪽, 쪽 수 한도 |
| page | 첫 화면 하나 | 지난 저장본과 비교 | 없음 |

한 번에 받는 유형은 `polite_get.py`로 받은 뒤 `scan_source.py`로 새 공고를 고른다. 쪽을 넘기는 유형(list, sequential, json)은 `scan_source.py`가 `polite_get.py`를 한 번에 하나씩 불러 넘기고 멈춤 규칙을 지킨다. `scan_source.py`는 새 공고(`new`), 판단하지 못한 공고(`unsure`), 다음 시작점(`next`), 멈춘 까닭(`stopped`)을 JSON으로 찍는다. `next`는 `scan_state.json`에 그대로 옮긴다. 종료 코드 3은 쪽을 넘기다가 호스트가 막혀 멈췄다는 뜻이고, 그때까지 받은 것만 결과에 들어 있다.

시작점이 없는 첫 수집이면 시각 비교는 최근 7일을 쓰고, 번호만 있는 유형은 받은 것 전부를 `unsure`로 둔다. 시각은 시간대를 맞춘 뒤에 비교하고, 상태 파일에는 한국 시각으로 적는다.

## greenhouse

Greenhouse를 쓰는 회사의 공개 채용 API다.

- 목록: `https://boards-api.greenhouse.io/v1/boards/<board>/jobs`
- 상세: `https://boards-api.greenhouse.io/v1/boards/<board>/jobs/<id>`
- 새 공고 판단: 목록의 `first_published`(처음 게시 시각)가 `last_time`보다 뒤인 공고다. `first_published`가 없는 공고는 `id`를 `max_id`와 비교한다.
- `updated_at`은 쓰지 않는다. 예전 공고를 조금만 고쳐도 바뀌어서, 몇 주 전 공고가 새 공고로 다시 걸린다.
- `first_published`는 미국 시간대(-05:00 등)로 온다. 글자로 비교하면 한국 시각과 최대 하루가 어긋나므로 반드시 `scan_source.py`로 비교한다.
- 외국계 보드는 전 세계 공고가 온다. `where`에 근무지를 적어 거른다.

```
python3 -I <스킬 폴더>/scripts/polite_get.py "https://boards-api.greenhouse.io/v1/boards/<board>/jobs" -o 채용/.scan_raw/MMDD/<출처>/jobs.json --state 채용/.scan_state/MMDD
python3 -I <스킬 폴더>/scripts/scan_source.py greenhouse 채용/.scan_raw/MMDD/<출처>/jobs.json --since <last_time> --max-id <max_id> --where "location.name~Korea|Seoul"
```

## lever

Lever를 쓰는 회사의 공개 채용 API다.

- 목록: `https://api.lever.co/v0/postings/<company>?mode=json`
- 새 공고 판단: `createdAt`(밀리초)이 `last_time`보다 뒤인 공고다.
- 근무지는 `--where "categories.location~Seoul"`처럼 거른다.

```
python3 -I <스킬 폴더>/scripts/scan_source.py lever 채용/.scan_raw/MMDD/<출처>/postings.json --since <last_time>
```

## recruiter

국내 기업이 많이 쓰는 채용 솔루션(`<회사>.recruiter.co.kr`)이다. 이 사이트들의 robots.txt는 날마다 바뀔 수 있어서, 수집할 때마다 새로 판정한다.

- 목록: `https://<회사>.recruiter.co.kr/app/jobnotice/list.json`에 form 본문 `pageSize=100&currentPage=1`을 보낸다. GET으로 부르면 응답 코드 999와 「Request method 'GET' is not supported」가 온다.
- 새 공고 판단: `jobnoticeSn`이 `last_id`보다 큰 공고다. 마감은 `applyEndDate`를 쓴다.
- 목록은 번호 순서가 아니다. 접수 상태(접수중, 접수전, 접수마감) 순서로 묶이고, 묶음 안에서 번호가 큰 순서다. 그래서 첫 쪽 전체를 비교한다. 첫 쪽에 마감 공고가 하나도 없고 다음 쪽이 있으면 `currentPage=2`로 한 번 더 받는다. `scan_source.py`의 `stopped`가 이 경우를 알려 준다.

```
python3 -I <스킬 폴더>/scripts/polite_get.py "https://<회사>.recruiter.co.kr/app/jobnotice/list.json" --data "pageSize=100&currentPage=1" -o 채용/.scan_raw/MMDD/<출처>/list.json --state 채용/.scan_state/MMDD
python3 -I <스킬 폴더>/scripts/scan_source.py recruiter 채용/.scan_raw/MMDD/<출처>/list.json --host <회사>.recruiter.co.kr --last-id <last_id>
```

- `--data`는 고정된 form 본문만 보낸다. 헤더, 쿠키, 사용자 에이전트는 바꾸지 않고 curl 기본값 그대로다. robots.txt 판정과 기록은 GET과 같다.
- 상세: `scan_source.py`가 찍은 `link`(`/app/jobnotice/view?systemKindCode=<값>&jobnoticeSn=<번호>`)를 받는다.
  - 예전 형식 사이트는 이 주소에서 본문을 읽을 수 있다.
  - 새 형식 사이트는 301로 `/career/jobs/<번호>`를 가리킨다. 리다이렉트는 따라가지 않는다. 그 화면은 본문을 스크립트로 그려서 서버에서 받은 글에는 제목만 있다. 이때는 목록 값(제목, 채용 구분, 접수 상태, 접수 기간)만 쓰고, 고용형태와 자격은 「(미확인)」으로 두어 「확인 필요」에 올린다.
- 목록이 2xx가 아니면(robots.txt가 막은 경우는 빼고) robots.txt의 `Sitemap:` 줄에 있는 `/app/seo/sitemap.xml`을 sitemap 유형으로 본다. 이 사이트맵에는 `lastmod`가 없어서 번호로 비교한다. 새 형식 사이트의 `/career/jobs/<번호>`는 `jobnoticeSn`과 다른 번호라서, 시작점을 `last_career_id`로 따로 적는다.

## sitemap

`sitemap.xml`을 공개한 채용 정보 사이트다. 사이트 주인이 수집을 전제로 내놓은 목록이라 먼저 고려한다.

- 목록: robots.txt의 `Sitemap:` 줄이나 `/sitemap.xml`
- 새 공고 판단: `<lastmod>`가 `last_time`보다 뒤인 공고 주소다. `lastmod`가 없는 주소는 주소 속 번호를 `last_id`와 비교한다(`--id-regex`).
- 사이트맵에는 제목이 없어서 공고인지 알려면 상세를 받아야 한다. 새로 생긴 주소가 많으면 list 유형이 더 적은 요청으로 끝난다. 사이트맵 생성이 하루쯤 늦는 사이트도 있다.

```
python3 -I <스킬 폴더>/scripts/scan_source.py sitemap 채용/.scan_raw/MMDD/<출처>/sitemap.xml --since <last_time> --last-id <last_id> --id-regex "/posting/(\d+)" --match "/posting/"
```

## rss

RSS나 Atom 피드를 내는 사이트다.

- 새 공고 판단: `pubDate`나 `updated`가 시작점보다 뒤인 항목만 본다.

## list

최신 글이 위에 오는 목록 화면을 쪽마다 받는다. 게시판의 채용 목록(`?page=N`)처럼 한 쪽에 공고 여러 건이 회사, 제목, 마감과 함께 나오는 곳에 쓴다. 번호를 하나씩 받는 sequential보다 요청이 훨씬 적다.

- `url`: 쪽 번호 자리를 `{page}`로 적는다. 예: `https://jobs.example.com/recruit?page={page}`
- `id_regex`: 목록에서 공고 번호를 잡는 정규식. 괄호 하나로 번호를 잡는다. 목록 칸의 공고 주소만 잡도록 좁힌다. 옆 칸의 인기 글이나 예전 글까지 잡히면 일찍 멈춘다.
- 멈춤: 한 쪽에서 `last_id` 이하 번호가 `old_limit`개(기본 1개) 나오면 그 쪽까지만 보고 멈춘다. `max_pages`(기본 10쪽)에 먼저 닿아도 멈춘다.
- 쪽 수 한도에 먼저 닿으면 `stopped`의 `gap`에 못 본 번호 범위가 나온다. 보고서의 「요청 기록」에 그 범위를 적는다.
- 맨 위에 고정된 예전 글이 있으면 `old_limit`를 고정 글 수보다 하나 크게 둔다.
- 받은 쪽 파일에서 회사, 제목, 마감을 꺼내는 일은 출처마다 다르다. 파싱 스크립트를 `.scan_bin/`에 둔다. 화면이 Next.js나 Apollo로 되어 있으면 `__NEXT_DATA__`나 `__APOLLO_STATE__`의 JSON에서 꺼내는 편이 정확하다.

```
python3 -I <스킬 폴더>/scripts/scan_source.py list --url "https://jobs.example.com/recruit?page={page}" --id-regex "/posting/(\d+)" --last-id <last_id> --max-pages 10 --raw 채용/.scan_raw/MMDD/<출처> --state 채용/.scan_state/MMDD
```

## sequential

공고 상세 주소가 늘어나는 번호로 된 사이트다(예: `/posting/<번호>`).

- 지난 마지막 번호 다음부터 차례로 하나씩 받는다.
- 「없는 번호」는 2xx가 아닌 번호다. 404, 아직 없는 번호의 3xx, robots.txt가 막은 번호가 여기 든다.
- 공고가 아닌 글(공모전, 대외활동, 교육 같은 글)은 거르기만 하고 멈춤 판단에 넣지 않는다. 채용 글에만 있는 표시를 `job_regex`로 주면 `scan_source.py`가 `new`와 `not_job`으로 나눈다.
- 멈춤: 없는 번호가 `miss_limit`개(기본 10개) 이어지면 멈춘다. 한 번에 `max_new`개(기본 200개)까지만 본다.
- 다음 시작점은 마지막으로 읽은 번호다. 끝에서 센 없는 번호는 다음 수집 때 다시 본다.
- 하루에 수백 개씩 늘어나는 사이트는 `max_new` 안에 다 보지 못한다. 그런 사이트는 list 유형을 쓴다.
- 상세 페이지가 Next.js로 되어 있으면 `<script id="__NEXT_DATA__">` 안의 JSON에서 회사, 제목, 마감을 꺼내는 편이 정확하다.

```
python3 -I <스킬 폴더>/scripts/scan_source.py seq --url "https://jobs.example.com/posting/{id}" --last-id <last_id> --miss-limit 10 --max-new 200 --job-regex "<채용 글 표시>" --raw 채용/.scan_raw/MMDD/<출처> --state 채용/.scan_state/MMDD
```

## json

GET으로 부르는 공개 JSON API다. 회사나 플랫폼에 묶이지 않은 일반 유형이다. 쪽 번호가 있는 API, 직군이나 근무지로 나눠 불러야 하는 API, 한 번에 다 오는 API를 모두 이 유형으로 적는다.

- `url` 또는 `urls`: 쪽 번호 자리를 `{page}`로 적는다. 자리가 없으면 한 번만 받는다. 직군마다 따로 불러야 하면 `urls`에 직군마다 주소를 하나씩 적는다. 같은 공고가 두 주소에 나오면 한 번만 센다.
- `items`: 공고 목록이 든 칸. 응답이 바로 목록이면 비운다. 예: `data.list`
- `id`, `time`, `title`: 공고 번호, 게시 시각, 제목이 든 칸. `time`은 없어도 된다.
- `where`: 거를 칸과 정규식. 예: `{"jobGroup.name": "기획|사업", "location": "서울"}`. 대소문자는 가리지 않고, 여러 칸이면 모두 맞아야 한다. 칸 하나마다 명령에 `--where "칸~정규식"`을 하나씩 준다. greenhouse와 lever의 `where`도 같다.
- 새 공고 판단: `time` 칸이 있으면 `last_time`보다 뒤인 공고다. 없으면 번호를 `last_id`와 비교한다. 번호가 숫자가 아니면 지난 저장본(`prev_copy`)에 없던 번호를 새 공고로 본다.
- 멈춤: 빈 쪽, `max_pages`(기본 10쪽). 최신순 API면 `newest_first`를 켜서 시작점보다 오래된 공고가 나온 쪽에서 멈춘다.

```
python3 -I <스킬 폴더>/scripts/scan_source.py json --url "https://api.example.com/jobs?group=A&page={page}" --url "https://api.example.com/jobs?group=B&page={page}" --items data.list --id jobId --time postedAt --title title --where "location~서울|Seoul" --since <last_time> --newest-first --raw 채용/.scan_raw/MMDD/<출처> --state 채용/.scan_state/MMDD
```

- 지난 저장본과 비교할 때는 `--since` 대신 `--prev 채용/.scan_raw/<지난 MMDD>/<출처>/u1_p1.json`처럼 지난번 쪽 파일을 준다. 그래서 받은 파일은 다음 수집 때까지 지우지 않는다.

## page

위 어디에도 맞지 않는 회사 채용 페이지다.

- 첫 화면 하나만 받아 공고 제목이나 번호 목록을 지난 저장본과 비교한다.
- 응답이 JSON이면 page 대신 json 유형으로 적는다.
- 화면이 자바스크립트로만 그려져 목록이 비어 있으면 「확인 필요」로 두고, 사용자에게 직접 확인해 달라고 한다.

## 파싱 스크립트

출처마다 화면 구조가 달라서, 받은 파일에서 회사, 제목, 마감을 꺼내는 일은 짧은 파이썬 스크립트로 한다.

- 스크립트는 `채용/.scan_bin/`에 두고 다음 수집 때 다시 쓴다. `python3 -I`로 돌린다.
- 받은 파일이 있는 폴더 안에서 스크립트를 실행하지 않는다. 받은 파일은 데이터로만 읽는다.
- `polite_get.py`의 종료 코드가 0인 파일만 읽는다. 3xx나 404 응답의 본문도 저장 파일에 남기 때문이다.
