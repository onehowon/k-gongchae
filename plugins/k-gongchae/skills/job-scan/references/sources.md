# 출처 유형별 수집 방법

`sources.json`의 출처마다 `type`이 있다. 유형별로 「새 공고만 받는 방법」이 다르다. 어떤 유형이든 요청은 `polite_get.py`로만 보내고, robots.txt가 막으면 그 출처는 건너뛴다.

robots.txt가 허용해도 사이트 이용약관이 자동 수집을 금지할 수 있다. 처음 쓰는 출처는 사용자에게 약관을 확인했는지 묻고 `sources.json`에 `"terms_checked": true`로 남긴다.

## greenhouse

Greenhouse를 쓰는 회사의 공개 채용 API다.

- 목록: `https://boards-api.greenhouse.io/v1/boards/<board>/jobs`
- 상세: `https://boards-api.greenhouse.io/v1/boards/<board>/jobs/<id>`
- 새 공고 판단: 지난 저장본과 `id`를 비교하거나 `updated_at`이 시작점보다 뒤인 것만 본다.

## lever

Lever를 쓰는 회사의 공개 채용 API다.

- 목록: `https://api.lever.co/v0/postings/<company>?mode=json`
- 새 공고 판단: `createdAt`(밀리초)이 시작점보다 뒤인 것만 본다.

## recruiter

국내 기업이 많이 쓰는 채용 솔루션(`<회사>.recruiter.co.kr`)이다. 이 사이트들의 robots.txt는 날마다 바뀔 수 있어서, 수집할 때마다 새로 판정한다.

- 목록: `https://<회사>.recruiter.co.kr/app/jobnotice/list.json`
- 새 공고 판단: `jobnoticeSn`이 지난 최대 번호보다 큰 것만 본다. 마감은 `applyEndDate`를 쓴다.

## sitemap

`sitemap.xml`을 공개한 채용 정보 사이트다. 사이트 주인이 수집을 전제로 내놓은 목록이라 가장 먼저 고려한다.

- 목록: robots.txt의 `Sitemap:` 줄이나 `/sitemap.xml`
- 새 공고 판단: `<lastmod>`가 시작점보다 뒤인 공고 주소만 본다.

## rss

RSS나 Atom 피드를 내는 사이트다.

- 새 공고 판단: `pubDate`나 `updated`가 시작점보다 뒤인 항목만 본다.

## sequential

공고 상세 주소가 늘어나는 번호로 된 사이트다(예: `/activity/<번호>`).

- 지난 마지막 번호 다음부터 차례로 하나씩 받는다.
- 연속 10개가 404이거나 공고가 아니면 멈춘다. 한 번에 최대 `max_new`개(기본 200)까지만 본다.
- 상세 페이지가 Next.js로 되어 있으면 `<script id="__NEXT_DATA__">` 안의 JSON에서 회사, 제목, 마감을 꺼내는 편이 정확하다.

## page

위 어디에도 맞지 않는 회사 채용 페이지다.

- 첫 화면 하나만 받아 공고 제목 목록을 지난 저장본과 비교한다.
- 화면이 자바스크립트로만 그려져 목록이 비어 있으면 「확인 필요」로 두고, 사용자에게 직접 확인해 달라고 한다.

## 파싱 스크립트

출처마다 구조가 달라서 파싱은 그때그때 짧은 파이썬 스크립트로 한다. 스크립트는 작업 폴더의 `.scan_bin/`에 두고, 다음 수집 때 다시 쓴다. 받은 파일이 있는 폴더 안에서 스크립트를 실행하지 않는다.
