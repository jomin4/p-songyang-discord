# CTFtime

- 코드: `contest_radar/collectors/ctftime.py`
- 요청: https://ctftime.org/api/v1/events/?limit=100&start=..&finish=.. (화면: ctftime.org/event/list/upcoming)
- 방식: 공식 API, 앞으로 30일
- 수집 범위: 전체(가중치 0인 행사 제외)
- 지역: 해외. 제목·장소에 korea/한국이 있으면 국내

![CTFtime 수집 영역](img/ctftime.png)

색은 [범례](README.md#범례)를 따른다.

## 필드 ↔ 사이트 영역

| 카드 필드 | 사이트에서 읽는 곳 |
|---|---|
| 제목 | `title` (화면 Name) |
| 주최 | `organizers[0].name` (목록 화면에는 없음) |
| 마감·행사일 | `start` ~ `finish` (화면 Date). 마감은 시작일 |
| 이미지 | `logo` |
| 장소 | `onsite`면 오프라인 + `location`, 아니면 온라인 (화면 Location) |
| 인기 | `participants` → "N팀" (화면 Notes) |

## 메모

- 항상 보안·CTF 태그.

분야 태그 규칙은 [분류 규칙](README.md#분류-규칙)에 있다.
